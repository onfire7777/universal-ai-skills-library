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

"""Deterministic provenance verifier and Antigravity sidecar highlight enricher.

Verifies that every extracted record in a Curator output JSON is grounded in a
real local file segment (PDF text, PDF table, PDF figure, or supplement
table/text), automatically computes normalized [0, 1] bounding boxes (`box` and
`rects`) for the Antigravity PDF viewer sidecar (`PdfPendingAnnotation`), and
filters out any ungrounded or hallucinated records.
"""

# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "office-oxide",
#   "pandas",
#   "pdfplumber>=0.11",
#   "pydantic>=2.12",
#   "pypdfium2>=5.0",
#   "striprtf",
#   "xlrd>=2.0.2",
# ]
# ///

import argparse
import collections
from collections.abc import Mapping, Sequence
import functools
import json
import pathlib
import sys
from typing import Any, Final

import pydantic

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
import pdf_provenance
import provenance_utils
import tabular_provenance
import text_provenance

_TEXT_EXTENSIONS: Final[tuple[str, ...]] = (
    ".txt",
    ".xml",
    ".html",
    ".htm",
    ".tex",
    ".md",
)
_RECORD_LIST_KEYS: Final[tuple[str, ...]] = (
    "answer",
    "records",
    "curated_records",
    "results",
    "items",
    "data",
)


@functools.lru_cache(maxsize=512)
def _resolve_path(
    raw_path: pathlib.Path, paper_directory: pathlib.Path
) -> pathlib.Path:
  """Resolves `raw_path` against `paper_directory`, then the current directory.

  An absolute `raw_path` is returned as is if it exists. A relative `raw_path`
  is searched for in the following order, exact paths before basename matches:
  1. `<paper_directory>/<raw_path>`.
  2. `<current working directory>/<raw_path>`.
  3. `<paper_directory>/processed/<raw_path.name>`.
  4. Any subdirectory of `<paper_directory>` containing `<raw_path.name>`.
  5. If `<raw_path>` ends with `.pdf`, recursively tries `.xml`,
     `.xml.parsed.txt`, and `.txt` with the same stem.

  Args:
    raw_path: Raw file path from a record or field provenance.
    paper_directory: Directory containing the paper's downloaded and processed
      files.

  Returns:
    The resolved absolute path on disk.

  Raises:
    FileNotFoundError: If `raw_path` is empty or no matching file exists.
  """
  if raw_path == pathlib.Path():
    raise FileNotFoundError("File path is empty.")

  if raw_path.is_absolute():
    if raw_path.is_file():
      return raw_path
    raise FileNotFoundError(
        f"Absolute file path does not exist on disk: {raw_path}"
    )

  for candidate in (
      paper_directory / raw_path,
      raw_path,
      paper_directory / "processed" / raw_path.name,
  ):
    if candidate.is_file():
      return candidate.absolute()
  for match in sorted(paper_directory.rglob("*")):
    if match.name == raw_path.name and match.is_file():
      return match.absolute()
  if raw_path.suffix.lower() == ".pdf":
    for ext in (".xml", ".xml.parsed.txt", ".txt"):
      try:
        return _resolve_path(raw_path.with_suffix(ext), paper_directory)
      except FileNotFoundError:
        continue

  raise FileNotFoundError(f"File path does not exist on disk: {raw_path}")


def _resolve_figure_claim(
    field_input: provenance_utils.FieldInput,
    *,
    default_id: str,
    paper_ids: provenance_utils.PaperId | provenance_utils.MISSING,
    resolved_path: pathlib.Path,
    manifest: provenance_utils.PaperManifest,
) -> provenance_utils.FigureClaim:
  """Returns the figure claim of `field_input`, located by `manifest` if listed.

  Looks up `field_input` in `manifest` by:
  - `field_input.image_file.name` if set, else `resolved_path.name`; or
  - `field_input.image_id` within the PDF named `resolved_path.name`, when
    `field_input.image_file` is unset.

  On a match, `file_path` becomes the figure's `source_pdf` and `image_file`,
  `page_number`, and `box` come from `manifest`. Otherwise they stay
  `resolved_path` and `field_input`'s own hints.

  Args:
    field_input: Figure provenance input with the record's defaults inherited.
    default_id: Claim ID used when `field_input` has no `id`.
    paper_ids: IDs of the paper holding the figure.
    resolved_path: Resolved path of the input's image or PDF file.
    manifest: Parsed `paper_manifest.json` figure index.

  Returns:
    The located figure claim.

  Raises:
    ProvenanceVerificationError: If `field_input` has neither `target_text` nor
      `figure_label`.
  """
  if (
      field_input.target_text is provenance_utils.MISSING
      and field_input.figure_label is provenance_utils.MISSING
  ):
    raise provenance_utils.ProvenanceVerificationError(
        "Figure provenance must specify `target_text` or `figure_label`"
        " describing the figure evidence."
    )
  claim_base = functools.partial(
      provenance_utils.FigureClaim,
      id=(
          default_id
          if field_input.id is provenance_utils.MISSING
          else field_input.id
      ),
      paper_id=paper_ids,
      row_anchor=(
          ""
          if field_input.row_anchor is provenance_utils.MISSING
          else field_input.row_anchor
      ),
      normalized=field_input.normalized,
  )
  source_base = functools.partial(
      provenance_utils.FigureSource,
      figure_label=(
          ""
          if field_input.figure_label is provenance_utils.MISSING
          else field_input.figure_label
      ),
      target_text=(
          ""
          if field_input.target_text is provenance_utils.MISSING
          else field_input.target_text
      ),
      image_id=(
          ""
          if field_input.image_id is provenance_utils.MISSING
          else field_input.image_id
      ),
  )
  image_name = (
      resolved_path.name
      if field_input.image_file is provenance_utils.MISSING
      else field_input.image_file.name
  )
  for pdf in manifest.pdfs:
    for figure in pdf.figures:
      if figure.image_file.name == image_name or (
          field_input.image_file is provenance_utils.MISSING
          and pdf.source_pdf.name == resolved_path.name
          and figure.image_id is not provenance_utils.MISSING
          and figure.image_id == field_input.image_id
      ):
        return claim_base(
            file_path=pdf.source_pdf,
            source=source_base(
                image_file=figure.image_file,
                page_number=figure.page_number,
                box=figure.box,
            ),
        )
  return claim_base(
      file_path=resolved_path,
      source=source_base(
          image_file=field_input.image_file,
          page_number=field_input.page_number,
          box=field_input.box,
      ),
  )


