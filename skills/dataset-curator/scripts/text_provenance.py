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

"""Text normalization, tokenization, span matching, and page lookup helpers."""

from collections.abc import Collection, Iterable, Sequence
import difflib
import functools
import html.parser
import pathlib
import re
import sys
from typing import Final, TypeVar
from xml.etree import ElementTree
import zipfile
import zlib

import office_oxide  # pyrefly: ignore[missing-import]

_SCRIPT_DIR: Final[pathlib.Path] = pathlib.Path(__file__).absolute().parent
if str(_SCRIPT_DIR) not in sys.path:
  sys.path.insert(0, str(_SCRIPT_DIR))
if not (_SCRIPT_DIR / "file_parsers.py").is_file():
  _PAPER_PROCESSING_SCRIPTS_DIR = (
      _SCRIPT_DIR.parents[1] / "paper_processing" / "scripts"
  )
  if str(_PAPER_PROCESSING_SCRIPTS_DIR) not in sys.path:
    sys.path.append(str(_PAPER_PROCESSING_SCRIPTS_DIR))

import file_parsers
import provenance_utils

_T = TypeVar("_T")

# A quote is found on a PDF page when a run of the page's words contains at
# least this fraction of the quote's tokens. It is below 1.0 because a PDF's
# text layer rarely reproduces a quote token for token: a word hyphenated
# across a line break comes out as two tokens, ligatures and special characters
# extract differently, tightly kerned words run together, and citation markers
# or superscripts interrupt the sentence.
MIN_QUOTE_OVERLAP: Final[float] = 0.8

# Minimum token overlap for a two-token cell quote whose primary token is at
# least `_TWO_TOKEN_SUBSTANTIVE_MIN_LEN` characters (e.g. a measurement with
# parenthesized uncertainty `"7.416(54)"` -> `["7.416", "54"]`), allowing OCR or
# font noise on the uncertainty digits while requiring both tokens for short
# two-token quotes.
_TWO_TOKEN_MIN_OVERLAP: Final[float] = 0.5
_TWO_TOKEN_SUBSTANTIVE_MIN_LEN: Final[int] = 4

_MIN_TXT_PAGE_OVERLAP: Final[float] = 0.8
_MIN_TOKENS_FOR_TXT_OVERLAP: Final[int] = 3
_START_HEAD_TOKEN_COUNT: Final[int] = 3

# A quote's search window is longer than the quote by this many tokens, or by
# this fraction of the quote's length if that is more. The slack is large
# because a quote from a table row can skip several unquoted columns.
_WINDOW_SLACK_MIN_TOKENS: Final[int] = 16
_WINDOW_SLACK_FRACTION: Final[float] = 0.5

_DASH_RE: Final[re.Pattern[str]] = re.compile(r"[\u2010-\u2015\u2212]")
# A spurious non-ASCII font-encoding glyph that legacy PDF text layers insert
# before a decimal point (e.g. "0Š.165" for "0.165").
_DECIMAL_GLYPH_RE: Final[re.Pattern[str]] = re.compile(
    r"(\d)[^\x00-\x7f]\s*\.(\d)"
)
_LINE_BREAK_HYPHEN_RE: Final[re.Pattern[str]] = re.compile(r"-\s*\n\s*")
_ALNUM_TOKEN_RE: Final[re.Pattern[str]] = re.compile(
    r"[a-z0-9]+(?:\.[a-z0-9]+)*"
)
# Delimiters separating row-anchor segments from the extracted cell value in a
# composite quote (e.g. `"55 Cnc e | Pe (d) | 0.736546"` or `"Teff; 5172 K"`):
# a run of `|`, `;`, newline, or `\u2026` (horizontal ellipsis) characters, or
# three or more periods, which PDF text layers often space out (`". . ."`).
_QUOTE_SEGMENT_SEPARATOR_RE: Final[re.Pattern[str]] = re.compile(
    r"\s*(?:[|;\n\u2026]+|(?:\.\s*){3,})\s*"
)
_PAGE_BLOCK_RE: Final[re.Pattern[str]] = re.compile(
    r"--- PAGE (\d+) START ---(.*?)--- PAGE \1 END ---", re.DOTALL
)
DOC_EXTENSIONS: Final[tuple[str, ...]] = (".docx", ".doc")
_DOCUMENT_PARSE_ERRORS: Final[tuple[type[Exception], ...]] = (
    EOFError,
    OSError,
    OverflowError,
    ValueError,
    ElementTree.ParseError,
    zipfile.BadZipFile,
    zlib.error,
)
_MARKUP_EXTENSIONS: Final[tuple[str, ...]] = (".xml", ".html", ".htm")
_MAX_ERROR_QUOTE_PREVIEW_CHARS: Final[int] = 120


