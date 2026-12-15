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

"""PDF word extraction, line/column clustering, and bounding-box computation."""

from __future__ import annotations

import collections
from collections.abc import Collection, Sequence
import ctypes
import dataclasses
import functools
import itertools
import logging
import re
from typing import Any, Final

import pdfplumber
from pdfplumber.utils import exceptions as pdfplumber_exceptions
import provenance_utils  # pyrefly: ignore[missing-import]
import pypdfium2 as pdfium
import text_provenance  # pyrefly: ignore[missing-import]

# Horizontal word-merging tolerances (in points) tried in order by pdfplumber
# when pypdfium2 cannot match a quote.
_PDFPLUMBER_X_TOLERANCES: Final[tuple[float, ...]] = (1.5, 3.0, 1.0)
# Exceptions pdfplumber raises for a PDF or page that pdfminer cannot parse.
_PDFPLUMBER_ERRORS: Final[tuple[type[Exception], ...]] = (
    pdfplumber_exceptions.PdfminerException,
    pdfplumber_exceptions.MalformedPDFException,
)
# The pypdfium2 tier looks for a quote's words only on pages whose text holds
# at least this fraction of the quote's tokens, and the pdfplumber fallback
# parses only those pages. It is slightly lower than `MIN_QUOTE_OVERLAP`
# because pdfplumber may split the page into words differently.
_CANDIDATE_PAGE_OVERLAP: Final[float] = 0.5
# Padding in PDF points added around bounding boxes on all four sides so text
# ascenders and descenders are not clipped by highlight borders.
_BOX_MARGIN_PT: Final[float] = 2.0
# Two words are on the same text line (or, in a rotated table, in the same
# column) when their `top` (or `x0`) coordinates differ by at most this much.
_LINE_ALIGN_TOLERANCE_PT: Final[float] = 4.0
# Slack in points for deciding whether an unmatched word lies between two
# matched words, so that glyph boxes that touch or slightly overlap still count.
_OVERLAP_SLACK_PT: Final[float] = 1.0
# Matched words in one row (or rotated column) that are further apart than this
# are always split into separate highlight rects: a gap this wide separates
# table columns, not the words of one phrase or cell.
_MAX_WORD_GAP_PT: Final[float] = 45.0
# A smaller gap between matched words in one row (or rotated column) also splits
# them into separate highlight rects when an unmatched word (e.g. an unquoted
# table cell) lies between them. This keeps a quote that spans non-adjacent
# columns from getting one box across the unrelated columns in between.
_MAX_INTRA_CELL_GAP_PT: Final[float] = 24.0
# PDF extraction may split a subscripted or tightly kerned token (e.g. "m" + "f"
# for "mf") into two words. Two adjacent words are joined back into one token
# when their tops differ by at most `_SUBSCRIPT_MAX_DY_PT` (a subscript sits
# lower than its base) and the second starts between `_SUBSCRIPT_MIN_DX_PT` and
# `_SUBSCRIPT_MAX_DX_PT` after the first ends. The minimum is negative because
# kerned glyph boxes can overlap.
_SUBSCRIPT_MAX_DY_PT: Final[float] = 6.0
_SUBSCRIPT_MIN_DX_PT: Final[float] = -2.0
_SUBSCRIPT_MAX_DX_PT: Final[float] = 8.0
# Horizontal tolerance in points for grouping table words that share a column's
# left edge (`x0`).
_COLUMN_ALIGN_TOLERANCE_PT: Final[float] = 2.5
# Tighter than `_MAX_INTRA_CELL_GAP_PT` (24pt) so column expansion chains words
# within a multi-word cell without crossing 15-25pt inter-column table gaps.
_MAX_COLUMN_WORD_GAP_PT: Final[float] = 12.0
# Caps a single column cell's horizontal span so a prose word whose `x0`
# aligns with a table column cannot sweep across a full-width prose line.
_MAX_COLUMN_CELL_WIDTH_PT: Final[float] = 120.0
# Vertical tolerance in points around a candidate cell's top and bottom edges
# when collecting words in the same horizontal table row band.
_CROSSHAIR_BAND_TOLERANCE_PT: Final[float] = 6.0
# Horizontal window bounds in points around a seed word when probing local cell
# neighborhoods on a row.
_CELL_WINDOW_LEFT_PT: Final[float] = 20.0
_CELL_WINDOW_RIGHT_PT: Final[float] = 60.0
# Quantization bucket size in points for deduplicating candidate horizontal row
# bands and vertical column bands.
_BAND_BUCKET_PT: Final[float] = 3.0
# Weight applied to an anchor segment whose tokens all overlap the target cell
# itself (e.g. when disambiguating a repeated column header using a row anchor
# that mentions the header text).
_SELF_ANCHOR_WEIGHT: Final[float] = 0.1
# Horizontal slack in points around a candidate cell's left and right edges when
# matching wider column headers or rotated row labels in crosshair scoring.
_ANCHOR_COLUMN_SLACK_PT: Final[float] = 20.0
# Maximum number of repeated multi-group matches to extract across a page before
# falling back to band candidates.
_MAX_FULL_PAGE_MULTI_GROUP_MATCHES: Final[int] = 8
# Tolerance in PDF points when testing whether a text object overlaps its local
# clip path, avoiding false positives from rounding at clip edges.
_CLIP_BOX_TOLERANCE_PT: Final[float] = 0.5
# Fallback US Letter page dimensions in points when a PDF omits page geometry.
_DEFAULT_PAGE_WIDTH_PT: Final[float] = 612.0
_DEFAULT_PAGE_HEIGHT_PT: Final[float] = 792.0
# Maximum characters of `target_text` shown when PDF quote lookup fails.
_MAX_ERROR_QUOTE_PREVIEW_CHARS: Final[int] = 120
# PDFium replaces a line-break hyphen with U+FFFE (U+0002 in older versions)
# and omits the newline.
_PDFIUM_LINE_BREAK_HYPHENS: Final[str] = "\ufffe\x02"
# Word token pattern in PDFium text pages; splits on whitespace and PDFium's
# line-break hyphenation markers.
_PDFIUM_WORD_RE: Final[re.Pattern[str]] = re.compile(
    rf"[^\s{_PDFIUM_LINE_BREAK_HYPHENS}]+"
)
# Matches a decimal number fused with a trailing period and superscript
# citation number (e.g. "0.4.21" for "0.4" followed by citation "21").
_CITED_DECIMAL_RE: Final[re.Pattern[str]] = re.compile(
    r"([0-9]+\.[0-9]+)\.[0-9]+"
)

_OPEN_DOCS: list[Any] = []
_WARNED_MISSING_APIS: set[str] = set()


@dataclasses.dataclass(frozen=True, kw_only=True)
class WordBox:
  """One word extracted from a PDF page in top-left display points.

  Attributes:
    text: Raw word string from the page.
    tokens: Normalized lowercase alphanumeric tokens from `text`.
    x0: Left edge in display points.
    top: Top edge in display points.
    x1: Right edge in display points.
    bottom: Bottom edge in display points.
    has_line_break_hyphen: Whether PDFium emitted a line-break hyphen marker
      immediately after this word, indicating it continues into the next word in
      reading order.
    parts: Original per-line halves when joined across a line-break hyphen for
      matching; unpacked back into separate highlight rects after matching.
  """

  text: str
  tokens: tuple[str, ...]
  x0: float
  top: float
  x1: float
  bottom: float
  has_line_break_hyphen: bool = False
  parts: tuple[WordBox, ...] = ()


def normalized_padded_box(
    x0: float,
    top: float,
    x1: float,
    bottom: float,
    page_w: float,
    page_h: float,
) -> dict[str, float]:
  """Pads a PDF-point bounding box by `_BOX_MARGIN_PT` and normalizes it.

  The padded box is clamped to the page before it is normalized.

  Args:
    x0: The box's left edge in points from the page's left edge.
    top: The box's top edge in points from the page's top edge.
    x1: The box's right edge in points from the page's left edge.
    bottom: The box's bottom edge in points from the page's top edge.
    page_w: The page's width in points.
    page_h: The page's height in points.

  Returns:
    The padded box's `x`, `y`, `width` and `height` as fractions of the page
    size, rounded to 4 decimal places.
  """
  x0_pad = max(0.0, min(page_w, x0 - _BOX_MARGIN_PT))
  top_pad = max(0.0, min(page_h, top - _BOX_MARGIN_PT))
  x1_pad = max(0.0, min(page_w, x1 + _BOX_MARGIN_PT))
  bottom_pad = max(0.0, min(page_h, bottom + _BOX_MARGIN_PT))
  return {
      "x": round(max(0.0, min(1.0, x0_pad / page_w)), 4),
      "y": round(max(0.0, min(1.0, top_pad / page_h)), 4),
      "width": round(max(0.0, min(1.0, (x1_pad - x0_pad) / page_w)), 4),
      "height": round(max(0.0, min(1.0, (bottom_pad - top_pad) / page_h)), 4),
  }