def _figure_provenance(
    claim: provenance_utils.FigureClaim,
) -> provenance_utils.Provenance:
  """Converts a located `FigureClaim` into output `Provenance`."""
  return provenance_utils.Provenance(
      id=claim.id,
      paper_id=claim.paper_id,
      file_path=claim.file_path,
      source=claim.source,
      normalized=claim.normalized,
      row_anchor=claim.row_anchor,
  )


def _get_pdf_path(
    resolved_path: pathlib.Path, paper_directory: pathlib.Path
) -> pathlib.Path:
  """Returns the PDF path for `resolved_path` or its companion `.txt`.

  Args:
    resolved_path: Resolved path to a source file.
    paper_directory: Directory containing the paper's downloaded and processed
      files.

  Returns:
    The path to the PDF file.

  Raises:
    FileNotFoundError: If `resolved_path` is not a PDF and has no companion
      `<stem>.pdf` in `paper_directory`.
  """
  suffix = resolved_path.suffix.lower()
  if suffix == ".pdf":
    return resolved_path
  if suffix == ".txt":
    pdf_filename = resolved_path.with_suffix(".pdf").name
    candidate_pdf = _resolve_path(pathlib.Path(pdf_filename), paper_directory)
    if candidate_pdf.suffix.lower() == ".pdf":
      return candidate_pdf
  raise FileNotFoundError(
      f"No PDF path exists for {resolved_path} in {paper_directory=}."
  )


def _get_text_path(
    resolved_path: pathlib.Path, paper_directory: pathlib.Path
) -> pathlib.Path:
  """Returns the extracted text path for `resolved_path`.

  Args:
    resolved_path: Resolved path to a source file.
    paper_directory: Directory containing the paper's downloaded and processed
      files.

  Returns:
    The path to the extracted text file (or `resolved_path` itself if it
    already has a text extension).

  Raises:
    FileNotFoundError: If no extracted or companion text file exists.
  """
  suffix = resolved_path.suffix.lower()
  if suffix in _TEXT_EXTENSIONS:
    return resolved_path
  if suffix in text_provenance.DOC_EXTENSIONS:
    target_name = f"{resolved_path.name}.parsed.txt"
  elif suffix == ".pdf":
    target_name = f"{resolved_path.stem}.txt"
  else:
    raise FileNotFoundError(
        f"No text path exists for {resolved_path} in {paper_directory=}."
    )
  candidate = resolved_path.parent / "processed" / target_name
  if candidate.is_file():
    return candidate
  return _resolve_path(pathlib.Path(target_name), paper_directory)


def _get_text_paths(
    resolved_path: pathlib.Path, paper_directory: pathlib.Path
) -> tuple[pathlib.Path, ...]:
  """Returns the candidate text files for `resolved_path`, in search order."""
  try:
    text_path = _get_text_path(resolved_path, paper_directory)
  except FileNotFoundError:
    return ()
  try:
    parsed_text_path = _resolve_path(
        pathlib.Path(f"{text_path.name}.parsed.txt"), paper_directory
    )
  except FileNotFoundError:
    return (text_path,)
  return (text_path, parsed_text_path)


