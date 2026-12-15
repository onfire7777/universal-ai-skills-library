# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

r"""Converts a PDF to clean markdown for LLM fact-checking.

Extracts page-level text and embedded PDF URI link annotations (using
pypdfium2, or plain text extraction). Optionally strips figure/table line
ranges and cleans LaTeX artifacts.

Usage:
  uv run pdf_to_markdown.py --input ~/paper.pdf --output ~/paper.md \
      [--exclude_ranges ranges.json] [--uri_resolve_method pdfium2|none]
"""

# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "pypdfium2",
# ]
# ///

import argparse
from collections.abc import Sequence
import ctypes
import json
import os
import re
import sys
from typing import Any

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

DEFAULT_URI_RESOLVE_METHOD = 'pdfium2'
URI_RESOLVE_METHODS: tuple[str, ...] = (
    'pdfium2',
    'none',
)

# Matches lines that contain only whitespace and digits (LaTeX draft line
# numbers).  Used as a module-level constant so it is compiled once.
_DRAFT_LINE_PAT = re.compile(r'\s*\d+\s*')
# Matches Unicode Private Use Area characters (e.g. AAS \uf020 spacing glyphs).
_PUA_CHARS_PAT = re.compile(r'[\ue000-\uf8ff]+')
_MULTI_SPACE_PAT = re.compile(r'[ \t]{2,}')
# Matches redundant [url](url) Markdown links where label and target are equal.
_REDUNDANT_MD_LINK_PAT = re.compile(r'\[(https?://[^\]\s]+)\]\(\1\)')
# Matches standalone "ORCID iDs" headers and author ORCID lines in PDFs.
_ORCID_HEADER_PAT = re.compile(
    r'^\s*(?:#{1,4}\s*)?ORCID\s+iDs?\s*$', re.IGNORECASE
)
_ORCID_LINE_PAT = re.compile(
    r'^\s*(?:ORCID\s+iDs?|.*https?\s*:\s*//\s*orcid\.org\s*/\s*\d{4}-\d{4}-.*)$',
    re.IGNORECASE,
)
_ORCID_INCOMPLETE_URL_PAT = re.compile(
    r'https?\s*:\s*//\s*orcid\.org\s*/\s*\d{4}-\d{4}-(?:\d{4}-)?\s*$',
    re.IGNORECASE,
)
_INLINE_ORCID_URL_PAT = re.compile(
    r'\s*\(?https?\s*:\s*//\s*orcid\.org\s*/\s*\d{4}-\d{4}-(?:\d{4}-\d{3}[\dXx]|\d{4}-?)?\)?',
    re.IGNORECASE,
)
_ORCID_CONTINUATION_PAT = re.compile(r'^\s*(?:\d{4}-)?\d{3}[\dXx]\s*$')
_ASCII_WORD_4_PAT = re.compile(r'[A-Za-z]{4,}')
_BIB_PUNCT_OR_YEAR_PAT = re.compile(
    r'[,;]|\b[A-Z]\.|\b(?:18|19|20)\d{2}[a-z]?\b'
)


def _should_skip_uri(uri: str) -> bool:
  """Returns True if a PDF URI annotation should be omitted from Markdown."""
  cleaned = uri.strip()
  if not cleaned:
    return True
  lowered = cleaned.lower()
  if not lowered.startswith(('http://', 'https://', 'ftp://', 'doi:')):
    return True
  return 'orcid.org' in lowered


def _format_uri_markdown_link(uri: str) -> str:
  """Formats a PDF URI annotation as a compact Markdown link."""
  lowered = uri.lower()
  if 'doi.org/' in lowered or lowered.startswith('doi:'):
    return f'[DOI]({uri})'
  if 'adsabs.harvard.edu' in lowered:
    return f'[ADS]({uri})'
  if 'arxiv.org' in lowered:
    return f'[arXiv]({uri})'
  return f'[link]({uri})'


def _is_short_fragment_line(line: str) -> bool:
  """Returns True if a line is a short non-prose math or table fragment."""
  stripped = line.strip()
  if not stripped or len(stripped) > 12:
    return False
  if stripped.startswith(('#', '[')):
    return False
  if _BIB_PUNCT_OR_YEAR_PAT.search(stripped):
    return False
  return _ASCII_WORD_4_PAT.search(stripped) is None