def normalize_ws(text: str) -> str:
  """Normalizes dashes, decimal glyphs, hyphenation, whitespace, and case.

  Args:
    text: Input string to normalize.

  Returns:
    Lowercase text with Unicode dashes mapped to `"-"`, spurious decimal glyphs
    and line-break hyphens removed, and whitespace collapsed to single spaces.
  """
  if not text:
    return ""
  text = _DASH_RE.sub("-", text)
  text = _DECIMAL_GLYPH_RE.sub(r"\1.\2", text)
  text = _LINE_BREAK_HYPHEN_RE.sub("", text)
  return " ".join(text.split()).lower()


def tokenize_alnum(text: str) -> list[str]:
  """Extracts lowercase alphanumeric tokens, keeping internal decimal points.

  Args:
    text: Input string to tokenize.

  Returns:
    Ordered lowercase alphanumeric tokens from `normalize_ws(text)`.
  """
  # A period is kept only inside a token (e.g. "0.894"), so that the word that
  # ends a sentence in the paper ("strength.") matches it in a quote.
  return _ALNUM_TOKEN_RE.findall(normalize_ws(text))


def min_overlap_for_tokens(tokens: Sequence[str]) -> float:
  """Returns the minimum token overlap fraction required for `tokens`.

  Args:
    tokens: Quote or cell tokens being matched.

  Returns:
    Required overlap fraction (`0.5` for two-token quotes with a substantive
    token, `1.0` for short two-token quotes, or `MIN_QUOTE_OVERLAP` otherwise).
  """
  if len(tokens) == 2:
    return (
        _TWO_TOKEN_MIN_OVERLAP
        if max(len(t) for t in tokens) >= _TWO_TOKEN_SUBSTANTIVE_MIN_LEN
        else 1.0
    )
  return MIN_QUOTE_OVERLAP


def has_alnum_token(text: str) -> bool:
  """Returns whether `text` contains at least one alphanumeric token."""
  return _ALNUM_TOKEN_RE.search(normalize_ws(text)) is not None


def _quote_segments(quote: str) -> list[str]:
  """Returns the stripped, non-blank segments of `quote` between separators."""
  return [
      s.strip() for s in _QUOTE_SEGMENT_SEPARATOR_RE.split(quote) if s.strip()
  ]


def is_composite_quote(quote: str) -> bool:
  """Returns whether `quote` is a composite quote such as `"anchor | value"`.

  A quote is composite when `_QUOTE_SEGMENT_SEPARATOR_RE` splits it into two or
  more non-blank segments and every segment has an alphanumeric token. For
  example:

  *   `"55 Cnc e | Pe (d) | 0.736546"` -> `True`
  *   `"Teff; 5172 K"` -> `True`
  *   `"0.736546"` -> `False`
  *   `"Pe (d) | --"` -> `False` (`"--"` has no alphanumeric token)
  *   `"5172 K;"` -> `False` (only one non-blank segment)

  Args:
    quote: Raw quote string.
  """
  segments = _quote_segments(quote)
  return len(segments) >= 2 and all(has_alnum_token(s) for s in segments)


def split_composite_quote(quote: str) -> list[str]:
  """Splits a composite quote into its stripped segments.

  For example, `"55 Cnc e | Pe (d) | 0.736546"` ->
  `["55 Cnc e", "Pe (d)", "0.736546"]`.

  Args:
    quote: Raw quote string for which `is_composite_quote` is `True`.

  Returns:
    The stripped segments of `quote`, in order.

  Raises:
    ValueError: If `quote` is not a composite quote.
  """
  if not is_composite_quote(quote):
    raise ValueError(f"Not a composite quote: {quote!r}")
  return _quote_segments(quote)


def file_mtime(path: pathlib.Path) -> float:
  """Returns the modification time of `path`, or `0.0` on `OSError`.

  Args:
    path: Filesystem path to inspect.

  Returns:
    File modification timestamp in seconds, or `0.0` if `path.stat()` fails.
  """
  try:
    return path.stat().st_mtime
  except OSError:
    return 0.0


