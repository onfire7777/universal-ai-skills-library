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

"""Tabular supplement (.xlsx, .xls, .csv, .tsv) row and cell verification."""

from collections.abc import Mapping, Sequence
import difflib
import functools
import math
import pathlib
import re
import sys
from typing import Any, Final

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
import text_provenance

_MIN_CANDIDATE_VALUE_LEN: Final[int] = 2
_MIN_ROW_QUOTE_TOKEN_LEN: Final[int] = 4
_MAX_TARGET_TEXT_CHARS: Final[int] = 300
_MIN_SUBSTRING_LEN: Final[int] = 3

_SUBSTRING_HEADER_SIMILARITY: Final[float] = 0.85
_WORD_OVERLAP_HEADER_SIMILARITY: Final[float] = 0.8
_SEQUENCE_RATIO_HEADER_WEIGHT: Final[float] = 0.4
_MIN_HEADER_SIMILARITY_FOR_FALLBACK: Final[float] = 0.8

_EXACT_CELL_MATCH_SCORE: Final[float] = 2.0
_ALLELE_CELL_MATCH_SCORE: Final[float] = 1.5
_SUBSTRING_CELL_MATCH_SCORE: Final[float] = 1.0

_NON_ALNUM_RE: Final[re.Pattern[str]] = re.compile(r"[^a-z0-9]+")
_IDENTIFIER_WORDS_RE: Final[re.Pattern[str]] = re.compile(
    r"[A-Z]+(?=[A-Z][a-z]|\b)|[A-Z]?[a-z]+|\d+"
)
_TRAILING_ZERO_DECIMAL_RE: Final[re.Pattern[str]] = re.compile(
    r"^([+-]?\d+)\.0+$"
)
_ALLELE_CHANGE_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:^|[^a-z0-9])([acgtn]+)\s*(?:>|->|/)\s*([acgtn]+)$",
    re.IGNORECASE,
)


@functools.lru_cache(maxsize=64)
def _read_tabular_cached(
    resolved_path: pathlib.Path, mtime: float
) -> tuple[file_parsers.TabularSheet, ...]:
  del mtime
  return tuple(file_parsers.read_tabular_file(str(resolved_path)))


def read_tabular(
    resolved_path: pathlib.Path,
) -> tuple[file_parsers.TabularSheet, ...]:
  """Reads sheets from a tabular file, cached by path and modification time."""
  return _read_tabular_cached(
      resolved_path, text_provenance.file_mtime(resolved_path)
  )


def _normalize_column_key(name: str) -> str:
  """Returns `name` in lowercase with all non-alphanumeric chars removed."""
  return _NON_ALNUM_RE.sub("", text_provenance.normalize_ws(name))


def _normalize_cell_scalar(value: Any) -> str:
  """Normalizes a cell or field value for comparison, stripping `.0`."""
  if value is None:
    return ""
  return _TRAILING_ZERO_DECIMAL_RE.sub(
      r"\1", text_provenance.normalize_ws(str(value))
  )


def column_header_similarity(field_name: str, column_name: str) -> float:
  """Returns a `[0.0, 1.0]` similarity score between a field and column name.

  Ranks exact normalized matches (`1.0`), substring containment (`0.85`),
  shared identifier words or prefixes (`0.80` to `0.84`), and weighted
  character sequence ratio (`0.0` to `0.4`).

  Args:
    field_name: Record field key.
    column_name: Spreadsheet column header.
  """
  norm_field = _normalize_column_key(field_name)
  norm_column = _normalize_column_key(column_name)
  if not norm_field or not norm_column:
    return 0.0
  if norm_field == norm_column:
    return 1.0
  if min(len(norm_field), len(norm_column)) >= _MIN_SUBSTRING_LEN and (
      norm_field in norm_column or norm_column in norm_field
  ):
    return _SUBSTRING_HEADER_SIMILARITY
  field_words = {w.lower() for w in _IDENTIFIER_WORDS_RE.findall(field_name)}
  col_words = {w.lower() for w in _IDENTIFIER_WORDS_RE.findall(column_name)}
  if shared_words := (field_words & col_words):
    coverage = len(shared_words) / max(len(field_words), len(col_words))
    return _WORD_OVERLAP_HEADER_SIMILARITY + 0.04 * coverage
  prefix_matches = sum(
      1
      for fw in field_words
      if any(
          min(len(fw), len(cw)) >= _MIN_SUBSTRING_LEN
          and (fw.startswith(cw) or cw.startswith(fw))
          for cw in col_words
      )
  )
  if prefix_matches:
    coverage = prefix_matches / max(len(field_words), len(col_words))
    return _WORD_OVERLAP_HEADER_SIMILARITY + 0.03 * coverage
  return (
      _SEQUENCE_RATIO_HEADER_WEIGHT
      * difflib.SequenceMatcher(None, norm_field, norm_column).ratio()
  )