def words_box(
    words: Sequence[WordBox], page_w: float, page_h: float
) -> dict[str, float]:
  """Returns the padded, normalized `[0, 1]` box around non-empty `words`."""
  return normalized_padded_box(
      min(w.x0 for w in words),
      min(w.top for w in words),
      max(w.x1 for w in words),
      max(w.bottom for w in words),
      page_w,
      page_h,
  )


def _split_line_on_column_gaps(
    line_words: Sequence[WordBox],
    *,
    is_vertical: bool,
    unmatched_words: Sequence[WordBox],
) -> list[list[WordBox]]:
  """Splits one row (or rotated column) of words into cells at wide gaps.

  Consecutive words go into separate cells when the gap between them is over
  `_MAX_WORD_GAP_PT`, or over `_MAX_INTRA_CELL_GAP_PT` with an unmatched word
  (e.g. an unquoted table cell) between them.

  Args:
    line_words: The matched words of one row, or of one column of a rotated
      table.
    is_vertical: Whether `line_words` is a rotated table's column, whose words
      run down the page, rather than a row, whose words run left to right.
    unmatched_words: The page's words that aren't in the matched span.

  Returns:
    The words of each cell, in order along the row or column. Empty if
    `line_words` is empty.
  """
  if not line_words:
    return []
  if is_vertical:
    start_of = lambda w: w.top
    end_of = lambda w: w.bottom
    line_of = lambda w: w.x0
  else:
    start_of = lambda w: w.x0
    end_of = lambda w: w.x1
    line_of = lambda w: w.top

  ordered = sorted(line_words, key=start_of)
  groups: list[list[WordBox]] = [[ordered[0]]]
  for word in ordered[1:]:
    prev_word = groups[-1][-1]
    gap = start_of(word) - end_of(prev_word)
    if gap > _MAX_WORD_GAP_PT or (
        gap > _MAX_INTRA_CELL_GAP_PT
        and any(
            abs(line_of(unmatched) - line_of(prev_word))
            <= _LINE_ALIGN_TOLERANCE_PT
            and start_of(unmatched) >= end_of(prev_word) - _OVERLAP_SLACK_PT
            and end_of(unmatched) <= start_of(word) + _OVERLAP_SLACK_PT
            for unmatched in unmatched_words
        )
    ):
      groups.append([word])
    else:
      groups[-1].append(word)
  return groups


def _cluster_aligned_words(
    words: Sequence[WordBox], *, by_x0: bool
) -> list[list[WordBox]]:
  """Clusters words into lines whose `top` (or `x0`) coordinates are aligned."""
  line_of = (lambda w: w.x0) if by_x0 else (lambda w: w.top)
  order_of = (lambda w: w.top) if by_x0 else (lambda w: w.x0)
  lines: list[list[WordBox]] = []
  for word in sorted(words, key=lambda w: (line_of(w), order_of(w))):
    if (
        not lines
        or abs(line_of(word) - line_of(lines[-1][0])) > _LINE_ALIGN_TOLERANCE_PT
    ):
      lines.append([word])
    else:
      lines[-1].append(word)
  return lines


def _group_span_lines(
    best_span: Sequence[WordBox],
    *,
    all_words: Sequence[WordBox],
) -> list[list[WordBox]]:
  """Groups matched words into one group per highlight rect.

  The words are first grouped into rows. If they look like a row of a table
  rotated by 90 degrees on an unrotated page, they are grouped into columns
  instead. Each row or column is then split into cells at wide gaps (see
  `_split_line_on_column_gaps`).

  Args:
    best_span: The matched words. A word with several matched tokens may appear
      several times.
    all_words: All of the page's words. Those not in `best_span` are used to
      detect unquoted cells between matched words.

  Returns:
    The words of each highlight rect.
  """
  # Deduplicates words (a word with several tokens appears several times),
  # keeping first-seen order.
  unique_span: list[WordBox] = []
  seen_words: set[WordBox] = set()
  for word in best_span:
    if word not in seen_words:
      seen_words.add(word)
      unique_span.append(word)

  unmatched_words = [word for word in all_words if word not in seen_words]

  rows = _cluster_aligned_words(unique_span, by_x0=False)
  columns = _cluster_aligned_words(unique_span, by_x0=True)

  # In a table rotated by 90 degrees on an unrotated (/Rotate 0) page, the
  # words of one table row share an x0 while their tops step up the page, so
  # they form more rows than columns, most words sit on a row of their own, and
  # the words span more height than width. Horizontal text instead has several
  # words per row, and a quote over a few short lines is still wider than tall.
  total_width = (
      max(w.x1 for w in unique_span) - min(w.x0 for w in unique_span)
      if unique_span
      else 0.0
  )
  total_height = (
      max(w.bottom for w in unique_span) - min(w.top for w in unique_span)
      if unique_span
      else 0.0
  )
  is_vertical = (
      len(unique_span) >= 2
      and len(rows) > 1
      and len(columns) < len(rows)
      and len(rows) > len(unique_span) // 2
      and total_height > total_width
  )
  coarse_lines = columns if is_vertical else rows

  split_groups: list[list[WordBox]] = []
  for line in coarse_lines:
    split_groups.extend(
        _split_line_on_column_gaps(
            line, is_vertical=is_vertical, unmatched_words=unmatched_words
        )
    )
  return split_groups


def _continues_split_token(prev_word: WordBox, word: WordBox) -> bool:
  """Returns whether `word` sits where a token split off `prev_word` would."""
  return (
      abs(word.top - prev_word.top) <= _SUBSCRIPT_MAX_DY_PT
      and _SUBSCRIPT_MIN_DX_PT <= word.x0 - prev_word.x1 <= _SUBSCRIPT_MAX_DX_PT
  )


def flatten_word_tokens(
    words: Sequence[WordBox], quote_tokens: Sequence[str]
) -> list[tuple[str, WordBox]]:
  """Lists the tokens of a page's words, repairing split and joined tokens.

  Each word contributes one `(token, word)` pair per token, in reading order.
  Three repairs let a quote token match even when the PDF's text layer breaks
  words differently from the quote:

  - When two adjacent single-token words join into a quote token and
    `_continues_split_token` holds (e.g. "m" + "f" for "mf"), the joined token
    is also listed, just before the second word's own token. Its `WordBox`
    spans both words so leading or trailing math symbols are included in the
    bounding box.
  - When a word's token is not a quote token but is two adjacent quote tokens
    run together (e.g. "mfsini" for "mf sini"), both quote tokens are also
    listed, pointing at that word.
  - When a word's token is a decimal number fused with a trailing period and
    superscript citation number (e.g. "0.4.21" for "0.4"), the bare decimal
    token is also listed, pointing at that word.

  Args:
    words: The page's words in reading order.
    quote_tokens: The quote's tokens.

  Returns:
    The `(token, word)` pairs.
  """
  quote_set = set(quote_tokens)
  quote_bigrams: dict[str, tuple[str, str]] = {
      first + second: (first, second)
      for first, second in zip(quote_tokens, quote_tokens[1:])
  }
  flat_tokens: list[tuple[str, WordBox]] = []
  previous_tokens: tuple[str, ...] = ()
  for i, word in enumerate(words):
    tokens = word.tokens
    if len(tokens) == 1 == len(previous_tokens):
      previous_word = words[i - 1]
      merged_token = previous_tokens[-1] + tokens[0]
      if (
          _continues_split_token(previous_word, word)
          and merged_token in quote_set
      ):
        merged_word = WordBox(
            text=f"{previous_word.text}{word.text}",
            tokens=(merged_token,),
            x0=min(previous_word.x0, word.x0),
            top=min(previous_word.top, word.top),
            x1=max(previous_word.x1, word.x1),
            bottom=max(previous_word.bottom, word.bottom),
        )
        flat_tokens.append((merged_token, merged_word))

    for tok in tokens:
      flat_tokens.append((tok, word))
      if tok not in quote_set and tok in quote_bigrams:
        first, second = quote_bigrams[tok]
        flat_tokens.append((first, word))
        flat_tokens.append((second, word))
      elif tok not in quote_set and (m := _CITED_DECIMAL_RE.fullmatch(tok)):
        if (prefix := m.group(1)) in quote_set:
          flat_tokens.append((prefix, word))

    previous_tokens = tokens
  return flat_tokens