def quote_overlap(
    quote_tokens: Sequence[str], tokens: Collection[str]
) -> float:
  """Returns the fraction of `quote_tokens` in `tokens`, or `0.0` if empty."""
  if not quote_tokens:
    return 0.0
  return sum(qt in tokens for qt in quote_tokens) / len(quote_tokens)


def best_matching_span(
    flat_tokens: Sequence[tuple[str, _T]],
    quote_tokens: Sequence[str],
    *,
    min_overlap: float = MIN_QUOTE_OVERLAP,
) -> tuple[float, list[_T]]:
  """Finds the run of page words that best matches a quote.

  Scores windows of the page's tokens in reading order. Each window starts at
  one of the quote's first three tokens and is as long as the quote plus some
  slack (`_WINDOW_SLACK_MIN_TOKENS` tokens, or `_WINDOW_SLACK_FRACTION` of the
  quote's length if that is more) for tokens the quote lacks, such as citation
  markers, the two halves of a hyphenated word, or unquoted intermediate columns
  in a table row. Windows that start earlier are skipped because they can score
  as well while missing the quote's last words. Only if none of these windows
  scores `min_overlap` (e.g. the text layer mangled the quote's first words) can
  a window start anywhere.

  A window's score is the fraction of the quote's tokens that occur anywhere in
  it, ignoring order and repeats. Among windows with the best score, the one
  that has the most tokens in the quote's order (and, on ties, the tightest
  aligned span) wins. Of the winning window, only the part that lines up with
  the quote is kept, and only the words in it that hold one of the quote's
  tokens. This keeps neighboring words that just share a common token with the
  quote (e.g. "the") out of the box.

  Args:
    flat_tokens: `(token, word)` pairs for the page's words in reading order. A
      word with several tokens appears once per token.
    quote_tokens: The quote's tokens.
    min_overlap: Minimum fraction of `quote_tokens` required for a match.

  Returns:
    The best window's score and, if it is at least `min_overlap`, the words
    whose tokens matched in it (otherwise an empty list).
  """
  n_q = len(quote_tokens)
  if not n_q or not flat_tokens:
    return 0.0, []
  quote_list = list(quote_tokens)
  quote_set = set(quote_list)
  window_slack = max(
      _WINDOW_SLACK_MIN_TOKENS, int(n_q * _WINDOW_SLACK_FRACTION)
  )
  window = min(len(flat_tokens), n_q + window_slack)
  start_head = set(quote_list[: min(_START_HEAD_TOKEN_COUNT, n_q)])

  def scan(starts: Iterable[int]) -> tuple[float, list[_T]]:
    best_score = 0.0
    best_in_order = 0
    best_aligned_len = len(flat_tokens) + 1
    best_span: list[_T] = []
    for start_idx in starts:
      window_pairs = flat_tokens[start_idx : start_idx + window]
      score = quote_overlap(quote_list, {t for t, _ in window_pairs})
      if score < best_score:
        continue
      if score < min_overlap:
        best_score = score  # Too low to use, so it needs no span.
        continue
      blocks = [
          block
          for block in difflib.SequenceMatcher(
              None, [t for t, _ in window_pairs], quote_list, autojunk=False
          ).get_matching_blocks()
          if block.size
      ]
      in_order = sum(block.size for block in blocks)
      aligned_len = (
          blocks[-1].a + blocks[-1].size - blocks[0].a
          if blocks
          else len(window_pairs)
      )
      if score == best_score and (
          in_order < best_in_order
          or (in_order == best_in_order and aligned_len >= best_aligned_len)
      ):
        continue
      best_score = score
      best_in_order = in_order
      best_aligned_len = aligned_len
      aligned = window_pairs[blocks[0].a : blocks[-1].a + blocks[-1].size]
      best_span = [w_obj for t, w_obj in aligned if t in quote_set]
      if in_order == n_q and aligned_len == n_q:
        break  # Every quote token, contiguously in order.
    return best_score, best_span

  anchors = [i for i, (t, _) in enumerate(flat_tokens) if t in start_head]
  best_score, best_span = scan(anchors)
  if best_score < min_overlap:
    best_score, best_span = scan(range(len(flat_tokens)))
  return best_score, best_span