def _resolve_claim(
    field_input: provenance_utils.FieldInput,
    *,
    default_id: str,
    paper_ids: provenance_utils.PaperId | provenance_utils.MISSING,
    allow_unanchored_fallback: bool,
    paper_directory: pathlib.Path,
    manifest: provenance_utils.PaperManifest,
) -> provenance_utils.Claim:
  """Returns the claim that `field_input` makes about its resolved source file.

  An input is a figure if its `source_type` is `pdf_figure`, its `type` is
  `image`, or its file is an image; a table if its file is a spreadsheet; else a
  quote in the source PDF (or a `.txt` file's companion `<stem>.pdf`) if
  present, or in the text or document file otherwise.

  Args:
    field_input: Provenance input with any record defaults inherited.
    default_id: Claim ID used when `field_input` has no `id`.
    paper_ids: IDs of the paper holding the evidence.
    allow_unanchored_fallback: Whether an inherited `row_anchor` may fall back
      to unanchored quote matching.
    paper_directory: Directory containing the paper's files.
    manifest: Parsed `paper_manifest.json` figure index.

  Returns:
    The claim for the verifier of `field_input`'s kind.

  Raises:
    provenance_utils.ProvenanceVerificationError: If `field_input` has no
      `file_path`, is a figure with neither `target_text` nor `figure_label`,
      or is a PDF or text quote with no `target_text`.
    FileNotFoundError: If `file_path` matches no file on disk.
  """
  if field_input.file_path is provenance_utils.MISSING:
    raise provenance_utils.ProvenanceVerificationError(
        "Missing `file_path` in provenance."
    )
  resolved_path = _resolve_path(field_input.file_path, paper_directory)
  if (
      field_input.source_type == "pdf_figure"
      or field_input.type == "image"
      or resolved_path.suffix.lower() in provenance_utils.IMAGE_EXTENSIONS
  ):
    return _resolve_figure_claim(
        field_input,
        default_id=default_id,
        paper_ids=paper_ids,
        resolved_path=resolved_path,
        manifest=manifest,
    )
  claim_id = (
      default_id
      if field_input.id is provenance_utils.MISSING
      else field_input.id
  )
  row_anchor = (
      ""
      if field_input.row_anchor is provenance_utils.MISSING
      else field_input.row_anchor
  )
  if file_parsers.is_tabular_file(resolved_path.name):
    return provenance_utils.TableClaim(
        id=claim_id,
        paper_id=paper_ids,
        row_anchor=row_anchor,
        normalized=field_input.normalized,
        file_path=resolved_path,
        table_locator=(
            provenance_utils.TableLocator()
            if field_input.table_locator is provenance_utils.MISSING
            else field_input.table_locator.to_table_locator()
        ),
        target_text=(
            ""
            if field_input.target_text is provenance_utils.MISSING
            else field_input.target_text
        ),
    )
  if field_input.target_text is provenance_utils.MISSING:
    raise provenance_utils.ProvenanceVerificationError(
        "Missing `target_text` quote for text/PDF provenance."
    )
  try:
    pdf_path = _get_pdf_path(resolved_path, paper_directory)
  except FileNotFoundError:
    pass  # No PDF to highlight; verify against the extracted text below.
  else:
    return provenance_utils.PdfQuoteClaim(
        id=claim_id,
        paper_id=paper_ids,
        row_anchor=row_anchor,
        normalized=field_input.normalized,
        pdf_path=pdf_path,
        target_text=field_input.target_text,
        page_number=field_input.page_number,
        is_table=(field_input.source_type == "pdf_table"),
        allow_unanchored_fallback=allow_unanchored_fallback,
    )

  return provenance_utils.TextQuoteClaim(
      id=claim_id,
      paper_id=paper_ids,
      row_anchor=row_anchor,
      normalized=field_input.normalized,
      file_path=resolved_path,
      text_paths=_get_text_paths(resolved_path, paper_directory),
      target_text=field_input.target_text,
      page_number=field_input.page_number,
      source_type=field_input.source_type,
      allow_unanchored_fallback=allow_unanchored_fallback,
  )


def _verify_record_provenance(
    record_provenance: provenance_utils.ProvenanceInput,
    record: Mapping[str, Any],
    *,
    default_id: str,
    paper_ids: provenance_utils.PaperId | provenance_utils.MISSING,
    paper_directory: pathlib.Path,
    manifest: provenance_utils.PaperManifest,
) -> provenance_utils.Provenance | provenance_utils.RecordProvenance:
  """Verifies a row-level provenance input against its source file."""
  claim = _resolve_claim(
      record_provenance,
      default_id=default_id,
      paper_ids=paper_ids,
      allow_unanchored_fallback=False,
      paper_directory=paper_directory,
      manifest=manifest,
  )
  match claim:
    case provenance_utils.FigureClaim():
      return _figure_provenance(claim)
    case provenance_utils.TableClaim():
      return tabular_provenance.verify_tabular_row(
          claim,
          record,
          record_provenance=record_provenance,
      )
    case provenance_utils.PdfQuoteClaim():
      return pdf_provenance.verify_pdf_quote(claim)
    case provenance_utils.TextQuoteClaim():
      return text_provenance.verify_text_quote(claim)


def _verify_field_provenance(
    field_input: provenance_utils.FieldInput,
    record: Mapping[str, Any],
    *,
    default_id: str,
    paper_directory: pathlib.Path,
    manifest: provenance_utils.PaperManifest,
    record_provenance: provenance_utils.ProvenanceInput,
    field_name: str,
    sibling_quotes: Sequence[str],
    allow_unanchored_fallback: bool,
) -> provenance_utils.Provenance:
  """Verifies one field provenance input against its source file."""
  claim = _resolve_claim(
      field_input,
      default_id=default_id,
      paper_ids=field_input.paper_ids,
      allow_unanchored_fallback=allow_unanchored_fallback,
      paper_directory=paper_directory,
      manifest=manifest,
  )
  match claim:
    case provenance_utils.FigureClaim():
      return _figure_provenance(claim)
    case provenance_utils.TableClaim():
      return tabular_provenance.verify_tabular_field(
          claim,
          record,
          record_provenance=record_provenance,
          field_name=field_name,
      )
    case provenance_utils.PdfQuoteClaim():
      return pdf_provenance.verify_pdf_quote(
          claim,
          is_field_provenance=True,
          sibling_quotes=sibling_quotes,
      )
    case provenance_utils.TextQuoteClaim():
      return text_provenance.verify_text_quote(claim)