def _match_word_groups(
    words: Sequence[WordBox],
    quote_tokens: Sequence[str],
    *,
    min_overlap: float = text_provenance.MIN_QUOTE_OVERLAP,
) -> list[list[WordBox]]:
  """Matches `quote_tokens` in `words` and returns cell or line groups."""
  if not words or not quote_tokens:
    return []
  flat_tokens = flatten_word_tokens(words, quote_tokens)
  if not flat_tokens:
    return []
  page_token_set = {t for t, _ in flat_tokens}
  if text_provenance.quote_overlap(quote_tokens, page_token_set) < min_overlap:
    return []
  best_score, best_span = text_provenance.best_matching_span(
      flat_tokens, quote_tokens, min_overlap=min_overlap
  )
  if best_score < min_overlap or not best_span:
    return []
  return _group_span_lines(best_span, all_words=words)


def _group_boxes(
    groups: Sequence[Sequence[WordBox]], page_w: float, page_h: float
) -> tuple[dict[str, float], list[dict[str, float]]]:
  """Returns the box around all `groups` and one box per group.

  Args:
    groups: Matched word groups, one per line or cell span. Must be non-empty.
    page_w: The page's width in points.
    page_h: The page's height in points.

  Returns:
    The box around every word in `groups` and one box per group, as fractions
    of the page size.
  """
  return (
      words_box(list(itertools.chain.from_iterable(groups)), page_w, page_h),
      [words_box(grp, page_w, page_h) for grp in groups],
  )


def _group_token_score(
    group: Sequence[WordBox], cell_tokens: Sequence[str]
) -> tuple[int, int, int]:
  """Scores `group` coverage of `cell_tokens` by count, length, and start."""
  group_tokens = {t for t, _ in flatten_word_tokens(group, cell_tokens)}
  matched = [i for i, tok in enumerate(cell_tokens) if tok in group_tokens]
  if not matched:
    return (0, 0, -len(cell_tokens))
  return (
      len(matched),
      sum(len(cell_tokens[i]) for i in matched),
      -matched[0],
  )


def _keep_groups_adding_tokens(
    groups: Sequence[Sequence[WordBox]],
    cell_tokens: Sequence[str],
) -> list[Sequence[WordBox]]:
  """Keeps only groups adding new `cell_tokens`, starting from the best."""
  if len(groups) <= 1:
    return list(groups)
  ranked_indices = sorted(
      range(len(groups)),
      key=lambda idx: _group_token_score(groups[idx], cell_tokens),
      reverse=True,
  )
  covered: set[str] = set()
  kept_indices: set[int] = set()
  for idx in ranked_indices:
    grp_tokens = {t for t, _ in flatten_word_tokens(groups[idx], cell_tokens)}
    new_tokens = {
        t for t in cell_tokens if t in grp_tokens and t not in covered
    }
    if new_tokens or not kept_indices:
      kept_indices.add(idx)
      covered.update(new_tokens)
  return [groups[i] for i in range(len(groups)) if i in kept_indices]


def _is_multi_group_quote(
    groups: Sequence[Sequence[WordBox]],
    cell_tokens: Sequence[str],
    *,
    min_overlap: float,
) -> bool:
  """Returns whether `groups` spans multiple lines/cells of `cell_tokens`."""
  if len(groups) <= 1 or min_overlap < text_provenance.MIN_QUOTE_OVERLAP:
    return False
  return len(_keep_groups_adding_tokens(groups, cell_tokens)) > 1


def _select_groups(
    groups: Sequence[Sequence[WordBox]],
    cell_tokens: Sequence[str],
    *,
    min_overlap: float = text_provenance.MIN_QUOTE_OVERLAP,
) -> list[Sequence[WordBox]]:
  """Returns the groups to highlight for `cell_tokens`.

  Args:
    groups: Candidate word groups matching `cell_tokens`.
    cell_tokens: Tokens of the quoted cell or quote.
    min_overlap: Minimum token overlap used to match `groups`. Below
      `MIN_QUOTE_OVERLAP`, a match is too loose to span several lines or cells.

  Returns:
    One group per line or cell span that adds new `cell_tokens` (a single-span
    quote keeps only its best group), or just the best-scoring group when
    `min_overlap` is below `MIN_QUOTE_OVERLAP`. Empty if `groups` is empty.
  """
  if not groups:
    return []
  if min_overlap >= text_provenance.MIN_QUOTE_OVERLAP:
    return _keep_groups_adding_tokens(groups, cell_tokens)
  return [max(groups, key=lambda grp: _group_token_score(grp, cell_tokens))]


def _column_words(
    words: Sequence[WordBox],
    target_x0: float,
    *,
    exclude: frozenset[WordBox] = frozenset(),
) -> list[WordBox]:
  """Returns words in `words` belonging to the table column at `target_x0`."""
  frontier = [
      w
      for w in words
      if w not in exclude
      and abs(w.x0 - target_x0) <= _COLUMN_ALIGN_TOLERANCE_PT
  ]
  in_column = set(frontier)
  for seed in frontier:
    for word in words:
      if (
          word not in exclude
          and word not in in_column
          and abs(word.top - seed.top) <= _LINE_ALIGN_TOLERANCE_PT
          and _SUBSCRIPT_MIN_DX_PT
          <= word.x0 - seed.x1
          <= _MAX_COLUMN_WORD_GAP_PT
          and word.x1 - target_x0 <= _MAX_COLUMN_CELL_WIDTH_PT
      ):
        in_column.add(word)
        frontier.append(word)
  return [w for w in words if w in in_column]


def _rare_token_seed_words(
    words: Sequence[WordBox], cell_tokens: Sequence[str]
) -> list[WordBox]:
  """Returns words for the rarest `cell_tokens` that every valid match hits.

  Any valid match covers at least `min_matched` token positions in
  `cell_tokens` and therefore misses at most `n_tokens - min_matched`
  positions. Seeding from the rarest present tokens until their cumulative
  multiplicity exceeds the remaining miss budget guarantees every valid match
  contains at least one seed word.

  Args:
    words: Candidate words extracted from the page.
    cell_tokens: Normalized tokens of the target cell quote.

  Returns:
    Deduplicated `WordBox` instances matching the selected seed tokens.
  """
  min_overlap = text_provenance.min_overlap_for_tokens(cell_tokens)
  n_tokens = len(cell_tokens)
  min_matched = max(1, int(n_tokens * min_overlap + 0.9999))
  cell_token_counts = collections.Counter(cell_tokens)
  token_words: dict[str, list[WordBox]] = {}
  for tok, w_obj in flatten_word_tokens(words, cell_tokens):
    if tok in cell_token_counts:
      token_words.setdefault(tok, []).append(w_obj)
  present_tokens = sorted(
      token_words,
      key=lambda t: (len(token_words[t]), -len(t)),
  )
  missing_positions = sum(
      count
      for tok, count in cell_token_counts.items()
      if tok not in token_words
  )
  max_present_missed = max(0, n_tokens - min_matched - missing_positions)
  seed_tokens: list[str] = []
  covered_positions = 0
  for tok in present_tokens:
    seed_tokens.append(tok)
    covered_positions += cell_token_counts[tok]
    if covered_positions > max_present_missed:
      break
  seed_words: list[WordBox] = []
  seen_seeds: set[WordBox] = set()
  for tok in seed_tokens:
    for w_obj in token_words[tok]:
      if w_obj not in seen_seeds:
        seen_seeds.add(w_obj)
        seed_words.append(w_obj)
  return seed_words


def _local_column_cell_words(
    words: Sequence[WordBox],
    seed: WordBox,
    *,
    column_cache: (
        dict[
            float,
            tuple[
                list[WordBox], list[list[WordBox]], list[tuple[float, float]]
            ],
        ]
        | None
    ) = None,
) -> list[WordBox]:
  """Returns words in `seed`'s column vertically contiguous with `seed`."""
  col_key = round(seed.x0, 1)
  if column_cache is not None and col_key in column_cache:
    col_words, lines, bounds = column_cache[col_key]
  else:
    col_words = _column_words(words, seed.x0)
    lines = _cluster_aligned_words(col_words, by_x0=False)
    bounds = [
        (min(w.top for w in line), max(w.bottom for w in line))
        for line in lines
    ]
    if column_cache is not None:
      column_cache[col_key] = (col_words, lines, bounds)
  if len(col_words) <= 1:
    return col_words
  seed_idx = next((i for i, line in enumerate(lines) if seed in line), None)
  if seed_idx is None:
    seed_idx = next(
        (
            i
            for i, (line_top, line_bottom) in enumerate(bounds)
            if line_top <= seed.bottom and line_bottom >= seed.top
        ),
        None,
    )
  if seed_idx is None:
    return []
  lo = hi = seed_idx
  while lo > 0 and bounds[lo][0] - bounds[lo - 1][1] <= _MAX_INTRA_CELL_GAP_PT:
    lo -= 1
  while (
      hi + 1 < len(lines)
      and bounds[hi + 1][0] - bounds[hi][1] <= _MAX_INTRA_CELL_GAP_PT
  ):
    hi += 1
  kept = frozenset(itertools.chain.from_iterable(lines[lo : hi + 1]))
  return [w for w in col_words if w in kept]