@functools.lru_cache(maxsize=64)
def _parse_txt_pages(
    txt_content: str,
) -> tuple[tuple[tuple[int, str, frozenset[str]], ...], str, frozenset[str]]:
  """Pre-parses page blocks and token sets from extracted text."""
  pages: list[tuple[int, str, frozenset[str]]] = []
  for match in _PAGE_BLOCK_RE.finditer(txt_content):
    p_num = int(match.group(1))
    p_raw = match.group(2)
    pages.append((p_num, normalize_ws(p_raw), frozenset(tokenize_alnum(p_raw))))
  full_norm = normalize_ws(txt_content)
  full_tokens = frozenset(tokenize_alnum(txt_content))
  return tuple(pages), full_norm, full_tokens


def find_page_in_extracted_txt(
    txt_content: str, quote: str
) -> tuple[bool, int | None]:
  """Returns `(matched, page)` for `quote` in extracted text.

  Checks `--- PAGE N START ---` / `--- PAGE N END ---` blocks first, then the
  whole text (`(True, page)` for a block match, `(True, 1)` for unpaginated or
  whole-file matches, `(False, None)` when absent).

  Args:
    txt_content: Extracted plain-text document contents.
    quote: Target quote string.
  """
  norm_quote = normalize_ws(quote)
  if not norm_quote:
    return False, None
  quote_tokens = tokenize_alnum(quote)
  pages, full_norm, full_tokens = _parse_txt_pages(txt_content)

  for p_num, p_text, p_tokens in pages:
    if norm_quote in p_text:
      return True, p_num
    if (
        len(quote_tokens) >= _MIN_TOKENS_FOR_TXT_OVERLAP
        and quote_overlap(quote_tokens, p_tokens) >= _MIN_TXT_PAGE_OVERLAP
    ):
      return True, p_num

  # Fallback: check whole file if no page markers matched.
  if norm_quote in full_norm:
    return True, 1
  if (
      len(quote_tokens) >= _MIN_TOKENS_FOR_TXT_OVERLAP
      and quote_overlap(quote_tokens, full_tokens) >= _MIN_TXT_PAGE_OVERLAP
  ):
    return True, 1
  return False, None


class _MarkupStripper(html.parser.HTMLParser):
  """HTML/XML parser that strips markup tags while preserving plain text.

  `HTMLParser` splits text around literal `<` characters into multiple
  `handle_data` calls (for example, `(p<0.05)` emits `"(p"`, `"<"`, and
  `"0.05)"`), so chunks are joined with `""` and spaces are emitted only on
  actual start and end tags.
  """

  def __init__(self) -> None:
    super().__init__(convert_charrefs=True)
    self._chunks: list[str] = []

  def handle_starttag(
      self, tag: str, attrs: list[tuple[str, str | None]]
  ) -> None:
    del tag, attrs
    self._chunks.append(" ")

  def handle_endtag(self, tag: str) -> None:
    del tag
    self._chunks.append(" ")

  def handle_data(self, data: str) -> None:
    self._chunks.append(data)

  def get_text(self) -> str:
    """Returns the accumulated plain text."""
    return "".join(self._chunks)


def strip_markup_tags(text: str) -> str:
  """Strips HTML/XML tags from `text` while preserving literal `<` and `>`.

  Args:
    text: Raw HTML or XML string.

  Returns:
    Plain text with markup tags replaced by spaces and character references
    unescaped.
  """
  stripper = _MarkupStripper()
  stripper.feed(text)
  stripper.close()
  return stripper.get_text()


@functools.lru_cache(maxsize=64)
def _read_text_cached(resolved_path: pathlib.Path, mtime: float) -> str:
  del mtime
  return resolved_path.read_text(encoding="utf-8", errors="ignore")


def read_text(resolved_path: pathlib.Path) -> str:
  """Reads UTF-8 text from `resolved_path`, cached by path and mtime.

  Args:
    resolved_path: Filesystem path to the text file to read.

  Returns:
    The decoded UTF-8 file contents.
  """
  return _read_text_cached(resolved_path, file_mtime(resolved_path))


@functools.lru_cache(maxsize=64)
def _read_bytes_cached(resolved_path: pathlib.Path, mtime: float) -> bytes:
  del mtime
  return resolved_path.read_bytes()


def read_bytes(resolved_path: pathlib.Path) -> bytes:
  """Reads raw bytes from `resolved_path`, cached by path and mtime.

  Args:
    resolved_path: Filesystem path to the binary file to read.

  Returns:
    The raw file contents as bytes.
  """
  return _read_bytes_cached(resolved_path, file_mtime(resolved_path))