_PROSE_SOURCE_TYPES: Final[frozenset[str]] = frozenset({
    "pdf_text",
    "xml_text",
    "supplement_text",
})


def _canonical_source_path(
    raw_path: pathlib.Path,
    paper_directory: pathlib.Path,
) -> pathlib.Path:
  """Returns the canonical backing file path for `raw_path`.

  Resolves `raw_path` under `paper_directory`, maps a PDF's extracted companion
  `.txt` file to its PDF, and normalizes `..` segments and symlinks via
  `Path.resolve()` (since `_resolve_path` only calls `Path.absolute()`) so
  alternate spellings of the same file compare equal.

  Args:
    raw_path: Raw file path from a provenance entry.
    paper_directory: Directory containing the paper's files.

  Raises:
    OSError: If `raw_path` cannot be resolved on disk (including
      `FileNotFoundError`).
  """
  resolved_path = _resolve_path(raw_path, paper_directory)
  try:
    pdf_path = _get_pdf_path(resolved_path, paper_directory)
  except OSError:
    return resolved_path.resolve()
  return pdf_path.resolve()


def _cites_other_file(
    field_input: provenance_utils.FieldInput,
    record_provenance: provenance_utils.ProvenanceInput,
    *,
    paper_directory: pathlib.Path,
) -> bool:
  """Returns whether `field_input` resolves to a different file than the record.

  Returns `False` when either side omits `file_path`. Both paths are resolved on
  disk (mapping a PDF's extracted companion `.txt` file to its PDF), so
  different spellings of the same file compare equal. Returns `True` if either
  path does not exist on disk.

  Args:
    field_input: One parsed field provenance.
    record_provenance: The parsed record-level provenance.
    paper_directory: Directory containing the paper's files.
  """
  if (
      record_provenance.file_path is provenance_utils.MISSING
      or field_input.file_path is provenance_utils.MISSING
  ):
    return False
  try:
    field_path = _canonical_source_path(field_input.file_path, paper_directory)
    record_path = _canonical_source_path(
        record_provenance.file_path, paper_directory
    )
  except OSError:
    return True
  return field_path != record_path


def _allows_unanchored_fallback(
    field_input: provenance_utils.FieldInput,
    record_provenance: provenance_utils.ProvenanceInput,
) -> bool:
  """Returns whether `field_input` may fall back to unanchored quote matching.

  When a field provenance specifies its own `row_anchor` or embeds `"anchor |
  value"` segments in its quote, the field's explicit anchor must match on the
  page. When a non-prose field provenance has no explicit anchor of its own and
  only inherits `record_provenance.row_anchor`, the verifier tries the inherited
  anchor first for table-row disambiguation, and falls back to unanchored
  matching when the field overrides `page_number` to a page where the record's
  `row_anchor` does not appear.

  Args:
    field_input: One parsed field provenance, before inheritance.
    record_provenance: The parsed record-level provenance.
  """
  has_embedded_anchor = (
      field_input.target_text is not provenance_utils.MISSING
      and text_provenance.is_composite_quote(field_input.target_text)
  )
  return (
      record_provenance.row_anchor is not provenance_utils.MISSING
      and field_input.row_anchor is provenance_utils.MISSING
      and not has_embedded_anchor
      and field_input.source_type not in _PROSE_SOURCE_TYPES
  )