def _boxes_overlap(
    a_left: float,
    a_bottom: float,
    a_right: float,
    a_top: float,
    b_left: float,
    b_bottom: float,
    b_right: float,
    b_top: float,
    min_vertical_ratio: float = 0.4,
) -> bool:
  """Checks if two rectangles have sufficient vertical and horizontal overlap."""
  y_overlap = min(a_top, b_top) - max(a_bottom, b_bottom)
  if y_overlap <= 0:
    return False
  min_height = min(a_top - a_bottom, b_top - b_bottom)
  if min_height <= 0 or (y_overlap / min_height) < min_vertical_ratio:
    return False
  x_overlap = min(a_right, b_right) - max(a_left, b_left)
  return x_overlap > 0


def _format_page_lines_with_uris(
    raw_lines: Sequence[tuple[str, Sequence[str]]],
) -> str:
  """Formats (line_text, uris) tuples with inline Markdown links and deduping.

  Deduplicates URIs within each line, suppresses multi-line wrapped URIs on
  line `i` when the same URI continues onto line `i + 1`, and skips URIs that
  are already visible as a contiguous substring of the line text.

  Args:
    raw_lines: Sequence of `(line_text, uris)` pairs for a single page.

  Returns:
    Page text with compact Markdown links (e.g. `[DOI](<uri>)`) appended to
    lines containing annotations.
  """
  deduped_per_line: list[list[str]] = []
  for _, uris in raw_lines:
    seen: list[str] = []
    for uri in uris:
      cleaned = uri.strip()
      if _should_skip_uri(cleaned):
        continue
      if cleaned not in seen:
        seen.append(cleaned)
    deduped_per_line.append(seen)

  out_lines: list[str] = []
  num_lines = len(raw_lines)
  for idx, (line_text, _) in enumerate(raw_lines):
    next_uris = set(deduped_per_line[idx + 1]) if idx + 1 < num_lines else set()
    compact_text = line_text.replace(' ', '')
    final_uris = [
        u
        for u in deduped_per_line[idx]
        if u not in next_uris and u not in compact_text
    ]
    if final_uris:
      links_str = ' '.join(_format_uri_markdown_link(u) for u in final_uris)
      line_text = f'{line_text} {links_str}' if line_text else links_str
    out_lines.append(line_text)
  return '\n'.join(out_lines)


def _extract_page_links_pdfium2(
    doc: Any, page: Any
) -> list[tuple[float, float, float, float, str]]:
  """Enumerates URI link annotations on a `pypdfium2` page.

  Args:
    doc: Open `pdfium.PdfDocument`.
    page: Open `pdfium.PdfPage`.

  Returns:
    List of `(left, bottom, right, top, uri)` in bottom-left PDF coordinates,
    sorted top-to-bottom then left-to-right.
  """
  links: list[tuple[float, float, float, float, str]] = []
  pos = ctypes.c_int(0)
  link_handle = pdfium_c.FPDF_LINK()
  while pdfium_c.FPDFLink_Enumerate(
      page.raw, ctypes.byref(pos), ctypes.byref(link_handle)
  ):
    action = pdfium_c.FPDFLink_GetAction(link_handle)
    if not action:
      continue
    if pdfium_c.FPDFAction_GetType(action) != pdfium_c.PDFACTION_URI:
      continue
    buflen = pdfium_c.FPDFAction_GetURIPath(doc.raw, action, None, 0)
    if buflen <= 0:
      continue
    buf = ctypes.create_string_buffer(buflen)
    pdfium_c.FPDFAction_GetURIPath(doc.raw, action, buf, buflen)
    uri = buf.value.decode('utf-8', errors='replace').strip()
    if _should_skip_uri(uri):
      continue
    rect = pdfium_c.FS_RECTF()
    if not pdfium_c.FPDFLink_GetAnnotRect(link_handle, ctypes.byref(rect)):
      continue
    left = min(float(rect.left), float(rect.right))
    right = max(float(rect.left), float(rect.right))
    bottom = min(float(rect.bottom), float(rect.top))
    top = max(float(rect.bottom), float(rect.top))
    links.append((left, bottom, right, top, uri))

  links.sort(key=lambda item: (-item[3], item[0]))
  return links