def _cell_value_match_score(
    cell_value: Any, candidate_texts: Sequence[str]
) -> float:
  """Scores how well a spreadsheet cell value matches candidate field texts."""
  norm_cell = _normalize_cell_scalar(cell_value)
  if not norm_cell:
    return 0.0
  best_score = 0.0
  allele_match = _ALLELE_CHANGE_RE.search(norm_cell)
  cell_alleles = (
      {allele_match.group(1).lower(), allele_match.group(2).lower()}
      if allele_match
      else set()
  )
  for candidate in candidate_texts:
    if norm_cell == candidate:
      return _EXACT_CELL_MATCH_SCORE
    if candidate in cell_alleles:
      best_score = max(best_score, _ALLELE_CELL_MATCH_SCORE)
    elif min(len(norm_cell), len(candidate)) >= _MIN_SUBSTRING_LEN and (
        norm_cell in candidate or candidate in norm_cell
    ):
      best_score = max(best_score, _SUBSTRING_CELL_MATCH_SCORE)
  return best_score


def _match_composite_allele_coords(
    all_coords: Mapping[str, str],
    matched_row: Mapping[str, Any],
    candidate_texts: Sequence[str],
) -> dict[str, str]:
  """Matches a `Ref>Alt` variant string to separate `Ref` and `Alt` columns."""
  for candidate in candidate_texts:
    allele_match = _ALLELE_CHANGE_RE.search(candidate)
    if not allele_match:
      continue
    ref_allele = allele_match.group(1).lower()
    alt_allele = allele_match.group(2).lower()
    ref_col = next(
        (
            col
            for col in all_coords
            if _normalize_cell_scalar(matched_row.get(col)) == ref_allele
            and "ref" in _normalize_column_key(col)
        ),
        None,
    )
    alt_col = next(
        (
            col
            for col in all_coords
            if col != ref_col
            and _normalize_cell_scalar(matched_row.get(col)) == alt_allele
            and "alt" in _normalize_column_key(col)
        ),
        None,
    )
    if ref_col is not None and alt_col is not None:
      return {ref_col: all_coords[ref_col], alt_col: all_coords[alt_col]}
  return {}