def _matches_anchor_in_text(text_content: str, *, row_anchor: str) -> bool:
  """Returns whether every segment of `row_anchor` appears in `text_content`.

  Args:
    text_content: Extracted text content of the document (with markup stripped).
    row_anchor: Pipe- or semicolon-delimited row anchor string.

  Returns:
    `True` if `row_anchor` is non-empty and every anchor segment matches in
    `text_content`, or `False` otherwise.
  """
  anchor_segments = (
      split_composite_quote(row_anchor)
      if is_composite_quote(row_anchor)
      else [row_anchor]
  )
  return all(
      find_page_in_extracted_txt(text_content, segment)[0]
      for segment in anchor_segments
  )


def _find_quote_in_text_file(claim: provenance_utils.TextQuoteClaim) -> int:
  """Returns the 1-based page of `claim` in `claim.text_paths`, or raises."""
  preview = claim.target_text[:_MAX_ERROR_QUOTE_PREVIEW_CHARS]
  first_name = claim.text_paths[0].name
  for text_path in claim.text_paths:
    raw_text = read_text(text_path)
    text = (
        strip_markup_tags(raw_text)
        if text_path.suffix.lower() in _MARKUP_EXTENSIONS
        else raw_text
    )
    found, page = find_page_in_extracted_txt(text, claim.target_text)
    if not found:
      continue
    if (
        claim.allow_unanchored_fallback
        or not claim.row_anchor
        or _matches_anchor_in_text(text, row_anchor=claim.row_anchor)
    ):
      return page or 1
    raise provenance_utils.ProvenanceVerificationError(
        f"target_text quote not found in {first_name} (missing"
        f" row_anchor {claim.row_anchor!r}): {preview!r}"
    )
  raise provenance_utils.ProvenanceVerificationError(
      f"target_text quote not found in {first_name}: {preview!r}"
  )


def _find_quote_in_document(claim: provenance_utils.TextQuoteClaim) -> int:
  """Returns the 1-based page of `claim` in a DOCX or DOC file."""
  path = claim.file_path
  if path.suffix.lower() not in DOC_EXTENSIONS:
    raise provenance_utils.ProvenanceVerificationError(
        f"Unable to verify provenance for file: {path}"
    )
  content = read_bytes(path)
  office_oxide_error: type[Exception] = getattr(
      office_oxide, "OfficeOxideError", OSError
  )
  try:
    text = file_parsers.extract_text(path.name, content)
  except (*_DOCUMENT_PARSE_ERRORS, office_oxide_error) as exc:
    raise provenance_utils.ProvenanceVerificationError(
        f"Could not parse document {path}: {exc}"
    ) from exc
  found, page = find_page_in_extracted_txt(text, claim.target_text)
  if found and (
      claim.allow_unanchored_fallback
      or not claim.row_anchor
      or _matches_anchor_in_text(text, row_anchor=claim.row_anchor)
  ):
    return page or 1
  raise provenance_utils.ProvenanceVerificationError(
      f"Unable to verify provenance for file: {path}"
  )


def verify_text_quote(
    claim: provenance_utils.TextQuoteClaim,
) -> provenance_utils.Provenance:
  """Verifies `claim` against its extracted text or document file.

  Args:
    claim: Resolved text, markup, or DOCX/DOC quote claim.

  Returns:
    Verified `Provenance` with a `TextSource` whose `page_number` is
    `claim.page_number` if set, or the 1-based matched page (`1` when
    unpaginated).

  Raises:
    provenance_utils.ProvenanceVerificationError: If `claim.target_text` (or a
      required `claim.row_anchor`) is absent, or `claim.file_path` cannot be
      parsed or verified.
  """
  detected_page = (
      _find_quote_in_text_file(claim)
      if claim.text_paths
      else _find_quote_in_document(claim)
  )
  return provenance_utils.Provenance(
      id=claim.id,
      paper_id=claim.paper_id,
      file_path=claim.file_path,
      source=provenance_utils.TextSource(
          target_text=claim.target_text,
          page_number=(
              detected_page
              if claim.page_number is provenance_utils.MISSING
              else claim.page_number
          ),
          is_xml=claim.is_xml,
      ),
      normalized=claim.normalized,
      row_anchor=claim.row_anchor,
  )


def clear_caches() -> None:
  """Clears all LRU caches in `text_provenance`."""
  _parse_txt_pages.cache_clear()
  _read_text_cached.cache_clear()
  _read_bytes_cached.cache_clear()