def _extract_page_lines_pdfium2(
    doc: Any, page: Any
) -> list[tuple[str, list[str]]]:
  """Extracts reading-order lines and matched link URIs from a PDFium page."""
  links = _extract_page_links_pdfium2(doc, page)
  textpage = page.get_textpage()
  try:
    n_chars = textpage.count_chars()
    if n_chars <= 0:
      return []
    full_text = textpage.get_text_range(0, n_chars)
    if not full_text:
      return []
    if not links:
      return [(line.rstrip('\r'), []) for line in full_text.split('\n')]

    t_start = 0
    for c_probe in range(n_chars):
      t_probe = pdfium_c.FPDFText_GetTextIndexFromCharIndex(textpage, c_probe)
      if t_probe != -1:
        t_start = t_probe
        break

    lines_with_boxes: list[
        tuple[
            str,
            tuple[float, float, float, float] | None,
            list[tuple[float, float, float, float]],
        ]
    ] = []
    raw_split = full_text.split('\n')
    offset = 0
    for raw_line in raw_split:
      line_len = len(raw_line)
      clean_line = raw_line.rstrip('\r')
      char_boxes: list[tuple[float, float, float, float]] = []
      for k in range(len(clean_line)):
        t_idx = t_start + offset + k
        c_idx = pdfium_c.FPDFText_GetCharIndexFromTextIndex(textpage, t_idx)
        if c_idx < 0:
          continue
        rect = pdfium_c.FS_RECTF()
        if pdfium_c.FPDFText_GetLooseCharBox(
            textpage, c_idx, ctypes.byref(rect)
        ):
          c_l = min(float(rect.left), float(rect.right))
          c_r = max(float(rect.left), float(rect.right))
          c_b = min(float(rect.bottom), float(rect.top))
          c_t = max(float(rect.bottom), float(rect.top))
          if c_r > c_l and c_t > c_b:
            char_boxes.append((c_l, c_b, c_r, c_t))
      if char_boxes:
        union_box = (
            min(b[0] for b in char_boxes),
            min(b[1] for b in char_boxes),
            max(b[2] for b in char_boxes),
            max(b[3] for b in char_boxes),
        )
      else:
        union_box = None
      lines_with_boxes.append((clean_line, union_box, char_boxes))
      offset += line_len + 1

    result: list[tuple[str, list[str]]] = []
    for clean_line, union_box, char_boxes in lines_with_boxes:
      if union_box is None:
        result.append((clean_line, []))
        continue
      u_l, u_b, u_r, u_t = union_box
      matched_uris: list[str] = []
      for l_l, l_b, l_r, l_t, uri in links:
        if min(u_t, l_t) <= max(u_b, l_b) or min(u_r, l_r) <= max(u_l, l_l):
          continue
        if any(
            _boxes_overlap(c_l, c_b, c_r, c_t, l_l, l_b, l_r, l_t)
            for c_l, c_b, c_r, c_t in char_boxes
        ):
          matched_uris.append(uri)
      result.append((clean_line, matched_uris))
    return result
  finally:
    textpage.close()


def _extract_with_pdfium2(input_path: str) -> str:
  """Extracts Markdown with inline URI links using `pypdfium2`."""
  doc = pdfium.PdfDocument(input_path)
  try:
    parts: list[str] = []
    for page_idx in range(len(doc)):
      page = doc[page_idx]
      try:
        raw_lines = _extract_page_lines_pdfium2(doc, page)
      finally:
        page.close()
      page_body = _format_page_lines_with_uris(raw_lines)
      parts.append(f'## Page {page_idx + 1}\n\n{page_body}\n\n')
    return ''.join(parts)
  finally:
    doc.close()


def _extract_plain_markdown(input_path: str) -> str:
  """Extracts plain Markdown without URI annotations using `pypdfium2`."""
  doc = pdfium.PdfDocument(input_path)
  try:
    parts: list[str] = []
    for page_idx in range(len(doc)):
      page = doc[page_idx]
      try:
        textpage = page.get_textpage()
        try:
          raw_text = textpage.get_text_range()
          page_text = raw_text.replace('\r\n', '\n').replace('\r', '\n')
          parts.append(f'## Page {page_idx + 1}\n\n{page_text}\n\n')
        finally:
          textpage.close()
      finally:
        page.close()
    return ''.join(parts)
  finally:
    doc.close()