def _are_vertically_contiguous_groups(
    groups: Sequence[Sequence[WordBox]],
) -> bool:
  """Returns whether vertical groups have no skipped-line gaps."""
  bounds = sorted(
      (min(w.top for w in g), max(w.bottom for w in g)) for g in groups if g
  )
  return all(
      curr_top - prev_bottom <= _MAX_INTRA_CELL_GAP_PT
      for (_, prev_bottom), (curr_top, _) in zip(bounds, bounds[1:])
  )


def _crosshair_candidate_bands(
    words: Sequence[WordBox], cell_tokens: Sequence[str]
) -> list[list[WordBox]]:
  """Returns horizontal row and local column word bands for `cell_tokens`."""
  bands: list[list[WordBox]] = []
  seen_tops: set[int] = set()
  seen_col_spans: set[tuple[int, int, int]] = set()
  column_cache: dict[
      float,
      tuple[list[WordBox], list[list[WordBox]], list[tuple[float, float]]],
  ] = {}
  for seed in _rare_token_seed_words(words, cell_tokens):
    row_band = [
        w
        for w in words
        if abs(w.top - seed.top) <= _CROSSHAIR_BAND_TOLERANCE_PT
    ]
    bands.append([
        w
        for w in row_band
        if seed.x0 - _CELL_WINDOW_LEFT_PT
        <= w.x0
        <= seed.x1 + _CELL_WINDOW_RIGHT_PT
    ])
    top_bucket = round(seed.top / _BAND_BUCKET_PT)
    if top_bucket not in seen_tops:
      seen_tops.add(top_bucket)
      bands.append(row_band)
    col_band = _local_column_cell_words(words, seed, column_cache=column_cache)
    if col_band:
      span_key = (
          round(seed.x0 / _BAND_BUCKET_PT),
          round(min(w.top for w in col_band) / _BAND_BUCKET_PT),
          round(max(w.bottom for w in col_band) / _BAND_BUCKET_PT),
      )
      if span_key not in seen_col_spans:
        seen_col_spans.add(span_key)
        bands.append(col_band)
  return bands


def _exclude_anchor_words(
    band: Sequence[WordBox],
    non_cell_anchor_lists: Sequence[Sequence[str]],
) -> Sequence[WordBox]:
  """Returns `band` with words from `non_cell_anchor_lists` removed."""
  if not non_cell_anchor_lists:
    return band
  excluded: set[WordBox] = set()
  for anchor_tokens in non_cell_anchor_lists:
    for anchor_grp in _match_word_groups(band, anchor_tokens):
      excluded.update(anchor_grp)
  if not excluded:
    return band
  return [w for w in band if w not in excluded]


def _crosshair_candidate_groups(
    words: Sequence[WordBox],
    cell_tokens: Sequence[str],
    non_cell_anchor_lists: Sequence[Sequence[str]],
) -> list[tuple[tuple[WordBox, ...], ...]]:
  """Matches `cell_tokens` in candidate bands (minus anchors) and dedupes."""
  row_min_overlap = text_provenance.min_overlap_for_tokens(cell_tokens)
  candidates: dict[tuple[tuple[WordBox, ...], ...], None] = {}

  remaining = list(_exclude_anchor_words(words, non_cell_anchor_lists))
  for _ in range(_MAX_FULL_PAGE_MULTI_GROUP_MATCHES):
    full_groups = _match_word_groups(
        remaining, cell_tokens, min_overlap=row_min_overlap
    )
    if not _is_multi_group_quote(
        full_groups, cell_tokens, min_overlap=row_min_overlap
    ):
      break
    kept_full = _keep_groups_adding_tokens(full_groups, cell_tokens)
    candidates[tuple(tuple(grp) for grp in kept_full)] = None
    matched_words = frozenset(itertools.chain.from_iterable(kept_full))
    remaining = [w for w in remaining if w not in matched_words]

  for band in _crosshair_candidate_bands(words, cell_tokens):
    if not band:
      continue
    filtered = _exclude_anchor_words(band, non_cell_anchor_lists)
    if not filtered:
      continue
    groups = _match_word_groups(
        filtered, cell_tokens, min_overlap=row_min_overlap
    )
    if not groups:
      continue
    if _is_multi_group_quote(groups, cell_tokens, min_overlap=row_min_overlap):
      kept_groups = _keep_groups_adding_tokens(groups, cell_tokens)
      if not _are_vertically_contiguous_groups(kept_groups):
        for grp in groups:
          candidates[(tuple(grp),)] = None
        continue
      candidates[tuple(tuple(grp) for grp in kept_groups)] = None
    else:
      for grp in groups:
        candidates[(tuple(grp),)] = None
  return list(candidates)


@dataclasses.dataclass(frozen=True, order=True)
class _CrosshairScore:
  """Lexicographic ranking key for a candidate crosshair word group."""

  matched_token_count: int
  sibling_score: float
  anchor_score: float
  horiz_alignment_score: float
  matched_char_len: int
  neg_first_token_index: int
  neg_vertical_span: float
  # Breaks ties between identical cells in adjacent rows, whose row bands
  # overlap and so each reach the other row's label.
  same_line_anchor_score: float
  neg_horizontal_span: float


def _token_overlap(words: Sequence[WordBox], tokens: Sequence[str]) -> float:
  """Returns the fraction of `tokens` present in `words`."""
  pool_tokens = {t for t, _ in flatten_word_tokens(words, tokens)}
  return text_provenance.quote_overlap(tokens, pool_tokens)


def _score_crosshair_group(
    group: Sequence[WordBox],
    words: Sequence[WordBox],
    cell_tokens: Sequence[str],
    anchor_token_lists: Sequence[Sequence[str]],
    sibling_token_lists: Sequence[Sequence[str]],
) -> _CrosshairScore | None:
  """Scores a candidate cell group by 2D row/column alignment with anchors."""
  if not group:
    return None
  group_set = frozenset(group)
  group_tokens = {t for t, _ in flatten_word_tokens(group, cell_tokens)}
  matched_indices = [
      i for i, tok in enumerate(cell_tokens) if tok in group_tokens
  ]
  if len(matched_indices) / len(
      cell_tokens
  ) < text_provenance.min_overlap_for_tokens(cell_tokens):
    return None

  grp_x0 = min(w.x0 for w in group)
  grp_left = grp_x0 - _BOX_MARGIN_PT
  grp_top = min(w.top for w in group) - _BOX_MARGIN_PT
  grp_right = max(w.x1 for w in group) + _BOX_MARGIN_PT
  grp_bottom = max(w.bottom for w in group) + _BOX_MARGIN_PT

  horiz_margin = _BOX_MARGIN_PT + _CROSSHAIR_BAND_TOLERANCE_PT
  horiz_other = [
      w
      for w in words
      if w not in group_set
      and any(
          g.top - horiz_margin <= w.top <= g.bottom + horiz_margin
          for g in group
      )
  ]
  vert_other = _column_words(words, grp_x0, exclude=group_set)
  cross_other = horiz_other + vert_other
  vert_anchor_margin = _BOX_MARGIN_PT + _ANCHOR_COLUMN_SLACK_PT
  wide_vert_other = [
      w
      for w in words
      if w not in group_set
      and any(
          g.x0 - vert_anchor_margin <= w.x0 <= g.x1 + vert_anchor_margin
          for g in group
      )
  ]
  anchor_cross = horiz_other + wide_vert_other
  same_line_other = [
      w
      for w in horiz_other
      if any(abs(w.top - g.top) <= _LINE_ALIGN_TOLERANCE_PT for g in group)
  ]

  cell_token_set = set(cell_tokens)
  anchor_score = 0.0
  horiz_anchor_score = 0.0
  same_line_anchor_score = 0.0
  for anchor_tokens in anchor_token_lists:
    non_cell = [t for t in anchor_tokens if t not in cell_token_set]
    check_tokens = non_cell or anchor_tokens
    pool = anchor_cross if non_cell else (*anchor_cross, *group)
    overlap = _token_overlap(pool, check_tokens)
    if overlap >= _CANDIDATE_PAGE_OVERLAP:
      weight = 1.0 if non_cell else _SELF_ANCHOR_WEIGHT
      anchor_score += weight * overlap
      horiz_pool = horiz_other if non_cell else (*horiz_other, *group)
      horiz_overlap = _token_overlap(horiz_pool, check_tokens)
      if horiz_overlap >= _CANDIDATE_PAGE_OVERLAP:
        horiz_anchor_score += weight * horiz_overlap
      if non_cell:
        same_line_anchor_score += _token_overlap(same_line_other, check_tokens)

  sibling_score = 0.0
  horiz_sibling_score = 0.0
  for sib_tokens in sibling_token_lists:
    check_sib = [t for t in sib_tokens if t not in cell_token_set] or sib_tokens
    overlap = _token_overlap(cross_other, check_sib)
    min_sib_overlap = text_provenance.min_overlap_for_tokens(check_sib)
    if overlap >= min_sib_overlap:
      sibling_score += overlap
      horiz_sib_overlap = _token_overlap(horiz_other, check_sib)
      if horiz_sib_overlap >= min_sib_overlap:
        horiz_sibling_score += horiz_sib_overlap

  if anchor_score <= 0.0 and sibling_score <= 0.0:
    return None
  return _CrosshairScore(
      matched_token_count=len(matched_indices),
      sibling_score=round(sibling_score, 4),
      anchor_score=round(anchor_score, 4),
      horiz_alignment_score=round(horiz_sibling_score + horiz_anchor_score, 4),
      matched_char_len=sum(len(cell_tokens[i]) for i in matched_indices),
      neg_first_token_index=-matched_indices[0],
      neg_vertical_span=-round(grp_bottom - grp_top, 1),
      same_line_anchor_score=round(same_line_anchor_score, 4),
      neg_horizontal_span=-round(grp_right - grp_left, 1),
  )