def _inherit_field_defaults(
    field_input: provenance_utils.FieldInput,
    record_provenance: provenance_utils.ProvenanceInput,
    *,
    paper_directory: pathlib.Path,
) -> provenance_utils.FieldInput:
  """Returns `field_input` with unset record-level defaults filled in.

  When `field_input`'s `file_path` resolves to a different file than
  `record_provenance`'s (or either path does not exist on disk), `field_input`
  is returned unchanged so file-scoped metadata (`source_type`, `type`,
  `page_number`, `table_locator`, `row_anchor`) never leaks across files.

  Otherwise `field_input` inherits each of `record_provenance`'s `file_path`,
  `source_type`, `type`, and `page_number` that it leaves unset. Its
  `table_locator` inherits unset `sheet_name` from `record_provenance` and
  inherits unset `row_index` when the field's `sheet_name` is unset or equals
  the record's; `cell_coordinates` is never inherited.

  `row_anchor` is merged with the record's rather than replaced by it:
  - A prose field (one whose own `source_type` is `pdf_text`, `xml_text`, or
    `supplement_text`) keeps its anchor only if it differs from the record's
    (so an anchor that a previous enrichment pass copied from the record is
    dropped) and the prose quote is matched without a table-row locator.
  - Any other field without an anchor takes the record's.
  - Any other field with an anchor gets `"<record> | <field>"`, unless the
    record has no anchor or the field's anchor equals the record's or already
    starts with `"<record> | "`, in which case it is kept as is.

  Args:
    field_input: One parsed field provenance.
    record_provenance: The parsed record-level provenance.
    paper_directory: Directory containing the paper's files.
  """
  if _cites_other_file(
      field_input, record_provenance, paper_directory=paper_directory
  ):
    return field_input

  record_locator = record_provenance.table_locator
  field_locator = field_input.table_locator
  if record_locator is provenance_utils.MISSING:
    table_locator = field_locator
  elif field_locator is not provenance_utils.MISSING:
    inherit_row = field_locator.row_index is provenance_utils.MISSING and (
        field_locator.sheet_name is provenance_utils.MISSING
        or field_locator.sheet_name == record_locator.sheet_name
    )
    table_locator = field_locator.model_copy(
        update={
            "sheet_name": (
                record_locator.sheet_name
                if field_locator.sheet_name is provenance_utils.MISSING
                else field_locator.sheet_name
            ),
            "row_index": (
                record_locator.row_index
                if inherit_row
                else field_locator.row_index
            ),
        }
    )
  elif (
      record_locator.sheet_name is not provenance_utils.MISSING
      or record_locator.row_index is not provenance_utils.MISSING
  ):
    # The record's `cell_coordinates` list the cells of every field in the row,
    # so a field inherits only the sheet and row and is narrowed to its own
    # cell from there.
    table_locator = provenance_utils.TableLocatorInput(
        sheet_name=record_locator.sheet_name,
        row_index=record_locator.row_index,
    )
  else:
    table_locator = provenance_utils.MISSING

  if field_input.source_type in _PROSE_SOURCE_TYPES:
    row_anchor = (
        provenance_utils.MISSING
        if field_input.row_anchor == record_provenance.row_anchor
        else field_input.row_anchor
    )
  elif field_input.row_anchor is provenance_utils.MISSING:
    row_anchor = record_provenance.row_anchor
  elif (
      record_provenance.row_anchor is provenance_utils.MISSING
      or field_input.row_anchor == record_provenance.row_anchor
      or field_input.row_anchor.startswith(f"{record_provenance.row_anchor} | ")
  ):
    row_anchor = field_input.row_anchor
  else:
    row_anchor = f"{record_provenance.row_anchor} | {field_input.row_anchor}"

  return field_input.model_copy(
      update={
          "file_path": (
              record_provenance.file_path
              if field_input.file_path is provenance_utils.MISSING
              else field_input.file_path
          ),
          "source_type": (
              record_provenance.source_type
              if field_input.source_type is provenance_utils.MISSING
              else field_input.source_type
          ),
          "type": (
              record_provenance.type
              if field_input.type is provenance_utils.MISSING
              else field_input.type
          ),
          "page_number": (
              record_provenance.page_number
              if field_input.page_number is provenance_utils.MISSING
              else field_input.page_number
          ),
          "row_anchor": row_anchor,
          "table_locator": table_locator,
      }
  )


def _verify_field_provenances(
    record: Mapping[str, Any],
    record_provenance: provenance_utils.ProvenanceInput,
    *,
    record_index: int,
    paper_directory: pathlib.Path,
    manifest: provenance_utils.PaperManifest,
) -> dict[str, provenance_utils.Provenance]:
  """Verifies each field provenance in a record's `provenance.fields`."""
  inherited_field_by_name = {
      field_name: _inherit_field_defaults(
          field_input, record_provenance, paper_directory=paper_directory
      )
      for field_name, field_input in record_provenance.fields.items()
  }
  canonical_path_by_name: dict[str, pathlib.Path] = {}
  for field_name, field in inherited_field_by_name.items():
    if field.file_path is provenance_utils.MISSING:
      continue
    try:
      canonical_path_by_name[field_name] = _canonical_source_path(
          field.file_path, paper_directory
      )
    except OSError:
      continue
  enriched_fields: dict[str, provenance_utils.Provenance] = {}
  for field_name, field_input in record_provenance.fields.items():
    if (
        provenance_utils.is_blank_value(record.get(field_name))
        and not field_input.has_evidence
    ):
      continue
    inherited_field = inherited_field_by_name[field_name]
    field_canonical_path = canonical_path_by_name.get(field_name)
    if field_canonical_path is None:
      sibling_quotes = ()
    else:
      sibling_quotes = tuple(
          sibling.target_text
          for sibling_name, sibling in inherited_field_by_name.items()
          if sibling_name != field_name
          and sibling.target_text is not provenance_utils.MISSING
          and canonical_path_by_name.get(sibling_name) == field_canonical_path
          and sibling.page_number == inherited_field.page_number
      )
    try:
      verified_field = _verify_field_provenance(
          inherited_field,
          record,
          default_id=f"prov-{record_index}-{field_name}",
          paper_directory=paper_directory,
          manifest=manifest,
          record_provenance=record_provenance,
          field_name=field_name,
          sibling_quotes=sibling_quotes,
          allow_unanchored_fallback=_allows_unanchored_fallback(
              field_input, record_provenance
          ),
      )
    except provenance_utils.BlankCellError:
      # Empty `{}` placeholders in `provenance.fields` inherit parent defaults;
      # drop ungrounded tabular placeholders (e.g. paper-wide `GenomeBuild` from
      # Methods), while rejecting explicit field locators that hit blank cells.
      if field_input.has_evidence:
        raise
      continue
    except (
        provenance_utils.ProvenanceVerificationError,
        FileNotFoundError,
    ) as exc:
      raise provenance_utils.ProvenanceVerificationError(
          f"Field {field_name!r}: {exc}"
      ) from exc
    enriched_fields[field_name] = verified_field
  if not enriched_fields:
    raise provenance_utils.ProvenanceVerificationError(
        "No valid field provenances found in `provenance.fields`."
    )
  return enriched_fields