def extract_to_markdown(
    input_path: str,
    uri_resolve_method: str = DEFAULT_URI_RESOLVE_METHOD,
) -> str:
  """Extracts text and embedded URI links from a PDF with page headings.

  Args:
    input_path: Path to the PDF file to extract.
    uri_resolve_method: Method for resolving embedded PDF URI annotations
      (`'pdfium2'` or `'none'`).

  Returns:
    Extracted content as a markdown string.

  Raises:
    FileNotFoundError: If `input_path` does not exist.
    ValueError: If `uri_resolve_method` is not in `URI_RESOLVE_METHODS`.
  """
  if not os.path.exists(input_path):
    raise FileNotFoundError(f'Input file not found: {input_path}')
  if uri_resolve_method not in URI_RESOLVE_METHODS:
    raise ValueError(
        f'Unsupported uri_resolve_method {uri_resolve_method!r}; must be one '
        f'of {URI_RESOLVE_METHODS}.'
    )

  if uri_resolve_method == 'pdfium2':
    return _extract_with_pdfium2(input_path)
  return _extract_plain_markdown(input_path)


def _flush_fragment_buffer(
    buf: list[str], out: list[str], max_line_len: int = 100
) -> None:
  """Flushes accumulated short math/table fragment lines into `out`."""
  if not buf:
    return
  if len(buf) == 1:
    out.append(buf[0])
    buf.clear()
    return
  cur_parts: list[str] = []
  cur_len = 0
  for item in buf:
    token = item.strip()
    added = len(token) + (1 if cur_parts else 0)
    if cur_parts and cur_len + added > max_line_len:
      out.append(' '.join(cur_parts))
      cur_parts = [token]
      cur_len = len(token)
    else:
      cur_parts.append(token)
      cur_len += added
  if cur_parts:
    out.append(' '.join(cur_parts))
  buf.clear()


def clean_text(
    text: str, exclude_ranges: Sequence[Sequence[int]] | None = None
) -> str:
  """Cleans extracted text by removing artifacts and optionally excluding ranges.

  Args:
    text: Raw markdown text returned by PDF extraction.
    exclude_ranges: 1-indexed [start, end] line ranges to drop (inclusive). For
      example, [[91, 139], [356, 439]] strips figure/table blocks.

  Returns:
    Cleaned markdown with LaTeX draft line numbers removed, form feeds
    stripped, PUA spacing glyphs normalized, ORCID blocks removed, shattered
    short math/table fragment runs compacted, and consecutive blank lines
    collapsed to one.
  """
  lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')

  # Remove excluded line ranges (1-indexed).
  if exclude_ranges:
    lines = [
        line
        for i, line in enumerate(lines, 1)
        if not any(start <= i <= end for start, end in exclude_ranges)
    ]

  # Strip form feed characters, normalize PUA glyphs and redundant [url](url)
  # links, drop LaTeX draft line numbers, and remove ORCID iD listing lines.
  cleaned: list[str] = []
  in_orcid_block = False
  prev_was_orcid = False
  for line in lines:
    line = line.replace('\x0c', '')
    if _PUA_CHARS_PAT.search(line):
      line = _PUA_CHARS_PAT.sub(' ', line)
      line = _MULTI_SPACE_PAT.sub(' ', line).strip()
    if '[' in line and '](' in line:
      line = _REDUNDANT_MD_LINK_PAT.sub(
          lambda m: _format_uri_markdown_link(m.group(1)), line
      )
    if _ORCID_HEADER_PAT.match(line):
      in_orcid_block = True
      prev_was_orcid = False
      continue
    if prev_was_orcid and _ORCID_CONTINUATION_PAT.match(line):
      prev_was_orcid = False
      continue
    prev_was_orcid = False
    if in_orcid_block:
      if not line.strip():
        cleaned.append(line)
        continue
      if _ORCID_LINE_PAT.match(line):
        prev_was_orcid = bool(_ORCID_INCOMPLETE_URL_PAT.search(line))
        continue
      in_orcid_block = False
    elif _INLINE_ORCID_URL_PAT.search(line):
      prev_was_orcid = bool(_ORCID_INCOMPLETE_URL_PAT.search(line))
      line = _INLINE_ORCID_URL_PAT.sub('', line)
      line = _MULTI_SPACE_PAT.sub(' ', line).strip()
      if not line:
        continue
    if _DRAFT_LINE_PAT.fullmatch(line):
      continue
    cleaned.append(line)

  # Collapse runs of >= 2 consecutive short non-prose math/table fragment lines.
  compacted: list[str] = []
  frag_buf: list[str] = []
  for line in cleaned:
    if _is_short_fragment_line(line):
      frag_buf.append(line)
    else:
      _flush_fragment_buffer(frag_buf, compacted)
      compacted.append(line)
  _flush_fragment_buffer(frag_buf, compacted)

  # Collapse consecutive empty lines.
  result = []
  prev_empty = False
  for line in compacted:
    is_empty = not line.strip()
    if is_empty:
      if not prev_empty:
        result.append('')
        prev_empty = True
    else:
      result.append(line)
      prev_empty = False

  return '\n'.join(result)