def narrow_cell_coords(
    all_coords: Mapping[str, str],
    req_coords: Mapping[str, str],
    field_name: str,
    *,
    matched_row: Mapping[str, Any],
    target_text: str = "",
    field_value: Any = None,
) -> dict[str, str]:
  """Narrows a row's cell coordinates to the column(s) backing `field_name`.

  Resolves columns in priority order: explicit non-row-wide `req_coords`,
  `req_coords[field_name]` on row-wide locators, exact or normalized header
  match on non-blank cells, `matched_row` cell-value or `Ref>Alt` allele-pair
  match, header similarity `>= 0.8` on non-blank cells, and single-column
  fallback when `all_coords` has at most one column.

  Args:
    all_coords: Column header to A1 coordinate mapping for the row.
    req_coords: Explicit `TableLocator.cell_coordinates` (`{}` when unset).
    field_name: Schema field key to ground.
    matched_row: Column header to cell value mapping.
    target_text: Field quote text, or `""` when unset.
    field_value: Extracted record value for `field_name`, if any.

  Returns:
    Resolved column-to-A1 mapping, or `{}` if no non-blank column matches.
  """
  non_blank_coords = {
      col: coord
      for col, coord in all_coords.items()
      if _normalize_cell_scalar(matched_row.get(col))
  }
  sanitise = lambda s: str(s).strip()

  if req_coords:
    is_row_wide = len(req_coords) >= len(all_coords) > 1
    if not is_row_wide:
      for col, coord in req_coords.items():
        if col not in non_blank_coords:
          return {}
        elif sanitise(coord) != sanitise(non_blank_coords[col]):
          return {}
      return {col: non_blank_coords[col] for col in req_coords}
    elif field_name in req_coords and field_name in non_blank_coords:
      return {field_name: non_blank_coords[field_name]}

  if field_name in non_blank_coords:
    return {field_name: non_blank_coords[field_name]}
  norm_field = _normalize_column_key(field_name)
  for column, coordinate in non_blank_coords.items():
    if _normalize_column_key(column) == norm_field:
      return {column: coordinate}

  if matched_row:
    candidates: list[str] = []
    if norm_value := _normalize_cell_scalar(field_value):
      candidates.append(norm_value)
    if target_text:
      is_composite = text_provenance.is_composite_quote(target_text)
      cell_quote = (
          text_provenance.split_composite_quote(target_text)[-1]
          if is_composite
          else target_text
      )
      norm_quote = _normalize_cell_scalar(cell_quote)
      if (
          norm_quote
          and (not is_composite or "=" not in norm_quote)
          and norm_quote not in candidates
      ):
        candidates.append(norm_quote)
    scored_columns = [
        (
            _cell_value_match_score(matched_row.get(col), candidates),
            column_header_similarity(field_name, col),
            col,
        )
        for col in all_coords
    ]
    if value_matches := [item for item in scored_columns if item[0] > 0]:
      _, _, best_col = max(value_matches, key=lambda item: (item[0], item[1]))
      return {best_col: all_coords[best_col]}
    if allele_coords := _match_composite_allele_coords(
        all_coords, matched_row, candidates
    ):
      return allele_coords

  best_col = max(
      non_blank_coords,
      key=lambda col: column_header_similarity(field_name, col),
      default=None,
  )
  if (
      best_col is not None
      and column_header_similarity(field_name, best_col)
      >= _MIN_HEADER_SIMILARITY_FOR_FALLBACK
  ):
    return {best_col: non_blank_coords[best_col]}
  return dict(non_blank_coords) if len(all_coords) <= 1 else {}


def tabular_cell_target_text(
    matched_row: Mapping[str, Any],
    cell_coords: Mapping[str, str],
) -> str:
  """Returns `" | "`-joined cell text truncated to `_MAX_TARGET_TEXT_CHARS`.

  Args:
    matched_row: Column header to cell value mapping.
    cell_coords: Selected columns (`{}` formats non-private `"col=val"` pairs;
      all-blank selections return `""`).
  """
  if cell_coords:
    cell_values = [
        str(matched_row[col]).strip()
        for col in cell_coords
        if col in matched_row and str(matched_row[col]).strip()
    ]
    return " | ".join(cell_values)[:_MAX_TARGET_TEXT_CHARS]
  return " | ".join(
      f"{col}={val}"
      for col, val in matched_row.items()
      if not col.startswith("_") and str(val).strip()
  )[:_MAX_TARGET_TEXT_CHARS]