def _select_representative_field(
    enriched_fields: Mapping[str, provenance_utils.Provenance],
    *,
    page_number: int | provenance_utils.MISSING,
) -> provenance_utils.Provenance:
  """Returns the first field on `page_number`, or the first field.

  Args:
    enriched_fields: Non-empty mapping of verified field provenance.
    page_number: Record-level page number, or `MISSING` if unpaginated.

  Returns:
    The representative field provenance.
  """
  if page_number is not provenance_utils.MISSING:
    for field_provenance in enriched_fields.values():
      if field_provenance.page_number == page_number:
        return field_provenance
  return next(iter(enriched_fields.values()))


def _resolve_record_file_path(
    record_file_path: pathlib.Path,
    *,
    paper_directory: pathlib.Path,
) -> pathlib.Path:
  """Resolves `record_file_path` (preferring its companion PDF) if present."""
  try:
    resolved = _resolve_path(record_file_path, paper_directory)
  except FileNotFoundError:
    return record_file_path
  try:
    return _get_pdf_path(resolved, paper_directory)
  except FileNotFoundError:
    return resolved


def _finalize_record_fields_provenance(
    record_provenance: provenance_utils.ProvenanceInput,
    enriched_fields: Mapping[str, provenance_utils.Provenance],
    *,
    paper_ids: provenance_utils.PaperId | provenance_utils.MISSING,
    record_index: int,
    paper_directory: pathlib.Path,
) -> provenance_utils.RecordProvenance:
  """Builds a `RecordProvenance` using a representative field for defaults.

  Selects the first verified field matching `record_provenance.page_number` (or
  the first verified field). `record_provenance`'s own values always win over
  the representative's:
  - `id` defaults to `f"prov-{record_index}"`.
  - `file_path` resolves `record_provenance.file_path` (preferring its companion
    PDF when present, or leaving it unchanged if not on disk), falling back to
    the representative's `file_path` when unset.
  - `source_type`, `type`, and `page_number` fall back to the representative's
    when unset.
  - `table_locator` fills unset `sheet_name` and `row_index` from the
    representative when it is a `TableSource` (keeping `record_provenance`'s
    `cell_coordinates`), or keeps `record_provenance.table_locator` as is.
  - `image_file`, `image_id`, `figure_label`, `target_text`, and `row_anchor`
    are copied from `record_provenance`.

  Args:
    record_provenance: The parsed record-level provenance.
    enriched_fields: Non-empty mapping of verified field provenance.
    paper_ids: IDs of the paper holding the record, or `MISSING`.
    record_index: 1-based index of the record, for its default `id`.
    paper_directory: Directory containing the paper's files.

  Returns:
    A `RecordProvenance` whose serializer drops field keys repeating the header.
  """
  representative = _select_representative_field(
      enriched_fields, page_number=record_provenance.page_number
  )
  record_locator = (
      provenance_utils.TableLocator()
      if record_provenance.table_locator is provenance_utils.MISSING
      else record_provenance.table_locator.to_table_locator()
  )
  if isinstance(representative.source, provenance_utils.TableSource):
    table_locator = provenance_utils.TableLocator(
        sheet_name=(
            record_locator.sheet_name or representative.source.sheet_name
        ),
        row_index=record_locator.row_index or representative.source.row_index,
        cell_coordinates=record_locator.cell_coordinates,
    )
  else:
    table_locator = record_locator or provenance_utils.MISSING

  if record_provenance.file_path is provenance_utils.MISSING:
    file_path = representative.file_path
  else:
    file_path = _resolve_record_file_path(
        record_provenance.file_path,
        paper_directory=paper_directory,
    )
  return provenance_utils.RecordProvenance(
      header=provenance_utils.RecordDefaults(
          id=(
              f"prov-{record_index}"
              if record_provenance.id is provenance_utils.MISSING
              else record_provenance.id
          ),
          paper_id=paper_ids,
          file_path=file_path,
          source_type=(
              representative.source_type
              if record_provenance.source_type is provenance_utils.MISSING
              else record_provenance.source_type
          ),
          type=(
              representative.type
              if record_provenance.type is provenance_utils.MISSING
              else record_provenance.type
          ),
          image_file=record_provenance.image_file,
          image_id=record_provenance.image_id,
          figure_label=record_provenance.figure_label,
          page_number=(
              representative.page_number
              if record_provenance.page_number is provenance_utils.MISSING
              else record_provenance.page_number
          ),
          table_locator=table_locator,
          target_text=record_provenance.target_text,
          row_anchor=record_provenance.row_anchor,
      ),
      fields=dict(enriched_fields),
  )