def _best_crosshair_groups(
    words: Sequence[WordBox],
    cell_tokens: Sequence[str],
    anchor_segs: Sequence[str],
    sibling_quotes: Sequence[str] = (),
) -> Sequence[Sequence[WordBox]]:
  """Returns the cell's word groups best aligned with anchors and siblings.

  Args:
    words: The page's words in reading order.
    cell_tokens: Alphanumeric tokens of the cell text.
    anchor_segs: Row or column anchor segments for the cell.
    sibling_quotes: Other field quotes on the page, used to line up the cell.

  Returns:
    The best-aligned word groups, or empty if no candidate lines up with
    `anchor_segs` or `sibling_quotes`.
  """
  anchor_token_lists = [
      toks
      for seg in anchor_segs
      if (toks := text_provenance.tokenize_alnum(seg))
  ]
  cell_token_list = list(cell_tokens)
  sibling_token_lists = [
      toks
      for q in sibling_quotes
      if (
          toks := text_provenance.tokenize_alnum(
              _split_cell_and_anchor(q, None)[0]
          )
      )
      and toks != cell_token_list
  ]
  if not anchor_token_lists and not sibling_token_lists:
    return []

  cell_token_set = set(cell_token_list)
  non_cell_anchor_lists = [
      nc
      for a in anchor_token_lists
      if (nc := [t for t in a if t not in cell_token_set])
  ]
  scored: list[tuple[_CrosshairScore, tuple[tuple[WordBox, ...], ...]]] = []
  anchor_exclusions = (
      (non_cell_anchor_lists, ()) if non_cell_anchor_lists else ((),)
  )
  for exclusion_lists in anchor_exclusions:
    candidates = _crosshair_candidate_groups(
        words,
        cell_token_list,
        exclusion_lists,
    )
    scored = [
        (score, cand_groups)
        for cand_groups in candidates
        if (
            score := _score_crosshair_group(
                list(itertools.chain.from_iterable(cand_groups)),
                words,
                cell_token_list,
                anchor_token_lists,
                sibling_token_lists,
            )
        )
        is not None
    ]
    if scored:
      break
  if not scored:
    return []
  best_groups = max(scored, key=lambda item: item[0])[1]
  return _select_groups(
      best_groups,
      cell_token_list,
      min_overlap=text_provenance.min_overlap_for_tokens(cell_token_list),
  )


def _split_cell_and_anchor(
    quote: str, row_anchor: str | None
) -> tuple[str, list[str]]:
  """Splits a quote into its cell text and the row-anchor segments to match.

  The last segment of a composite `quote` is the cell value. Any earlier
  segments are anchors embedded in the quote, matched after `row_anchor`'s own
  segments. For example (`quote`, `row_anchor` -> result):

  *   `"0.736546"`, `None` -> `("0.736546", [])`
  *   `"55 Cnc e | Pe (d) | 0.736546"`, `None` ->
      `("0.736546", ["55 Cnc e", "Pe (d)"])`
  *   `"Pe (d) | 0.736546"`, `"55 Cnc e"` ->
      `("0.736546", ["55 Cnc e", "Pe (d)"])`
  *   `"0.736546"`, `"--"` -> `("0.736546", [])` (no alphanumeric anchor)

  Args:
    quote: Raw quote, optionally prefixed by `|`-separated anchor segments.
    row_anchor: Separately supplied row anchor, or `None`.

  Returns:
    The cell text and the anchor segments, which are empty when neither
    `row_anchor` nor `quote` supplies an alphanumeric anchor.
  """
  if text_provenance.is_composite_quote(quote):
    *embedded_segs, cell_text = text_provenance.split_composite_quote(quote)
  else:
    embedded_segs, cell_text = [], quote
  if not row_anchor or not text_provenance.has_alnum_token(row_anchor):
    return cell_text, embedded_segs
  if text_provenance.is_composite_quote(row_anchor):
    return cell_text, [
        *text_provenance.split_composite_quote(row_anchor),
        *embedded_segs,
    ]
  return cell_text, [row_anchor, *embedded_segs]


def _join_hyphenated_words(
    words: Sequence[WordBox],
    target_tokens: Collection[str],
) -> list[WordBox]:
  """Joins line-break hyphenated word pairs whose combined token is sought."""
  joined: list[WordBox] = []
  for word in words:
    if joined and joined[-1].has_line_break_hyphen:
      prev = joined[-1]
      if prev.tokens and word.tokens:
        combined = prev.tokens[-1] + word.tokens[0]
        if combined in target_tokens:
          line_height = max(prev.bottom - prev.top, word.bottom - word.top)
          adjacent_line = abs(word.top - prev.top) <= 2.5 * line_height
          joined[-1] = WordBox(
              text=f"{prev.text}{word.text}",
              tokens=(*prev.tokens[:-1], combined, *word.tokens[1:]),
              x0=min(prev.x0, word.x0) if adjacent_line else prev.x0,
              top=min(prev.top, word.top) if adjacent_line else prev.top,
              x1=max(prev.x1, word.x1) if adjacent_line else prev.x1,
              bottom=(
                  max(prev.bottom, word.bottom)
                  if adjacent_line
                  else prev.bottom
              ),
              has_line_break_hyphen=word.has_line_break_hyphen,
              parts=(*(prev.parts or (prev,)), word),
          )
          continue
    joined.append(word)
  return joined


def _expand_word_parts(
    groups: Sequence[Sequence[WordBox]],
    *,
    all_words: Sequence[WordBox],
) -> list[list[WordBox]]:
  """Splits any hyphen-joined words in `groups` back into per-line rects."""
  expanded: list[WordBox] = []
  has_joined = False
  for group in groups:
    for word in group:
      if word.parts:
        has_joined = True
        expanded.extend(word.parts)
      else:
        expanded.append(word)
  if not has_joined:
    return [list(group) for group in groups]
  return _group_span_lines(expanded, all_words=all_words)


def match_anchored_word_groups(
    words: Sequence[WordBox],
    quote: str,
    *,
    row_anchor: str | None = None,
    require_anchor: bool = False,
    sibling_quotes: Sequence[str] = (),
) -> Sequence[Sequence[WordBox]]:
  """Returns the word groups of the quoted cell, or of a multi-line quote.

  Args:
    words: The page's words in reading order.
    quote: The quote, optionally prefixed by `|`-separated anchor segments.
    row_anchor: Separately supplied row or column anchor, or `None`.
    require_anchor: Whether to return no match rather than ignore anchors that
      don't line up with the cell.
    sibling_quotes: Other field quotes on the page, used to line up the cell.

  Returns:
    One word group per matched line or cell span, or `[]` if `quote` isn't on
    the page.
  """
  cell_text, anchor_segs = _split_cell_and_anchor(quote, row_anchor)
  cell_tokens = text_provenance.tokenize_alnum(cell_text)
  if not cell_tokens:
    return []
  target_tokens = set(cell_tokens)
  for seg in (*anchor_segs, *sibling_quotes):
    target_tokens.update(text_provenance.tokenize_alnum(seg))
  search_words = _join_hyphenated_words(words, target_tokens)
  if anchor_segs or sibling_quotes:
    if crosshair_groups := _best_crosshair_groups(
        search_words, cell_tokens, anchor_segs, sibling_quotes
    ):
      return _expand_word_parts(crosshair_groups, all_words=words)
  if require_anchor:
    return []
  min_overlap = text_provenance.min_overlap_for_tokens(cell_tokens)
  matched_groups = _select_groups(
      _match_word_groups(search_words, cell_tokens, min_overlap=min_overlap),
      cell_tokens,
      min_overlap=min_overlap,
  )
  return _expand_word_parts(matched_groups, all_words=words)