def synthesize_tabular_fields(
    record: Mapping[str, Any],
    matched_row: Mapping[str, Any],
    all_coords: Mapping[str, str],
    *,
    file_path: pathlib.Path,
    sheet_name: str,
    row_index: int,
    record_id: str,
    paper_id: provenance_utils.PaperId | provenance_utils.MISSING,
) -> dict[str, provenance_utils.Provenance]:
  """Synthesizes a field `Provenance` per cell of a matched spreadsheet row.

  Only fields that actually resolve to one or more columns in `matched_row`
  (`narrowed_coords` is non-empty) are included. Fields whose values come from
  outside the table (for example, a dataset-wide `GenomeBuild: "hg19"` from the
  paper's Methods section when the curation agent omitted a dedicated
  `provenance.fields.GenomeBuild`) are omitted rather than given a
  fabricated `target_text` against the spreadsheet row, so downstream viewers do
  not mark ungrounded table cells as clickable.

  Args:
    record: The curated record dictionary.
    matched_row: The matched row dictionary from `file_parsers`.
    all_coords: Mapping of column header to Excel cell coordinate (e.g. `"A2"`).
    file_path: Resolved path to the spreadsheet file.
    sheet_name: Matched worksheet or filename.
    row_index: Matched 1-based spreadsheet row index.
    record_id: Parent record provenance ID; field IDs are `<record_id>-<name>`.
    paper_id: Paper IDs shared by the parent record.

  Returns:
    Mapping of grounded field names to self-contained `Provenance` models.
  """
  provenance_by_field: dict[str, provenance_utils.Provenance] = {}
  for field_name, field_value in record.items():
    if (
        field_name in provenance_utils.NON_DATA_RECORD_KEYS
        or provenance_utils.is_blank_value(field_value)
        or isinstance(field_value, (dict, list))
    ):
      continue
    narrowed_coords = narrow_cell_coords(
        all_coords,
        {},
        field_name,
        matched_row=matched_row,
        field_value=field_value,
    )
    if not narrowed_coords:
      continue
    provenance_by_field[field_name] = provenance_utils.Provenance(
        id=f"{record_id}-{field_name}",
        paper_id=paper_id,
        file_path=file_path,
        source=provenance_utils.TableSource(
            sheet_name=sheet_name,
            row_index=row_index,
            cell_coordinates=narrowed_coords,
            target_text=tabular_cell_target_text(matched_row, narrowed_coords),
        ),
    )
  return provenance_by_field


def _canonical_numeric_str(text: str) -> str | None:
  """Formats finite numeric text to `.6g`, or returns `None` otherwise."""
  try:
    val = float(text)
  except ValueError:
    return None
  return f"{val:.6g}" if math.isfinite(val) else None


def _normalize_row_text(row: Mapping[str, Any]) -> str:
  """Concatenates and normalizes all non-private cell values in `row`."""
  cells = [
      str(v) for k, v in row.items() if not k.startswith("_") and v is not None
  ]
  return text_provenance.normalize_ws(" ".join(cells))


def _canonical_row_numbers(row: Mapping[str, Any]) -> set[str]:
  """Returns the `.6g` forms of finite numeric cell values in `row`."""
  numbers: set[str] = set()
  for key, val in row.items():
    if key.startswith("_"):
      continue
    num = _canonical_numeric_str(_normalize_cell_scalar(val))
    if num is not None:
      numbers.add(num)
  return numbers


def _row_matches_target_text(
    row: Mapping[str, Any],
    norm_target: str,
    norm_segments: Sequence[str],
    long_tokens: Sequence[str],
) -> bool:
  """Returns whether `row` matches a normalized `target_text` quote."""
  row_concat = _normalize_row_text(row)
  if norm_target in row_concat or any(tok in row_concat for tok in long_tokens):
    return True
  row_kv = text_provenance.normalize_ws(tabular_cell_target_text(row, {}))
  if norm_target in row_kv:
    return True
  row_numbers = _canonical_row_numbers(row)
  if _canonical_numeric_str(norm_target) in row_numbers:
    return True
  return bool(norm_segments) and all(
      seg in row_concat
      or seg in row_kv
      or _canonical_numeric_str(seg) in row_numbers
      for seg in norm_segments
  )


def _extract_verbatim_candidates(
    record_provenance: provenance_utils.ProvenanceInput,
) -> set[str]:
  """Returns the normalized record-level and per-field quotes of a record."""
  quotes = (
      record_provenance.target_text,
      *(field.target_text for field in record_provenance.fields.values()),
  )
  normalized_quotes = {
      text_provenance.normalize_ws(quote)
      for quote in quotes
      if quote is not provenance_utils.MISSING
  }
  return {
      quote
      for quote in normalized_quotes
      if len(quote) >= _MIN_CANDIDATE_VALUE_LEN
  }