def _synthesize_non_tabular_fields(
    provenance: provenance_utils.Provenance, record: Mapping[str, Any]
) -> provenance_utils.Provenance | provenance_utils.RecordProvenance:
  """Synthesizes per-field provenance for row-level PDF or text provenance.

  Only fields whose values are grounded in the verified source (on the verified
  PDF page with a resolved single-cell box, or within the verified text quote
  for non-PDF text files) get a provenance. Fields whose values do not appear
  in the row-level source (for example, a paper-wide metadata field from
  Methods when the curation agent omitted its own `provenance.fields` object)
  are omitted so Curator Viewer does not mark those cells as clickable against
  an unrelated page or quote.

  Args:
    provenance: Verified row-level PDF or text provenance.
    record: The parent curated record mapping.

  Returns:
    A `RecordProvenance` headed by `provenance` with the grounded fields, or
    `provenance` itself when no field is grounded.
  """
  data_items = [
      (key, value)
      for key, value in record.items()
      if key not in provenance_utils.NON_DATA_RECORD_KEYS
      and provenance_utils.is_populated_data_value(value)
  ]
  row_quote = provenance.source.target_text
  row_quote_tokens = frozenset(text_provenance.tokenize_alnum(row_quote))
  all_values = tuple(str(value).strip() for _, value in data_items)

  provenance_by_field: dict[str, provenance_utils.Provenance] = {}
  for field_name, field_value in data_items:
    value_str = str(field_value).strip()
    value_tokens = text_provenance.tokenize_alnum(value_str)
    if not value_tokens:
      continue
    match provenance.source:
      case provenance_utils.PdfSource(
          page_number=page_number, is_table=is_table
      ):
        try:
          cell_provenance = pdf_provenance.verify_pdf_quote(
              provenance_utils.PdfQuoteClaim(
                  id=f"{provenance.id}-{field_name}",
                  pdf_path=provenance.file_path,
                  target_text=value_str,
                  page_number=page_number,
                  row_anchor=provenance.row_anchor or row_quote,
                  is_table=is_table,
                  allow_unanchored_fallback=True,
              ),
              is_field_provenance=True,
              sibling_quotes=tuple(
                  value for value in all_values if value != value_str
              ),
          )
        except provenance_utils.ProvenanceVerificationError:
          # Ungrounded fields are omitted here and counted in the verification
          # report.
          continue
        if cell_provenance.page_number == page_number:
          provenance_by_field[field_name] = provenance_utils.Provenance(
              file_path=provenance.file_path, source=cell_provenance.source
          )
      case provenance_utils.TextSource():
        if text_provenance.quote_overlap(
            value_tokens, row_quote_tokens
        ) >= text_provenance.min_overlap_for_tokens(value_tokens):
          provenance_by_field[field_name] = provenance_utils.Provenance(
              file_path=provenance.file_path, source=provenance.source
          )
  if not provenance_by_field:
    return provenance
  return provenance_utils.RecordProvenance(
      header=provenance, fields=provenance_by_field
  )


def verify_and_enrich_record(
    record: Mapping[str, Any],
    *,
    record_index: int,
    paper_directory: pathlib.Path,
    manifest: provenance_utils.PaperManifest,
) -> dict[str, Any]:
  """Verifies a single record's provenance and enriches sidecar coordinates.

  Args:
    record: Curated record holding a `provenance` mapping; not modified.
    record_index: 1-based index of `record` in the input, for default `id`s.
    paper_directory: Directory containing the paper's files.
    manifest: Parsed `paper_manifest.json` figure index.

  Returns:
    A copy of `record` whose `provenance` is the verified, sidecar-enriched
    provenance.

  Raises:
    provenance_utils.ProvenanceVerificationError: If `record` has no
      `provenance` mapping, contains malformed provenance hints, or its
      provenance is not grounded in a local file.
    FileNotFoundError: If a cited file does not exist on disk.
  """
  raw_provenance = record.get("provenance")
  if not isinstance(raw_provenance, Mapping):
    raise provenance_utils.ProvenanceVerificationError(
        "Record is missing a `provenance` mapping."
    )
  try:
    record_provenance = provenance_utils.ProvenanceInput.model_validate(
        raw_provenance
    )
  except pydantic.ValidationError as exc:
    details = "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
        for error in exc.errors()
    )
    raise provenance_utils.ProvenanceVerificationError(
        f"Invalid provenance: {details}"
    ) from exc
  paper_ids = (
      provenance_utils.PaperId.from_mappings(record)
      if record_provenance.paper_ids is provenance_utils.MISSING
      else record_provenance.paper_ids
  )

  if record_provenance.fields:
    enriched_fields = _verify_field_provenances(
        record,
        record_provenance,
        record_index=record_index,
        paper_directory=paper_directory,
        manifest=manifest,
    )
    finalized = _finalize_record_fields_provenance(
        record_provenance,
        enriched_fields,
        paper_ids=paper_ids,
        record_index=record_index,
        paper_directory=paper_directory,
    )
    return {**record, "provenance": provenance_utils.to_dict(finalized)}

  verified = _verify_record_provenance(
      record_provenance,
      record,
      default_id=f"prov-{record_index}",
      paper_ids=paper_ids,
      paper_directory=paper_directory,
      manifest=manifest,
  )
  if isinstance(verified, provenance_utils.Provenance) and isinstance(
      verified.source,
      (provenance_utils.PdfSource, provenance_utils.TextSource),
  ):
    enriched = _synthesize_non_tabular_fields(verified, record)
  else:
    enriched = verified
  return {**record, "provenance": provenance_utils.to_dict(enriched)}


def clear_all_caches() -> None:
  """Clears all LRU caches across the provenance verification modules."""
  _resolve_path.cache_clear()
  text_provenance.clear_caches()
  pdf_provenance.clear_caches()
  tabular_provenance.clear_caches()


def _load_manifest(
    paper_directory: pathlib.Path,
) -> provenance_utils.PaperManifest:
  """Loads `paper_manifest.json` from `paper_directory` if present."""
  for candidate in (
      paper_directory / "processed" / "paper_manifest.json",
      paper_directory / "paper_manifest.json",
  ):
    if candidate.is_file():
      return provenance_utils.PaperManifest.model_validate_json(
          candidate.read_text(encoding="utf-8")
      )
  return provenance_utils.PaperManifest()