def _match_quote_on_page(
    words: Sequence[WordBox],
    *,
    quote: str,
    quote_tokens: Sequence[str],
    row_anchor: str | None,
    single_cell_box: bool,
    sibling_quotes: Sequence[str],
    require_anchor: bool,
) -> Sequence[Sequence[WordBox]]:
  """Returns the word groups matching `quote` on one page, or `[]`."""
  if single_cell_box or row_anchor:
    return match_anchored_word_groups(
        words,
        quote,
        row_anchor=row_anchor,
        require_anchor=require_anchor,
        sibling_quotes=sibling_quotes,
    )
  search_words = _join_hyphenated_words(words, set(quote_tokens))
  return _expand_word_parts(
      _match_word_groups(search_words, quote_tokens), all_words=words
  )


def charbox_to_top_left(
    left: float,
    bottom: float,
    right: float,
    top: float,
    rotation: int,
    page_w: float,
    page_h: float,
) -> tuple[float, float, float, float]:
  """Maps an unrotated bottom-left box onto the page as it is displayed.

  PDFium character boxes and raw PDF page boxes use unrotated user space with
  y pointing up, whatever the page's /Rotate. After shifting by the page's
  origin so the bottom-left corner is `(0, 0)`, this maps the box onto the
  displayed page, turned clockwise by `rotation` degrees, with the origin at
  its top-left corner and y pointing down.

  Args:
    left: The box's left edge relative to the unrotated page's left edge.
    bottom: The box's bottom edge relative to the unrotated page's bottom edge.
    right: The box's right edge relative to the unrotated page's left edge.
    top: The box's top edge relative to the unrotated page's bottom edge.
    rotation: The page's clockwise rotation in degrees: 0, 90, 180 or 270. Any
      other value is treated as 0.
    page_w: The displayed page's width in points, as `PdfPage.get_size()`
      returns it (the unrotated height if `rotation` is 90 or 270).
    page_h: The displayed page's height in points.

  Returns:
    The box's `(x0, top, x1, bottom)` in points from the displayed page's
    top-left corner.
  """
  if rotation == 90:
    return bottom, left, top, right
  if rotation == 180:
    return page_w - right, bottom, page_w - left, top
  if rotation == 270:
    return page_w - top, page_h - right, page_w - bottom, page_h - left
  return left, page_h - top, right, page_h - bottom


@functools.lru_cache(maxsize=16)
def _pdfium_doc(resolved_pdf_path: str, mtime: float) -> Any:
  """Opens and caches a pypdfium2 PdfDocument handle."""
  del mtime
  doc = pdfium.PdfDocument(resolved_pdf_path)
  _OPEN_DOCS.append(doc)
  return doc


@functools.lru_cache(maxsize=512)
def _pdfium_page_summary(
    resolved_pdf_path: str, mtime: float, page_idx: int
) -> tuple[float, float, str, frozenset[str]]:
  """Returns `(page_w, page_h, full_text, token_set)` for a 1-indexed page."""
  doc = _pdfium_doc(resolved_pdf_path, mtime)
  page = doc[page_idx - 1]
  w, h = page.get_size()
  page_w = max(float(w or _DEFAULT_PAGE_WIDTH_PT), 1.0)
  page_h = max(float(h or _DEFAULT_PAGE_HEIGHT_PT), 1.0)
  tp = page.get_textpage()
  # Pass the range: with default arguments, pypdfium2 4.x returns the text of
  # get_text_bounded(), whose offsets don't line up with char indices.
  full_text = tp.get_text_range(0, tp.count_chars()) or ""
  raw_tokens = text_provenance.tokenize_alnum(full_text)
  dehyphenated_text = full_text.replace("\ufffe", "").replace("\x02", "")
  joined_tokens = (
      text_provenance.tokenize_alnum(dehyphenated_text)
      if dehyphenated_text != full_text
      else ()
  )
  tok_set = frozenset((*raw_tokens, *joined_tokens))
  return page_w, page_h, full_text, tok_set


def _char_index(textpage: pdfium.PdfTextPage, text_index: int) -> int:
  """Returns the index of the PDFium char at `text_index` in the page's text.

  PDFium leaves a character it can't map to Unicode (e.g. a degree sign set in
  a symbol font) out of the page's text but still counts it as a char, so every
  later character's char index is higher than its index in the text.

  Args:
    textpage: The page's PDFium text page.
    text_index: The character's index in the text PDFium returns for the page.

  Returns:
    The character's char index, or `text_index` if PDFium doesn't know it.
  """
  char_index = pdfium.raw.FPDFText_GetCharIndexFromTextIndex(
      textpage, text_index
  )
  return char_index if char_index >= 0 else text_index


def _is_text_object_clipped_out(text_obj: Any) -> bool:
  """Returns whether `text_obj` lies completely outside its local clip path."""
  clip_path = pdfium.raw.FPDFPageObj_GetClipPath(text_obj)
  if not clip_path:
    return False
  num_paths = pdfium.raw.FPDFClipPath_CountPaths(clip_path)
  if num_paths <= 0:
    return False
  ix0, iy0, ix1, iy1 = float("-inf"), float("-inf"), float("inf"), float("inf")
  found_path = False
  x, y = ctypes.c_float(), ctypes.c_float()
  for path_idx in range(num_paths):
    xs, ys = [], []
    for seg_idx in range(
        pdfium.raw.FPDFClipPath_CountPathSegments(clip_path, path_idx)
    ):
      seg = pdfium.raw.FPDFClipPath_GetPathSegment(clip_path, path_idx, seg_idx)
      if seg and pdfium.raw.FPDFPathSegment_GetPoint(
          seg, ctypes.byref(x), ctypes.byref(y)
      ):
        xs.append(x.value)
        ys.append(y.value)
    if xs:
      found_path = True
      ix0, iy0 = max(ix0, min(xs)), max(iy0, min(ys))
      ix1, iy1 = min(ix1, max(xs)), min(iy1, max(ys))
  if not found_path:
    return False
  if ix0 > ix1 or iy0 > iy1:
    return True
  l, b, r, t = (ctypes.c_float() for _ in range(4))
  if not pdfium.raw.FPDFPageObj_GetBounds(
      text_obj,
      ctypes.byref(l),
      ctypes.byref(b),
      ctypes.byref(r),
      ctypes.byref(t),
  ):
    return False
  tol = _CLIP_BOX_TOLERANCE_PT
  return (
      r.value < ix0 - tol
      or l.value > ix1 + tol
      or t.value < iy0 - tol
      or b.value > iy1 + tol
  )


def _get_text_object_fn() -> Any:
  """Returns `FPDFText_GetTextObject` if available, logging once if absent."""
  fn = getattr(pdfium.raw, "FPDFText_GetTextObject", None)
  if fn is None and "FPDFText_GetTextObject" not in _WARNED_MISSING_APIS:
    _WARNED_MISSING_APIS.add("FPDFText_GetTextObject")
    logging.warning(
        "FPDFText_GetTextObject is unavailable in this pypdfium2 build;"
        " skipping PDF clip-path filtering."
    )
  return fn


def _is_char_clipped_out(
    get_text_object: Any,
    textpage: pdfium.PdfTextPage,
    char_idx: int,
    clip_cache: dict[int, bool],
) -> bool:
  """Returns whether `char_idx`'s text object lies outside its clip path."""
  if get_text_object is None:
    return False
  text_obj = get_text_object(textpage, char_idx)
  if not text_obj:
    return False
  ptr = ctypes.cast(text_obj, ctypes.c_void_p).value
  if ptr is None:
    return False
  cached = clip_cache.get(ptr)
  if cached is None:
    cached = _is_text_object_clipped_out(text_obj)
    clip_cache[ptr] = cached
  return cached


def _is_outside_visible_page(
    x0: float,
    top: float,
    x1: float,
    bottom: float,
    page_w: float,
    page_h: float,
) -> bool:
  """Returns whether a displayed top-left box lies completely off the page."""
  return x1 <= 0.0 or x0 >= page_w or bottom <= 0.0 or top >= page_h