def match_tabular_row(
    sheets: Sequence[file_parsers.TabularSheet],
    record: Mapping[str, Any],
    *,
    file_name: str,
    req_sheet: str,
    req_row: int,
    target_text: str,
    record_provenance: provenance_utils.ProvenanceInput,
) -> tuple[str, Mapping[str, Any]]:
  """Finds the matching `(sheet_name, row)` in `sheets`.

  Args:
    sheets: Parsed worksheet objects to search.
    record: Curated record mapping whose field values act as fallback
      candidates.
    file_name: Basename of the spreadsheet file, used in error messages.
    req_sheet: Requested sheet name filter, or `""` to search all sheets.
    req_row: Requested 1-based row index, or `0` to search all rows.
    target_text: Verbatim quote to match against row text, or `""` if none.
    record_provenance: The record's parsed `provenance`, whose record-level and
      per-field quotes act as fallback candidates.

  Returns:
    A `(sheet_name, row)` tuple for the first matching row.

  Raises:
    provenance_utils.ProvenanceVerificationError: If no row matches.
  """
  candidate_vals = _extract_verbatim_candidates(record_provenance)
  for k, v in record.items():
    if (
        k in provenance_utils.NON_DATA_RECORD_KEYS
        or not provenance_utils.is_populated_data_value(v)
    ):
      continue
    candidate_val = text_provenance.normalize_ws(str(v))
    if len(candidate_val) < _MIN_CANDIDATE_VALUE_LEN:
      continue
    candidate_vals.add(candidate_val)

  candidate_sheets = (
      [s for s in sheets if s.sheet_name == req_sheet] if req_sheet else sheets
  )
  norm_target = text_provenance.normalize_ws(target_text)
  if text_provenance.is_composite_quote(target_text):
    norm_segments = [
        text_provenance.normalize_ws(seg)
        for seg in text_provenance.split_composite_quote(target_text)
    ]
  else:
    norm_segments = []
  long_tokens = [
      tok
      for tok in text_provenance.tokenize_alnum(target_text)
      if len(tok) >= _MIN_ROW_QUOTE_TOKEN_LEN
  ]

  for sheet in candidate_sheets:
    if req_row:
      for row in sheet.rows:
        if row.get("_row_index") == req_row:
          if not norm_target or _row_matches_target_text(
              row, norm_target, norm_segments, long_tokens
          ):
            return sheet.sheet_name, row
      continue
    if norm_target:
      for row in sheet.rows:
        if _row_matches_target_text(
            row, norm_target, norm_segments, long_tokens
        ):
          return sheet.sheet_name, row
    elif candidate_vals:
      for row in sheet.rows:
        row_concat = _normalize_row_text(row)
        row_cells = {
            _normalize_cell_scalar(v)
            for k, v in row.items()
            if not k.startswith("_")
        }
        if any(
            cv in row_cells
            or (len(cv) >= _MIN_ROW_QUOTE_TOKEN_LEN and cv in row_concat)
            for cv in candidate_vals
        ):
          return sheet.sheet_name, row
  raise provenance_utils.ProvenanceVerificationError(
      f"Row/quote not found in tabular supplement {file_name}"
      f" (sheet={req_sheet!r}, row={req_row!r}, target_text={target_text!r})."
  )


def _match_claim_row(
    claim: provenance_utils.TableClaim,
    record: Mapping[str, Any],
    *,
    record_provenance: provenance_utils.ProvenanceInput,
) -> tuple[str, Mapping[str, Any]]:
  """Returns the matched `(sheet_name, row)` for `claim`, or raises."""
  sheets = read_tabular(claim.file_path)
  if not sheets:
    raise provenance_utils.ProvenanceVerificationError(
        f"Could not parse tabular supplement: {claim.file_path}"
    )
  return match_tabular_row(
      sheets,
      record,
      file_name=claim.file_path.name,
      req_sheet=claim.table_locator.sheet_name,
      req_row=claim.table_locator.row_index,
      target_text=claim.target_text,
      record_provenance=record_provenance,
  )