def _unwrap_records_payload(data: Any) -> tuple[list[Any], str]:
  """Extracts `(records, wrapper_key)` from a decoded JSON root payload."""
  if isinstance(data, dict):
    if "provenance" in data:
      return [data], ""
    for key in _RECORD_LIST_KEYS:
      if isinstance(val := data.get(key), list):
        return val, key
    for key, val in data.items():
      if isinstance(val, list) and any(
          isinstance(item, Mapping) for item in val
      ):
        return val, key
    for key, val in data.items():
      if isinstance(val, list):
        return val, key
    return [data], ""
  if isinstance(data, list):
    return data, ""
  raise ValueError(f"Unexpected JSON root type: {type(data).__name__}")


def _resolve_cli_path(raw_path: str) -> pathlib.Path:
  """Resolves `raw_path` to an expanded absolute path."""
  return pathlib.Path(raw_path).expanduser().absolute()


def _count_ungrounded_fields(
    verified_records: Sequence[Mapping[str, Any]],
) -> dict[str, int]:
  """Counts populated scalar data fields missing from `provenance.fields`.

  Excludes record metadata (`NON_DATA_RECORD_KEYS`), blank or `NaN` values,
  nested mappings and lists, and unannotated `False` booleans (which encode
  absence; `True` booleans still require provenance).

  Args:
    verified_records: Verified, enriched record mappings produced by
      `verify_and_enrich_record`.

  Returns:
    Mapping from field name to the count of verified records where that field
    lacks an entry in `provenance.fields`.
  """
  count_by_field: collections.Counter[str] = collections.Counter()
  for record in verified_records:
    grounded_fields = record["provenance"].get("fields") or ()
    for field_name, field_value in record.items():
      if (
          field_name in provenance_utils.NON_DATA_RECORD_KEYS
          or field_name in grounded_fields
          or not provenance_utils.is_populated_data_value(field_value)
      ):
        continue
      count_by_field[field_name] += 1
  return dict(count_by_field)


def main(argv: Sequence[str]) -> None:
  """Parses CLI flags and verifies candidate records against local files.

  Args:
    argv: Command-line arguments, starting with the program name.
  """
  parser = argparse.ArgumentParser(
      description=(
          "Deterministically verify Curator output records against local source"
          " files and enrich `provenance` with Antigravity sidecar coordinates."
      )
  )
  parser.add_argument(
      "-i",
      "--input-json",
      type=_resolve_cli_path,
      required=True,
      help=(
          "Path to the candidate curated JSON file (a JSON list of record"
          " objects or a dict wrapping a list of records, where each record"
          " contains a 'provenance' mapping as defined in SKILL.md)."
      ),
  )
  parser.add_argument(
      "-o",
      "--output-json",
      type=_resolve_cli_path,
      required=True,
      help=(
          "Path to write the verified, provenance-enriched JSON output. Always"
          " written on completion (matching the top-level list or wrapper-dict"
          " structure of --input-json, filtered to verified records), alongside"
          " '<output-json>.verification_report.json'."
      ),
  )
  parser.add_argument(
      "-p",
      "--paper-directory",
      type=_resolve_cli_path,
      required=True,
      help=(
          "Path to the downloaded paper directory (containing source files and"
          " optional paper_manifest.json)."
      ),
  )
  args = parser.parse_args(argv[1:])
  input_path = args.input_json
  output_path = args.output_json
  paper_directory = args.paper_directory

  data = json.loads(input_path.read_text(encoding="utf-8"))
  records, wrapper_key = _unwrap_records_payload(data)

  manifest = _load_manifest(paper_directory)

  verified_records: list[dict[str, Any]] = []
  failures: list[dict[str, Any]] = []

  for record_index, rec in enumerate(records, start=1):
    if not isinstance(rec, dict):
      reason = f"Expected record JSON object, got {type(rec).__name__}."
      failures.append(
          {"record_index": record_index, "reason": reason, "record": rec}
      )
      continue
    try:
      enriched = verify_and_enrich_record(
          rec,
          record_index=record_index,
          paper_directory=paper_directory,
          manifest=manifest,
      )
    except (
        provenance_utils.ProvenanceVerificationError,
        FileNotFoundError,
    ) as exc:
      failures.append(
          {"record_index": record_index, "reason": str(exc), "record": rec}
      )
    else:
      verified_records.append(enriched)

  out_payload: Any = (
      {**data, wrapper_key: verified_records}
      if wrapper_key
      else verified_records
  )

  output_path.parent.mkdir(parents=True, exist_ok=True)
  output_path.write_text(json.dumps(out_payload, indent=2), encoding="utf-8")

  report_path = output_path.with_name(
      f"{output_path.name}.verification_report.json"
  )
  report = {
      "total_input_records": len(records),
      "verified_records": len(verified_records),
      "rejected_records": len(failures),
      "ungrounded_field_counts": _count_ungrounded_fields(verified_records),
      "failures": failures,
  }
  report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

  print(
      "Provenance verification complete:"
      f" {len(verified_records)}/{len(records)} records verified ->"
      f" {output_path} (Report: {report_path})"
  )


if __name__ == "__main__":
  main(sys.argv)