@functools.lru_cache(maxsize=256)
def _pdfium_page_words(
    resolved_pdf_path: str, mtime: float, page_idx: int
) -> tuple[float, float, tuple[WordBox, ...]]:
  """Extracts word bounding boxes for a single 1-indexed page via pypdfium2."""
  doc = _pdfium_doc(resolved_pdf_path, mtime)
  page_w, page_h, full_text, _ = _pdfium_page_summary(
      resolved_pdf_path, mtime, page_idx
  )
  page = doc[page_idx - 1]
  rotation = page.get_rotation()
  origin_x, origin_y, _, _ = page.get_bbox()
  tp = page.get_textpage()
  # PDFium counts a character outside the BMP (e.g. a math italic letter) as
  # two chars, so map each offset in `full_text` to its index in PDFium's text.
  text_indices: list[int] = []
  text_idx = 0
  for ch in full_text:
    text_indices.append(text_idx)
    text_idx += 2 if ord(ch) > 0xFFFF else 1
  words: list[WordBox] = []
  clip_cache: dict[int, bool] = {}
  get_text_object = _get_text_object_fn()
  # PDFium joins the halves of a word hyphenated at a line break with U+FFFE
  # (U+0002 in older versions) and no space, so split there too. Otherwise the
  # word's box would span both lines.
  for match in _PDFIUM_WORD_RE.finditer(full_text):
    word_str = match.group(0)
    toks = tuple(text_provenance.tokenize_alnum(word_str))
    if not toks:
      continue
    start = _char_index(tp, text_indices[match.start()])
    end = _char_index(tp, text_indices[match.end() - 1])
    xs0: list[float] = []
    ys0: list[float] = []
    xs1: list[float] = []
    ys1: list[float] = []
    probe_indices = (start, end) if end > start else (start,)
    for idx in probe_indices:
      if _is_char_clipped_out(get_text_object, tp, idx, clip_cache):
        continue
      try:
        left, bottom, right, top = tp.get_charbox(idx, loose=True)
      except pdfium.PdfiumError:
        continue  # PDFium has no box for this character; use the other end.
      if right > left and top > bottom:
        x0, y0, x1, y1 = charbox_to_top_left(
            float(left) - origin_x,
            float(bottom) - origin_y,
            float(right) - origin_x,
            float(top) - origin_y,
            rotation,
            page_w,
            page_h,
        )
        xs0.append(x0)
        ys0.append(y0)
        xs1.append(x1)
        ys1.append(y1)
    if xs0:
      word_x0, word_top, word_x1, word_bottom = (
          min(xs0),
          min(ys0),
          max(xs1),
          max(ys1),
      )
      if _is_outside_visible_page(
          word_x0, word_top, word_x1, word_bottom, page_w, page_h
      ):
        continue
      words.append(
          WordBox(
              text=word_str,
              tokens=toks,
              x0=word_x0,
              top=word_top,
              x1=word_x1,
              bottom=word_bottom,
              has_line_break_hyphen=(
                  match.end() < len(full_text)
                  and full_text[match.end()] in _PDFIUM_LINE_BREAK_HYPHENS
              ),
          )
      )
  return page_w, page_h, tuple(words)


@functools.lru_cache(maxsize=16)
def _pdfplumber_doc(resolved_pdf_path: str, mtime: float) -> Any:
  """Opens and caches a pdfplumber PDF handle."""
  del mtime
  pdf = pdfplumber.open(resolved_pdf_path)
  _OPEN_DOCS.append(pdf)
  return pdf


def _order_pdf_box(box: Sequence[float]) -> tuple[float, float, float, float]:
  """Returns `(left, bottom, right, top)` for a raw PDF box array.

  Unlike `BoundingBox`, raw PDF `/MediaBox` and `/CropBox` arrays may specify
  any two diagonally opposite corners (ISO 32000-1 section 7.9.5).

  Args:
    box: Four-element raw PDF rectangle `[x0, y0, x1, y1]`.
  """
  x0, y0, x1, y1 = (float(coordinate) for coordinate in box)
  return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


@functools.lru_cache(maxsize=256)
def _pdfplumber_page_words(
    resolved_pdf_path: str, mtime: float, page_idx: int, x_tolerance: float
) -> tuple[float, float, tuple[WordBox, ...]]:
  """Returns `(page_w, page_h, words)` for a 1-indexed page via pdfplumber."""
  pdf = _pdfplumber_doc(resolved_pdf_path, mtime)
  page = pdf.pages[page_idx - 1]
  media_left, media_bottom, media_right, media_top = _order_pdf_box(
      page.page_obj.mediabox
  )
  crop_left, crop_bottom, crop_right, crop_top = _order_pdf_box(
      page.page_obj.cropbox
  )
  visible_x0, visible_top, visible_x1, visible_bottom = charbox_to_top_left(
      max(media_left, crop_left) - media_left,
      max(media_bottom, crop_bottom) - media_bottom,
      min(media_right, crop_right) - media_left,
      min(media_top, crop_top) - media_bottom,
      page.rotation,
      max(float(page.width or _DEFAULT_PAGE_WIDTH_PT), 1.0),
      max(float(page.height or _DEFAULT_PAGE_HEIGHT_PT), 1.0),
  )
  origin_x = float(page.mediabox[0]) + visible_x0
  origin_top = float(page.mediabox[1]) + visible_top
  page_w = max(visible_x1 - visible_x0, 1.0)
  page_h = max(visible_bottom - visible_top, 1.0)
  raw_words = page.extract_words(x_tolerance=x_tolerance) or []
  words: list[WordBox] = []
  for raw_word in raw_words:
    word_text = str(raw_word.get("text", ""))
    toks = tuple(text_provenance.tokenize_alnum(word_text))
    if not toks:
      continue
    word_x0 = float(raw_word["x0"]) - origin_x
    word_top = float(raw_word["top"]) - origin_top
    word_x1 = float(raw_word["x1"]) - origin_x
    word_bottom = float(raw_word["bottom"]) - origin_top
    if _is_outside_visible_page(
        word_x0, word_top, word_x1, word_bottom, page_w, page_h
    ):
      continue
    words.append(
        WordBox(
            text=word_text,
            tokens=toks,
            x0=word_x0,
            top=word_top,
            x1=word_x1,
            bottom=word_bottom,
        )
    )
  return page_w, page_h, tuple(words)


def pages_in_search_order(
    num_pages: int, preferred_page: int | None
) -> list[int]:
  """Returns `1..num_pages`, placing `preferred_page` first if in range."""
  pages = list(range(1, num_pages + 1))
  if preferred_page is not None and 1 <= preferred_page <= num_pages:
    pages.remove(preferred_page)
    pages.insert(0, preferred_page)
  return pages