def verify_tabular_row(
    claim: provenance_utils.TableClaim,
    record: Mapping[str, Any],
    *,
    record_provenance: provenance_utils.ProvenanceInput,
) -> provenance_utils.Provenance | provenance_utils.RecordProvenance:
  """Verifies a row-level spreadsheet claim and synthesizes cell fields.

  Args:
    claim: Row-level spreadsheet claim to match.
    record: Curated record whose field values back row matching and per-cell
      field synthesis.
    record_provenance: Parsed record-level `provenance` whose quotes act as
      fallback row-matching candidates.

  Returns:
    A `RecordProvenance` pairing the verified row header with synthesized
    per-field `Provenance` models, or the row `Provenance` alone when no record
    field resolves to a column in the matched row.

  Raises:
    provenance_utils.ProvenanceVerificationError: If the spreadsheet cannot be
      parsed or no row matches `claim`.
  """
  matched_sheet, matched_row = _match_claim_row(
      claim, record, record_provenance=record_provenance
  )
  all_coordinates = dict(matched_row.get("_cell_coords") or {})
  target_text = claim.target_text or tabular_cell_target_text(matched_row, {})
  row_index = matched_row["_row_index"]
  verified = provenance_utils.Provenance(
      id=claim.id,
      paper_id=claim.paper_id,
      file_path=claim.file_path,
      source=provenance_utils.TableSource(
          sheet_name=matched_sheet,
          row_index=row_index,
          cell_coordinates=all_coordinates,
          target_text=target_text,
      ),
      normalized=claim.normalized,
      row_anchor=claim.row_anchor,
  )
  provenance_by_field = synthesize_tabular_fields(
      record,
      matched_row,
      all_coordinates,
      file_path=claim.file_path,
      sheet_name=matched_sheet,
      row_index=row_index,
      record_id=claim.id,
      paper_id=claim.paper_id,
  )
  if not provenance_by_field:
    return verified
  return provenance_utils.RecordProvenance(
      header=verified, fields=provenance_by_field
  )


def verify_tabular_field(
    claim: provenance_utils.TableClaim,
    record: Mapping[str, Any],
    *,
    record_provenance: provenance_utils.ProvenanceInput,
    field_name: str,
) -> provenance_utils.Provenance:
  """Verifies a field-level spreadsheet claim and narrows its cell coordinates.

  Args:
    claim: Field-level spreadsheet claim to match.
    record: Parent curated record whose field values back row and cell matching.
    record_provenance: Parsed record-level `provenance` whose quotes act as
      fallback row-matching candidates.
    field_name: Name of the curated record field being verified.

  Returns:
    The verified field `Provenance` with narrowed `cell_coordinates` and
    resolved `target_text`.

  Raises:
    provenance_utils.BlankCellError: If `claim` matches a row without resolving
      to a non-empty `target_text`.
    provenance_utils.ProvenanceVerificationError: If the spreadsheet cannot be
      parsed, no row matches `claim`, or explicit non-row-wide
      `cell_coordinates` fail to match a non-empty cell.
  """
  matched_sheet, matched_row = _match_claim_row(
      claim, record, record_provenance=record_provenance
  )
  all_coordinates = dict(matched_row.get("_cell_coords") or {})
  requested_coordinates = claim.table_locator.cell_coordinates
  cell_coordinates = narrow_cell_coords(
      all_coordinates,
      requested_coordinates,
      field_name,
      matched_row=matched_row,
      target_text=claim.target_text,
      field_value=record.get(field_name),
  )
  if (
      not cell_coordinates
      and requested_coordinates
      and not (len(requested_coordinates) >= len(all_coordinates) > 1)
  ):
    raise provenance_utils.ProvenanceVerificationError(
        f"Cell coordinates {requested_coordinates!r} did not match a non-empty"
        f" cell in {claim.file_path.name} (sheet={matched_sheet!r},"
        f" row={matched_row.get('_row_index')!r})."
    )
  if claim.target_text:
    target_text = claim.target_text
  elif cell_coordinates:
    target_text = tabular_cell_target_text(matched_row, cell_coordinates)
  else:
    target_text = ""
  if not target_text:
    raise provenance_utils.BlankCellError(
        f"Field {field_name!r}: could not ground empty cell in tabular row."
    )
  return provenance_utils.Provenance(
      id=claim.id,
      paper_id=claim.paper_id,
      file_path=claim.file_path,
      source=provenance_utils.TableSource(
          sheet_name=matched_sheet,
          row_index=matched_row["_row_index"],
          cell_coordinates=cell_coordinates,
          target_text=target_text,
      ),
      normalized=claim.normalized,
      row_anchor=claim.row_anchor,
  )


def clear_caches() -> None:
  """Clears all LRU caches in `tabular_provenance`."""
  _read_tabular_cached.cache_clear()