def process_pdf_markdown(
    pdf_path: str,
    exclude_ranges: Sequence[Sequence[int]] | None = None,
    uri_resolve_method: str = DEFAULT_URI_RESOLVE_METHOD,
) -> tuple[str | None, str]:
  """Extracts and cleans Markdown from a PDF file."""
  try:
    md_text = extract_to_markdown(
        pdf_path, uri_resolve_method=uri_resolve_method
    )
  except Exception as e:
    return None, f'Failed to extract markdown: {e}'

  cleaned = clean_text(md_text, exclude_ranges=exclude_ranges)
  has_content = any(
      line.strip() and not line.strip().startswith('## Page ')
      for line in cleaned.splitlines()
  )
  if not has_content:
    return None, 'Extracted markdown is empty'

  return cleaned, f'Extracted {len(cleaned)} chars of clean markdown'


def build_parser() -> argparse.ArgumentParser:
  """Builds the CLI argument parser for pdf_to_markdown.py."""
  parser = argparse.ArgumentParser(
      description='Convert a PDF to clean markdown for LLM fact-checking.',
      allow_abbrev=False,
  )
  parser.add_argument(
      '--input', required=True, help='Path to the input PDF file.'
  )
  parser.add_argument(
      '--output', required=True, help='Path for the output markdown file.'
  )
  parser.add_argument(
      '--exclude_ranges',
      help=(
          'Path to a JSON file with line ranges to exclude (1-indexed, '
          'inclusive). Example file content: [[91, 139], [356, 439]]. '
          'Useful for stripping figures/tables.'
      ),
  )
  parser.add_argument(
      '--uri_resolve_method',
      choices=URI_RESOLVE_METHODS,
      default=DEFAULT_URI_RESOLVE_METHOD,
      help=(
          'Method for resolving embedded PDF URI annotations '
          f'(default: {DEFAULT_URI_RESOLVE_METHOD}).'
      ),
  )
  return parser


def main(argv: Sequence[str] | None = None) -> None:
  args = build_parser().parse_args(argv)

  # Extract. Let FileNotFoundError and other I/O errors surface naturally.
  try:
    md_text = extract_to_markdown(
        args.input, uri_resolve_method=args.uri_resolve_method
    )
  except FileNotFoundError:
    print(f'Error: input file not found: {args.input}', file=sys.stderr)
    sys.exit(1)

  # Load exclude ranges if provided.
  exclude_ranges = None
  if args.exclude_ranges:
    with open(args.exclude_ranges, 'r', encoding='utf-8') as f:
      exclude_ranges = json.load(f)

  # Clean.
  cleaned = clean_text(md_text, exclude_ranges=exclude_ranges)

  # Write output.
  os.makedirs(os.path.dirname(args.output) or '.', exist_ok=True)
  with open(args.output, 'w', encoding='utf-8') as f:
    f.write(cleaned)

  print(f'Wrote {len(cleaned)} characters to {args.output}', file=sys.stderr)


if __name__ == '__main__':
  main()