@functools.lru_cache(maxsize=512)
def _find_and_compute_pdf_quote_boxes_cached(
    resolved_pdf_path: str,
    mtime: float,
    quote: str,
    preferred_page: int | None = None,
    row_anchor: str | None = None,
    single_cell_box: bool = False,
    sibling_quotes: tuple[str, ...] = (),
    allow_unanchored_fallback: bool = False,
) -> tuple[int | None, dict[str, float] | None, tuple[dict[str, float], ...]]:
  """Cached implementation of PDF quote page and bounding-box search.

  Nuance on `row_anchor` strictness:
  - When a provenance explicitly sets `row_anchor` (or embeds `"anchor |
    value"` segments in `quote`) and `allow_unanchored_fallback` is `False`, the
    anchor is required to match on the page (`anchor_passes = (True,)`). If the
    explicit anchor is absent or does not align with the cell value,
    verification fails (`None`) rather than silently dropping the anchor and
    matching an unanchored cell from another row (e.g. a different `"Yes"` or
    `"48.5"`).
  - When `allow_unanchored_fallback` is `True` (used only when `row_anchor` was
    inherited from the parent record's defaults, or when only `sibling_quotes`
    hints are present without an explicit anchor), Pass 1 (`require_anchor =
    True`) tries anchored crosshair disambiguation first, and Pass 2
    (`require_anchor = False`) falls back to unanchored matching so a field
    overriding `page_number` to a prose page does not fail when the parent
    table's `row_anchor` is absent from that page.

  Args:
    resolved_pdf_path: Absolute path to the PDF file.
    mtime: Modification time of `resolved_pdf_path` for cache invalidation.
    quote: Target quote or cell text (`"anchor | value"` or `"value"`).
    preferred_page: Optional 1-indexed page number checked first.
    row_anchor: Optional row/column disambiguation anchor text.
    single_cell_box: Whether to return a single tight cell box (`[box]`).
    sibling_quotes: Other field quotes on the same page used for crosshair
      alignment.
    allow_unanchored_fallback: Whether to fall back to an unanchored pass when
      `row_anchor` was inherited from a parent record default rather than
      explicitly specified on the provenance.

  Returns:
    `(detected_page, box, rects)` or `(None, None, ())` when no match is found.
  """
  quote_tokens = text_provenance.tokenize_alnum(quote)
  if not quote_tokens:
    return None, None, ()
  has_embedded_anchor = text_provenance.is_composite_quote(quote)
  has_explicit_anchor = bool(
      (row_anchor and text_provenance.tokenize_alnum(row_anchor))
      or has_embedded_anchor
  )
  has_any_anchor = has_explicit_anchor or bool(
      single_cell_box and sibling_quotes
  )
  anchor_tokens = text_provenance.tokenize_alnum(row_anchor or "")

  if not has_any_anchor:
    anchor_passes: tuple[bool, ...] = (False,)
  elif has_explicit_anchor and not allow_unanchored_fallback:
    anchor_passes = (True,)
  else:
    anchor_passes = (True, False)

  # Fast vector-safe path via pypdfium2 (handles tight kerning and avoids
  # pdfminer hangs on pages with dense vector scatterplots). Tries all
  # anchor_passes on pypdfium2 before falling back to pdfplumber so that an
  # unaligned sibling or inherited anchor on a vector-heavy page never triggers
  # pdfminer parsing before the unanchored pypdfium2 pass runs.
  pdfium_candidate_pages: list[int] | None = None
  anchorless_pages: set[int] = set()
  checked_visible_pages: set[int] = set()
  invisible_pages: set[int] = set()
  try:
    num_pages = len(_pdfium_doc(resolved_pdf_path, mtime))
    if num_pages > 0:
      pdfium_candidate_pages = []
      for p_idx in pages_in_search_order(num_pages, preferred_page):
        _, _, _, tok_set = _pdfium_page_summary(resolved_pdf_path, mtime, p_idx)
        if (
            text_provenance.quote_overlap(quote_tokens, tok_set)
            < _CANDIDATE_PAGE_OVERLAP
        ):
          continue
        pdfium_candidate_pages.append(p_idx)
        if (
            anchor_tokens
            and text_provenance.quote_overlap(anchor_tokens, tok_set)
            < _CANDIDATE_PAGE_OVERLAP
        ):
          anchorless_pages.add(p_idx)
      for require_anchor_match in anchor_passes:
        match_on_page = functools.partial(
            _match_quote_on_page,
            quote=quote,
            quote_tokens=quote_tokens,
            row_anchor=row_anchor,
            single_cell_box=single_cell_box,
            sibling_quotes=sibling_quotes,
            require_anchor=require_anchor_match,
        )
        for p_idx in pdfium_candidate_pages:
          if p_idx in invisible_pages or (
              require_anchor_match and p_idx in anchorless_pages
          ):
            continue
          page_w, page_h, words = _pdfium_page_words(
              resolved_pdf_path, mtime, p_idx
          )
          if groups := match_on_page(words):
            box, rects = _group_boxes(groups, page_w, page_h)
            return p_idx, box, tuple(rects)
          if p_idx not in checked_visible_pages:
            checked_visible_pages.add(p_idx)
            visible_words = _join_hyphenated_words(
                words, {*quote_tokens, *anchor_tokens}
            )
            if (
                _token_overlap(visible_words, quote_tokens)
                < _CANDIDATE_PAGE_OVERLAP
            ):
              invisible_pages.add(p_idx)
            elif (
                anchor_tokens
                and _token_overlap(visible_words, anchor_tokens)
                < _CANDIDATE_PAGE_OVERLAP
            ):
              anchorless_pages.add(p_idx)
      if invisible_pages:
        pdfium_candidate_pages = [
            p for p in pdfium_candidate_pages if p not in invisible_pages
        ]
  except (pdfium.PdfiumError, OSError):
    # PDFium can't read this PDF, so let pdfplumber search every page.
    logging.exception(
        "PDFium failed on %s; falling back to pdfplumber.", resolved_pdf_path
    )
    pdfium_candidate_pages = None
    anchorless_pages.clear()

  # Fallback via cached per-page pdfplumber across multiple x_tolerance
  # values (restricted to pdfium_candidate_pages when pypdfium2 could read the
  # PDF, so that pdfminer never parses non-matching vector-heavy figure
  # pages).
  if pdfium_candidate_pages is not None and not pdfium_candidate_pages:
    return None, None, ()
  try:
    num_pages = len(_pdfplumber_doc(resolved_pdf_path, mtime).pages)
  except (OSError, *_PDFPLUMBER_ERRORS):
    logging.exception("pdfplumber failed to open %s.", resolved_pdf_path)
    return None, None, ()
  if pdfium_candidate_pages is not None:
    page_order = [p for p in pdfium_candidate_pages if p <= num_pages]
  else:
    page_order = pages_in_search_order(num_pages, preferred_page)

  failed_pages: set[int] = set()
  for require_anchor_match in anchor_passes:
    match_on_page = functools.partial(
        _match_quote_on_page,
        quote=quote,
        quote_tokens=quote_tokens,
        row_anchor=row_anchor,
        single_cell_box=single_cell_box,
        sibling_quotes=sibling_quotes,
        require_anchor=require_anchor_match,
    )
    for x_tol in _PDFPLUMBER_X_TOLERANCES:
      for p_idx in page_order:
        if p_idx in failed_pages or (
            require_anchor_match and p_idx in anchorless_pages
        ):
          continue
        try:
          page_w, page_h, words = _pdfplumber_page_words(
              resolved_pdf_path, mtime, p_idx, x_tol
          )
        except _PDFPLUMBER_ERRORS:
          failed_pages.add(p_idx)
          logging.exception(
              "pdfplumber failed on %s page %d.", resolved_pdf_path, p_idx
          )
          continue
        if groups := match_on_page(words):
          box, rects = _group_boxes(groups, page_w, page_h)
          return p_idx, box, tuple(rects)

  return None, None, ()


def verify_pdf_quote(
    claim: provenance_utils.PdfQuoteClaim,
    *,
    is_field_provenance: bool = False,
    sibling_quotes: Sequence[str] = (),
) -> provenance_utils.Provenance:
  """Returns `claim` with PDF highlight boxes; raises if the quote is absent.

  Args:
    claim: Resolved PDF quote claim to locate and box.
    is_field_provenance: If `True`, computes a tight single-cell box rather than
      boxes for every matched segment of `claim.target_text`.
    sibling_quotes: Other field quotes on the same page used to disambiguate the
      target cell.

  Returns:
    Verified `Provenance` with `PdfSource` page and normalized `[0, 1]` boxes.

  Raises:
    provenance_utils.ProvenanceVerificationError: If `claim.pdf_path` is not a
      readable PDF containing `claim.target_text`.
  """
  preview = claim.target_text[:_MAX_ERROR_QUOTE_PREVIEW_CHARS]
  not_found_msg = (
      f"target_text quote not found in PDF {claim.pdf_path.name}: {preview!r}"
  )
  if not claim.pdf_path.is_file():
    raise provenance_utils.ProvenanceVerificationError(not_found_msg)
  page_idx, box, rects = _find_and_compute_pdf_quote_boxes_cached(
      str(claim.pdf_path),
      text_provenance.file_mtime(claim.pdf_path),
      claim.target_text,
      preferred_page=(
          None
          if claim.page_number is provenance_utils.MISSING
          else claim.page_number
      ),
      row_anchor=claim.row_anchor or None,
      single_cell_box=is_field_provenance,
      sibling_quotes=tuple(sibling_quotes),
      allow_unanchored_fallback=claim.allow_unanchored_fallback,
  )
  if page_idx is None or box is None:
    raise provenance_utils.ProvenanceVerificationError(not_found_msg)
  bound_box = provenance_utils.BoundingBox(**box)
  return provenance_utils.Provenance(
      id=claim.id,
      paper_id=claim.paper_id,
      file_path=claim.pdf_path,
      source=provenance_utils.PdfSource(
          page_number=page_idx,
          box=bound_box,
          rects=tuple(provenance_utils.BoundingBox(**r) for r in rects)
          or (bound_box,),
          target_text=claim.target_text,
          is_table=claim.is_table,
      ),
      normalized=claim.normalized,
      row_anchor=claim.row_anchor,
  )


def clear_caches() -> None:
  """Closes open PDF document handles and clears all PDF LRU caches."""
  while _OPEN_DOCS:
    doc = _OPEN_DOCS.pop()
    close_fn = getattr(doc, "close", None)
    if callable(close_fn):
      try:
        close_fn()
      except Exception:
        logging.exception("Failed to close cached PDF handle.")
  _WARNED_MISSING_APIS.clear()
  for cached_fn in (
      _pdfium_doc,
      _pdfium_page_summary,
      _pdfium_page_words,
      _pdfplumber_doc,
      _pdfplumber_page_words,
      _find_and_compute_pdf_quote_boxes_cached,
  ):
    cached_fn.cache_clear()
