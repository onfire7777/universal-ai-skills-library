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

"""Typed domain models and helpers for provenance verification.

Defines three Pydantic layers: curator input models (`FieldInput`,
`ProvenanceInput`, `TableLocatorInput`, `PaperManifest`), resolved verifier
claims (`PdfQuoteClaim`, `TextQuoteClaim`, `TableClaim`, `FigureClaim`), and
strict verified outputs (`Provenance`, `RecordDefaults`, `RecordProvenance`,
`CompactedProvenance`, and the four `*Source` models).
"""

from __future__ import annotations

from collections.abc import Mapping
import functools
import math
import pathlib
import re
from typing import Annotated, Any, Final, Literal, Self, TypeVar

import pydantic

MISSING = pydantic.MISSING

IMAGE_EXTENSIONS: Final[tuple[str, ...]] = (
    ".png",
    ".jpg",
    ".jpeg",
    ".tif",
    ".tiff",
)

_NonEmptyStr = Annotated[
    str, pydantic.StringConstraints(strip_whitespace=True, min_length=1)
]
_StrippedStr = Annotated[str, pydantic.StringConstraints(strip_whitespace=True)]
_Normalized = (
    pydantic.StrictBool
    | pydantic.StrictStr
    | pydantic.StrictInt
    | Annotated[pydantic.StrictFloat, pydantic.Field(allow_inf_nan=False)]
)
_SourceType = Literal[
    "pdf_text",
    "pdf_table",
    "pdf_figure",
    "supplement_table",
    "supplement_text",
    "xml_text",
]
_EvidenceType = Literal["text", "image"]

# Normalizes each paper ID kind; group 1 is the bare ID.
# `_classify_paper_id` tries them in this order on an untyped `paper_id`.
_PATTERN_BY_PAPER_ID_KIND: Final[dict[str, re.Pattern[str]]] = {
    "pmcid": re.compile(r"(?i)^(?:pmcid:\s*)?pmc([1-9]\d*)$"),
    "doi": re.compile(
        r"(?i)^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)?(10\.\S+/\S+)$"
    ),
    "arxiv": re.compile(
        r"(?i)^(?:arxiv:\s*|https?://arxiv\.org/(?:abs|pdf)/)?"
        r"(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})(?:v\d+)?(?:\.pdf)?$"
    ),
    "openalex": re.compile(r"(?i)^(?:https?://openalex\.org/)?w([1-9]\d*)$"),
    "pmid": re.compile(r"(?i)^(?:pmid:\s*)?([1-9]\d*)$"),
}
_PREFIX_BY_PAPER_ID_KIND: Final[dict[str, str]] = {
    "pmcid": "PMC",
    "openalex": "W",
}


def _reject_empty_path(value: pathlib.Path) -> pathlib.Path:
  if value == pathlib.Path():
    raise ValueError("Path must not be empty.")
  return value


def _reject_optional_empty_path(
    value: pathlib.Path | MISSING,
) -> pathlib.Path | MISSING:
  if value is MISSING:
    return MISSING
  return _reject_empty_path(value)


class BoundingBox(pydantic.BaseModel):
  """Highlight box in page fractions; origin and `(x, y)` are top-left.

  Attributes:
    x: Left edge in `[0.0, 1.0]`.
    y: Top edge in `[0.0, 1.0]`.
    width: Width in `[0.0, 1.0]`.
    height: Height in `[0.0, 1.0]`.
  """

  model_config = pydantic.ConfigDict(frozen=True, extra="forbid", strict=True)
  x: float = pydantic.Field(ge=0.0, le=1.0)
  y: float = pydantic.Field(ge=0.0, le=1.0)
  width: float = pydantic.Field(ge=0.0, le=1.0)
  height: float = pydantic.Field(ge=0.0, le=1.0)


class TableLocator(pydantic.BaseModel):
  """Partial or record-header spreadsheet locator (`row_index` is 1-based).

  Attributes:
    sheet_name: Worksheet name or CSV/TSV filename, or `""` when unset.
    row_index: 1-based spreadsheet row number, or `0` when unset.
    cell_coordinates: Mapping from column or field name to A1 cell coordinate.
  """

  model_config = pydantic.ConfigDict(frozen=True, extra="forbid", strict=True)
  sheet_name: _StrippedStr = ""
  row_index: int = pydantic.Field(default=0, ge=0)
  cell_coordinates: dict[str, _NonEmptyStr] = pydantic.Field(
      default_factory=dict
  )

  def __bool__(self) -> bool:
    """Returns whether any spreadsheet locator field is populated."""
    return bool(self.sheet_name or self.row_index > 0 or self.cell_coordinates)


def _reject_empty_locator(value: TableLocator) -> TableLocator:
  if not value:
    raise ValueError("TableLocator must not be empty; use MISSING.")
  return value


class PaperId(pydantic.BaseModel):
  """Publication identifiers of one paper; at least one is set.

  Attributes:
    pmcid: Normalized PubMed Central ID (such as `"PMC1234567"`).
    pmid: Normalized PubMed ID (such as `"12345678"`).
    doi: Normalized DOI (such as `"10.1038/s41586-024-07487-w"`).
    arxiv: Normalized bare arXiv ID (such as `"2401.01234"`).
    openalex: Normalized OpenAlex work ID (such as `"W1234567890"`).
  """

  model_config = pydantic.ConfigDict(frozen=True, extra="forbid", strict=True)
  pmcid: (
      Annotated[str, pydantic.StringConstraints(pattern=r"^PMC[1-9]\d*$")]
      | MISSING
  ) = MISSING
  pmid: (
      Annotated[str, pydantic.StringConstraints(pattern=r"^[1-9]\d*$")]
      | MISSING
  ) = MISSING
  doi: (
      Annotated[str, pydantic.StringConstraints(pattern=r"^10\.\S+/\S+$")]
      | MISSING
  ) = MISSING
  arxiv: _NonEmptyStr | MISSING = MISSING
  openalex: (
      Annotated[str, pydantic.StringConstraints(pattern=r"^W[1-9]\d*$")]
      | MISSING
  ) = MISSING

  @pydantic.model_validator(mode="after")
  def _require_an_id(self) -> Self:
    if not self.all_ids:
      raise ValueError("PaperId needs at least one ID.")
    return self

  @property
  def all_ids(self) -> tuple[str, ...]:
    """Populated IDs ordered DOI, PMCID, PMID, arXiv, then OpenAlex."""
    ids = (self.doi, self.pmcid, self.pmid, self.arxiv, self.openalex)
    return tuple(i for i in ids if i is not MISSING)

  @classmethod
  def from_mappings(cls, *sources: Mapping[str, Any]) -> Self | MISSING:
    """Parses the paper IDs of the first source that has any.

    Typed keys such as `pmcid` or `doi` are normalized to their kind; an untyped
    `paper_id` is classified by its format. For example, `{"paper_id":
    "PMID:123", "doi": "https://doi.org/10.1/x"}` gives
    `PaperId(pmid="123", doi="10.1/x")`.

    Args:
      *sources: Mappings to search, such as a provenance object and its record.

    Returns:
      The IDs found, or `MISSING` if no source has a recognizable paper ID.
    """
    for source in sources:
      parsed = cls.from_raw(
          pmcid=_scalar_str(source, "pmcid"),
          pmid=_scalar_str(source, "pmid"),
          doi=_scalar_str(source, "doi"),
          arxiv=_scalar_str(source, "arxiv"),
          openalex=_scalar_str(source, "openalex"),
          paper_id=_scalar_str(source, "paper_id"),
      )
      if parsed is not MISSING:
        return parsed
    return MISSING

  @classmethod
  def from_raw(
      cls,
      *,
      pmcid: str | MISSING,
      pmid: str | MISSING,
      doi: str | MISSING,
      arxiv: str | MISSING,
      openalex: str | MISSING,
      paper_id: str | MISSING,
  ) -> Self | MISSING:
    """Parses raw ID hints into a `PaperId`, or `MISSING` if none match.

    Each typed hint is normalized to its kind; an untyped `paper_id` is
    classified by `_PATTERN_BY_PAPER_ID_KIND` order and fills that kind only
    when the corresponding typed hint is unset or invalid.

    Args:
      pmcid: Raw PubMed Central ID hint (such as `"PMC123"`), or `MISSING`.
      pmid: Raw PubMed ID hint (such as `"12345"`), or `MISSING`.
      doi: Raw DOI hint (such as `"10.1038/x"`), or `MISSING`.
      arxiv: Raw arXiv ID hint (such as `"2401.01234v2"`), or `MISSING`.
      openalex: Raw OpenAlex ID hint (such as `"W42"`), or `MISSING`.
      paper_id: Raw untyped paper ID hint classified as fallback, or `MISSING`.

    Returns:
      Normalized `PaperId` if at least one hint matches, else `MISSING`.
    """
    untyped_kind = (
        MISSING if paper_id is MISSING else _classify_paper_id(paper_id)
    )

    def resolve(kind: str, candidate: str | MISSING) -> str | MISSING:
      if candidate is not MISSING:
        normalized = _normalize_paper_id(kind, candidate)
        if normalized is not MISSING:
          return normalized
      if paper_id is not MISSING and untyped_kind == kind:
        return _normalize_paper_id(kind, paper_id)
      return MISSING

    resolved_pmcid = resolve("pmcid", pmcid)
    resolved_pmid = resolve("pmid", pmid)
    resolved_doi = resolve("doi", doi)
    resolved_arxiv = resolve("arxiv", arxiv)
    resolved_openalex = resolve("openalex", openalex)
    if all(
        value is MISSING
        for value in (
            resolved_pmcid,
            resolved_pmid,
            resolved_doi,
            resolved_arxiv,
            resolved_openalex,
        )
    ):
      return MISSING
    return cls(
        pmcid=resolved_pmcid,
        pmid=resolved_pmid,
        doi=resolved_doi,
        arxiv=resolved_arxiv,
        openalex=resolved_openalex,
    )

  @property
  def primary_id(self) -> str:
    """The ID written as the sidecar's `paper_id`: the first of `all_ids`."""
    return self.all_ids[0]

  @pydantic.model_serializer
  def _serialize(self) -> dict[str, str]:
    out = {"paper_id": self.primary_id}
    for kind, value in (
        ("pmcid", self.pmcid),
        ("pmid", self.pmid),
        ("doi", self.doi),
        ("arxiv", self.arxiv),
        ("openalex", self.openalex),
    ):
      if value is not MISSING:
        out[kind] = value
    return out


class PdfSource(pydantic.BaseModel):
  """Verified PDF quote location with highlight geometry on `page_number`.

  Attributes:
    page_number: 1-based PDF page number where `target_text` appears.
    box: Union highlight bounding box covering the matched text span.
    rects: Per-line or per-cell highlight boxes (at least one).
    target_text: Verbatim PDF quote verified on `page_number`.
    is_table: Whether the quote comes from a PDF table (`"pdf_table"`).
  """

  model_config = pydantic.ConfigDict(frozen=True, extra="forbid", strict=True)
  page_number: int = pydantic.Field(ge=1)
  box: BoundingBox
  rects: tuple[BoundingBox, ...] = pydantic.Field(min_length=1)
  target_text: _NonEmptyStr
  is_table: bool = False

  @property
  def source_type(self) -> _SourceType:
    """Source kind: `"pdf_table"` for tables or `"pdf_text"` for prose."""
    return "pdf_table" if self.is_table else "pdf_text"

  @property
  def type(self) -> _EvidenceType:
    """Sidecar annotation modality (`"text"`)."""
    return "text"

  @pydantic.model_serializer
  def _serialize(self) -> dict[str, Any]:
    return {
        "source_type": self.source_type,
        "type": self.type,
        "page_number": self.page_number,
        "box": self.box.model_dump(),
        "rects": [rect.model_dump() for rect in self.rects],
        "target_text": self.target_text,
    }


class TableSource(pydantic.BaseModel):
  """Verified spreadsheet row or cell location.

  Attributes:
    sheet_name: Matched worksheet name or CSV/TSV filename.
    row_index: 1-based matched spreadsheet row index.
    cell_coordinates: Mapping from column or field name to A1 cell coordinate.
    target_text: Verbatim cell value or `"col=val"` row summary.
  """

  model_config = pydantic.ConfigDict(frozen=True, extra="forbid", strict=True)
  sheet_name: _NonEmptyStr
  row_index: int = pydantic.Field(ge=1)
  cell_coordinates: dict[str, _NonEmptyStr] = pydantic.Field(
      default_factory=dict
  )
  target_text: _NonEmptyStr

  @property
  def source_type(self) -> _SourceType:
    """Source kind (`"supplement_table"`)."""
    return "supplement_table"

  @property
  def type(self) -> MISSING:
    """Always `MISSING` because spreadsheet locators have no PDF modality."""
    return MISSING

  @property
  def page_number(self) -> MISSING:
    """Always `MISSING` because spreadsheets are unpaginated."""
    return MISSING

  @pydantic.model_serializer
  def _serialize(self) -> dict[str, Any]:
    locator: dict[str, Any] = {
        "sheet_name": self.sheet_name,
        "row_index": self.row_index,
    }
    if self.cell_coordinates:
      locator["cell_coordinates"] = dict(self.cell_coordinates)
    return {
        "source_type": self.source_type,
        "table_locator": locator,
        "target_text": self.target_text,
    }


class TextSource(pydantic.BaseModel):
  """Verified quote location in an extracted text or XML document.

  Attributes:
    target_text: Verbatim quote matched in the text or XML source.
    page_number: 1-based page number (`1` when unpaginated).
    is_xml: Whether the source document is XML (`"xml_text"`).
  """

  model_config = pydantic.ConfigDict(frozen=True, extra="forbid", strict=True)
  target_text: _NonEmptyStr
  page_number: int = pydantic.Field(default=1, ge=1)
  is_xml: bool = False

  @property
  def source_type(self) -> _SourceType:
    """Source kind: `"xml_text"` for XML or `"supplement_text"` otherwise."""
    return "xml_text" if self.is_xml else "supplement_text"

  @property
  def type(self) -> _EvidenceType:
    """Sidecar annotation modality (`"text"`)."""
    return "text"

  @pydantic.model_serializer
  def _serialize(self) -> dict[str, Any]:
    return {
        "source_type": self.source_type,
        "type": self.type,
        "page_number": self.page_number,
        "target_text": self.target_text,
    }


class FigureSource(pydantic.BaseModel):
  """Verified figure evidence from a PDF page or standalone image file.

  At least one of `figure_label` or `target_text` must be non-empty.

  Attributes:
    figure_label: Human-readable figure label (such as `"Figure 2b"`).
    target_text: Caption or visual description of the figure evidence.
    image_file: Cropped or standalone figure image path.
    image_id: Manifest figure identifier.
    page_number: 1-based PDF page number of the figure.
    box: Normalized PDF page bounding box of the figure.
  """

  model_config = pydantic.ConfigDict(frozen=True, extra="forbid", strict=True)
  figure_label: _StrippedStr = ""
  target_text: _StrippedStr = ""
  image_file: Annotated[
      pathlib.Path | MISSING,
      pydantic.AfterValidator(_reject_optional_empty_path),
  ] = MISSING
  image_id: _StrippedStr = ""
  page_number: int | MISSING = pydantic.Field(default=MISSING, ge=1)
  box: BoundingBox | MISSING = MISSING

  @pydantic.model_validator(mode="after")
  def _require_description(self) -> Self:
    if not (self.figure_label or self.target_text):
      raise ValueError("FigureSource requires `figure_label` or `target_text`.")
    return self

  @property
  def source_type(self) -> _SourceType:
    """Source kind (`"pdf_figure"`)."""
    return "pdf_figure"

  @property
  def type(self) -> _EvidenceType:
    """Sidecar annotation modality (`"image"`)."""
    return "image"

  @pydantic.model_serializer
  def _serialize(self) -> dict[str, Any]:
    out: dict[str, Any] = {"source_type": self.source_type, "type": self.type}
    if self.image_file is not MISSING:
      out["image_file"] = str(self.image_file)
    if self.image_id:
      out["image_id"] = self.image_id
    if self.figure_label:
      out["figure_label"] = self.figure_label
    if self.page_number is not MISSING:
      out["page_number"] = self.page_number
    if self.box is not MISSING:
      out["box"] = self.box.model_dump()
    if self.target_text:
      out["target_text"] = self.target_text
    return out


def to_dict(model: pydantic.BaseModel) -> dict[str, Any]:
  """Serializes populated fields of `model` to a JSON-compatible dict."""
  return model.model_dump(mode="json", exclude_defaults=True)


def _flatten_nested(dumped: dict[str, Any], *keys: str) -> dict[str, Any]:
  """Splices nested sub-model dicts under `keys` inline in place."""
  nested = frozenset(keys)
  out: dict[str, Any] = {}
  for key, value in dumped.items():
    if key in nested:
      out |= value
    else:
      out[key] = value
  return out


class CompactedProvenance(pydantic.BaseModel):
  """A field provenance without the keys that repeat its record `header`.

  Every field defaults to `MISSING` when absent or omitted as redundant with
  `header`. Serializes `paper_id` keys inline.

  Attributes:
    id: Annotation ID when not `<header.id>-<field_name>`.
    paper_id: Paper IDs when distinct from `header.paper_id`.
    file_path: Source path when distinct from `header.file_path`.
    source_type: Source kind when `file_path` or kind differs from `header`.
    type: Modality when `file_path` or modality differs (always `MISSING` for
      `TableSource`).
    image_file: Figure image path for figure fields.
    image_id: Manifest figure ID for figure fields.
    figure_label: Figure label for figure fields.
    page_number: 1-based page number for paginated sources.
    box: Union highlight or figure bounding box.
    rects: Per-line or per-cell PDF highlight boxes.
    table_locator: Non-empty spreadsheet locator (omits `sheet_name` when
      matching a same-file `header`, and `row_index` when sheet and row match).
    target_text: Verbatim quote or figure description.
    normalized: Curator-normalized `bool`, `str`, `int`, or finite `float`.
    row_anchor: Row or entity disambiguation anchor.
  """

  model_config = pydantic.ConfigDict(frozen=True, extra="forbid", strict=True)
  id: _NonEmptyStr | MISSING = MISSING
  paper_id: PaperId | MISSING = MISSING
  file_path: (
      Annotated[pathlib.Path, pydantic.AfterValidator(_reject_empty_path)]
      | MISSING
  ) = MISSING
  source_type: _SourceType | MISSING = MISSING
  type: _EvidenceType | MISSING = MISSING
  image_file: Annotated[
      pathlib.Path | MISSING,
      pydantic.AfterValidator(_reject_optional_empty_path),
  ] = MISSING
  image_id: _NonEmptyStr | MISSING = MISSING
  figure_label: _NonEmptyStr | MISSING = MISSING
  page_number: int | MISSING = pydantic.Field(default=MISSING, ge=1)
  box: BoundingBox | MISSING = MISSING
  rects: tuple[BoundingBox, ...] | MISSING = pydantic.Field(
      default=MISSING, min_length=1
  )
  table_locator: (
      Annotated[TableLocator, pydantic.AfterValidator(_reject_empty_locator)]
      | MISSING
  ) = MISSING
  target_text: _NonEmptyStr | MISSING = MISSING
  normalized: _Normalized | MISSING = MISSING
  row_anchor: _NonEmptyStr | MISSING = MISSING

  @pydantic.model_serializer(mode="wrap")
  def _serialize_flat(
      self, handler: pydantic.SerializerFunctionWrapHandler
  ) -> dict[str, Any]:
    return _flatten_nested(handler(self), "paper_id")


class Provenance(pydantic.BaseModel):
  """One verified citation with a concrete `source` location.

  Used at three levels: each field provenance in `RecordProvenance.fields`, a
  standalone record `provenance` with no `fields`, or `RecordProvenance.header`
  when a row-level citation was verified first and its `fields` were
  synthesized.

  Attributes:
    id: Provenance annotation ID (such as `"prov-1"`).
    paper_id: Normalized publication IDs for the cited paper.
    file_path: Non-empty path to the verified source file.
    source: Verified PDF, spreadsheet, text/XML, or figure location.
    normalized: Curator-normalized `bool`, `str`, `int`, or finite `float`.
    row_anchor: Row or entity anchor used to disambiguate quotes.
  """

  model_config = pydantic.ConfigDict(frozen=True, extra="forbid", strict=True)
  id: _StrippedStr = ""
  paper_id: PaperId | MISSING = MISSING
  file_path: Annotated[
      pathlib.Path, pydantic.AfterValidator(_reject_empty_path)
  ]
  source: pydantic.SerializeAsAny[
      PdfSource | TableSource | TextSource | FigureSource
  ]
  normalized: _Normalized | MISSING = MISSING
  row_anchor: _StrippedStr = ""

  @property
  def source_type(self) -> _SourceType:
    """Source kind of `source`."""
    return self.source.source_type

  @property
  def type(self) -> _EvidenceType | MISSING:
    """Sidecar modality of `source`, or `MISSING` for spreadsheets."""
    return self.source.type

  @property
  def page_number(self) -> int | MISSING:
    """1-based page number of `source`, or `MISSING` when unpaginated."""
    return self.source.page_number

  @property
  def table_locator(self) -> TableLocator | MISSING:
    """Spreadsheet locator of `source`, or `MISSING` for non-table sources."""
    if isinstance(self.source, TableSource):
      return TableLocator(
          sheet_name=self.source.sheet_name,
          row_index=self.source.row_index,
          cell_coordinates=self.source.cell_coordinates,
      )
    return MISSING

  def compact(
      self, *, header: Provenance | RecordDefaults, field_name: str
  ) -> CompactedProvenance:
    """Returns a `CompactedProvenance` omitting keys that match `header`.

    Omits `id` when equal to `<header.id>-<field_name>` and `paper_id` when
    equal to `header.paper_id`. For same-file fields, also omits matching
    `file_path`, `source_type`, `type` (always `MISSING` for `TableSource`),
    `table_locator.sheet_name`, and (when the sheet also matches) `row_index`.
    Geometry, `page_number`, quotes, `cell_coordinates`, `normalized`, and
    `row_anchor` remain on the field.

    Args:
      header: Parent record `Provenance` or `RecordDefaults`.
      field_name: Record field key used for default `<header.id>-<key>` IDs.
    """
    same_file = self.file_path == header.file_path
    build = functools.partial(
        CompactedProvenance,
        id=(
            MISSING
            if not self.id or self.id == f"{header.id}-{field_name}"
            else self.id
        ),
        paper_id=(
            MISSING
            if self.paper_id is MISSING or self.paper_id == header.paper_id
            else self.paper_id
        ),
        file_path=MISSING if same_file else self.file_path,
        source_type=(
            MISSING
            if same_file and self.source_type == header.source_type
            else self.source_type
        ),
        type=(
            MISSING
            if self.type is MISSING or (same_file and self.type == header.type)
            else self.type
        ),
        normalized=self.normalized,
        row_anchor=self.row_anchor or MISSING,
    )
    match self.source:
      case PdfSource() as src:
        return build(
            page_number=src.page_number,
            box=src.box,
            rects=src.rects,
            target_text=src.target_text,
        )
      case TableSource() as src:
        header_loc = header.table_locator
        if (
            same_file
            and header_loc is not MISSING
            and src.sheet_name == header_loc.sheet_name
        ):
          locator = TableLocator(
              row_index=(
                  0 if src.row_index == header_loc.row_index else src.row_index
              ),
              cell_coordinates=src.cell_coordinates,
          )
        else:
          locator = TableLocator(
              sheet_name=src.sheet_name,
              row_index=src.row_index,
              cell_coordinates=src.cell_coordinates,
          )
        return build(
            table_locator=locator if locator else MISSING,
            target_text=src.target_text,
        )
      case TextSource() as src:
        return build(
            page_number=src.page_number,
            target_text=src.target_text,
        )
      case FigureSource() as src:
        return build(
            image_file=src.image_file,
            image_id=src.image_id or MISSING,
            figure_label=src.figure_label or MISSING,
            page_number=src.page_number,
            box=src.box,
            target_text=src.target_text or MISSING,
        )

  @pydantic.model_serializer(mode="wrap")
  def _serialize_flat(
      self, handler: pydantic.SerializerFunctionWrapHandler
  ) -> dict[str, Any]:
    return _flatten_nested(handler(self), "paper_id", "source")


class RecordDefaults(pydantic.BaseModel):
  """Shared record-level metadata above curator-supplied `fields`.

  When the curator populates `provenance.fields` directly, only those fields
  are verified against source files. The record header carries shared
  defaults (`file_path`, `paper_id`, `source_type`, and optional page or
  sheet/row hints) without a verified `source`, so it has no highlight `box`
  and does not require `target_text`.

  Attributes:
    id: Record provenance ID, such as `"prov-1"`.
    paper_id: Paper IDs of the record, or `MISSING`.
    file_path: Default source file of the record's fields.
    source_type: Source kind of the record's evidence.
    type: Evidence type, `"text"` or `"image"`, or `MISSING`.
    image_file: Extracted figure image file path, or `MISSING`.
    image_id: Manifest image identifier for the figure, or `MISSING`.
    figure_label: Human-readable figure label, or `MISSING`.
    page_number: 1-based page of the record's evidence, or `MISSING`.
    table_locator: Non-empty spreadsheet sheet/row locator, or `MISSING`.
    target_text: Unverified record-level quote, or `MISSING`.
    row_anchor: Label of the table row holding the record's values, or
      `MISSING`.
  """

  model_config = pydantic.ConfigDict(frozen=True, extra="forbid", strict=True)
  id: _NonEmptyStr
  paper_id: PaperId | MISSING = MISSING
  file_path: Annotated[
      pathlib.Path, pydantic.AfterValidator(_reject_empty_path)
  ]
  source_type: _SourceType
  type: _EvidenceType | MISSING = MISSING
  image_file: Annotated[
      pathlib.Path | MISSING,
      pydantic.AfterValidator(_reject_optional_empty_path),
  ] = MISSING
  image_id: _NonEmptyStr | MISSING = MISSING
  figure_label: _NonEmptyStr | MISSING = MISSING
  page_number: int | MISSING = pydantic.Field(default=MISSING, ge=1)
  table_locator: (
      Annotated[TableLocator, pydantic.AfterValidator(_reject_empty_locator)]
      | MISSING
  ) = MISSING
  target_text: _NonEmptyStr | MISSING = MISSING
  row_anchor: _NonEmptyStr | MISSING = MISSING

  @pydantic.model_serializer(mode="wrap")
  def _serialize_flat(
      self, handler: pydantic.SerializerFunctionWrapHandler
  ) -> dict[str, Any]:
    return _flatten_nested(handler(self), "paper_id")


class RecordProvenance(pydantic.BaseModel):
  """Verified record-level provenance pairing a row `header` with `fields`.

  `header` is a `Provenance` when a row-level citation was verified first and
  `fields` were synthesized from that match. `header` is a `RecordDefaults`
  when the curator listed `provenance.fields` directly and only the individual
  fields were verified. A verified record with no `fields` uses `Provenance`
  directly.

  Attributes:
    header: Verified row `Provenance` when `fields` were synthesized from a row
      match, or `RecordDefaults` when the curator supplied `fields`.
    fields: Verified field provenances by record field name. Each serializes
      without keys that repeat `header`.
  """

  model_config = pydantic.ConfigDict(frozen=True, extra="forbid", strict=True)
  header: Provenance | RecordDefaults
  fields: dict[str, Provenance] = pydantic.Field(min_length=1)

  @pydantic.model_validator(mode="after")
  def _require_header_id(self) -> Self:
    if not self.header.id:
      raise ValueError("RecordProvenance.header needs a non-empty `id`.")
    return self

  @pydantic.model_serializer
  def _serialize_flat(self) -> dict[str, Any]:
    return to_dict(self.header) | {
        "fields": {
            name: to_dict(
                field_prov.compact(header=self.header, field_name=name)
            )
            for name, field_prov in self.fields.items()
        }
    }


def parse_positive_int(value: Any) -> int | None:
  """Parses an int >= 1 from a non-bool int or ASCII digits, else `None`."""
  if isinstance(value, bool):
    return None
  if isinstance(value, int):
    return value if value >= 1 else None
  if isinstance(value, str):
    stripped = value.strip()
    if stripped.isascii() and stripped.isdigit():
      parsed = int(stripped)
      return parsed if parsed >= 1 else None
  return None


_T = TypeVar("_T")


class _OrMissing:
  """Substitutes `MISSING` when inner schema validation fails."""

  @classmethod
  def __get_pydantic_core_schema__(
      cls, source_type: Any, handler: pydantic.GetCoreSchemaHandler
  ) -> Any:
    return {
        "type": "default",
        "schema": handler(source_type),
        "default": MISSING,
        "on_error": "default",
    }


def _blank_to_missing(value: Any) -> Any:
  """Converts `None` and blank strings to `MISSING`."""
  if value is None or (isinstance(value, str) and not value.strip()):
    return MISSING
  return value


# Optional curator key: absent, `None`, and blank strings become `MISSING`;
# explicit malformed values fail validation loudly.
Hint = Annotated[_T | MISSING, pydantic.BeforeValidator(_blank_to_missing)]

# Lenient optional curator key: absent or invalid values degrade to `MISSING`.
# Used only for non-inherited / pass-through keys (`id`, paper IDs,
# `normalized`, `box`, `ManifestFigure.image_id`, and
# `TableLocatorInput.cell_coordinates`, which external callers may pass A1
# strings or lists to).
_LenientHint = Annotated[_T | MISSING, _OrMissing]


def _strip(value: Any) -> Any:
  return value.strip() if isinstance(value, str) else value


def _strip_lower(value: Any) -> Any:
  return value.strip().lower() if isinstance(value, str) else value


def _drop_blank_values(value: Any) -> Any:
  """Drops None and blank values, so `{"Gene": "B7", "Pos": " "}` keeps Gene."""
  if not isinstance(value, Mapping):
    return value
  return {k: v for k, v in value.items() if v is not None and str(v).strip()}


_CellCoordinates = Annotated[
    dict[str, _NonEmptyStr],
    pydantic.BeforeValidator(_drop_blank_values),
    pydantic.Field(min_length=1),
]
_CELL_COORDINATES_ADAPTER: Final[
    pydantic.TypeAdapter[dict[str, _NonEmptyStr]]
] = pydantic.TypeAdapter(
    _CellCoordinates,
    config=pydantic.ConfigDict(coerce_numbers_to_str=True),
)


def _has_valid_cell_coordinates(value: Any) -> bool:
  try:
    _CELL_COORDINATES_ADAPTER.validate_python(value)
  except pydantic.ValidationError:
    return False
  return True


def _blank_table_locator_to_missing(value: Any) -> Any:
  """Converts blank values and blank `table_locator` mappings to `MISSING`."""
  if isinstance(value, Mapping):
    if all(
        not _has_valid_cell_coordinates(member)
        if key == "cell_coordinates"
        else _blank_to_missing(member) is MISSING
        for key, member in value.items()
    ):
      return MISSING
    return value
  return _blank_to_missing(value)


def _keep_box_keys(value: Any) -> Any:
  """Keeps only `BoundingBox` keys, so an extra `"page"` key is ignored."""
  if not isinstance(value, Mapping):
    return value
  return {k: v for k, v in value.items() if k in BoundingBox.model_fields}


def _drop_non_mappings(value: Any) -> Any:
  """Keeps only object-valued items; a non-object `fields` becomes `{}`."""
  if not isinstance(value, Mapping):
    return {}
  return {k: v for k, v in value.items() if isinstance(v, Mapping)}


_InputPath = Annotated[
    pathlib.Path,
    pydantic.BeforeValidator(_strip),
    pydantic.AfterValidator(_reject_empty_path),
]
# Strict so that `True` and `3.0` are rejected; digit strings such as `" 3 "`
# are parsed first.
_InputPositiveInt = Annotated[
    pydantic.StrictInt,
    pydantic.Field(ge=1),
    pydantic.BeforeValidator(lambda value: parse_positive_int(value) or value),
]


class TableLocatorInput(pydantic.BaseModel):
  """Curator `table_locator` hints; requires at least one valid hint.

  Explicit malformed `sheet_name` or `row_index` values fail validation;
  `cell_coordinates` degrades invalid values to `MISSING`.

  Attributes:
    sheet_name: Worksheet name or CSV/TSV filename.
    row_index: 1-based row number (digit strings such as `"4"` are parsed).
    cell_coordinates: Non-empty column-to-A1 mapping (blank entries dropped).
  """

  model_config = pydantic.ConfigDict(
      frozen=True, extra="ignore", coerce_numbers_to_str=True
  )

  sheet_name: Hint[_NonEmptyStr] = MISSING
  row_index: Hint[_InputPositiveInt] = MISSING
  cell_coordinates: _LenientHint[_CellCoordinates] = MISSING

  @pydantic.model_validator(mode="after")
  def _require_a_hint(self) -> Self:
    if (
        self.sheet_name is MISSING
        and self.row_index is MISSING
        and self.cell_coordinates is MISSING
    ):
      raise ValueError("`table_locator` has no valid hint.")
    return self

  def to_table_locator(self) -> TableLocator:
    """Converts parsed curator hints into a strict `TableLocator`."""
    return TableLocator(
        sheet_name="" if self.sheet_name is MISSING else self.sheet_name,
        row_index=0 if self.row_index is MISSING else self.row_index,
        cell_coordinates=(
            {}
            if self.cell_coordinates is MISSING
            else dict(self.cell_coordinates)
        ),
    )


class FieldInput(pydantic.BaseModel):
  """One `provenance.fields.<name>` object, keyed exactly as in the JSON.

  For example, `{"target_text": " 9.35 ", "page_number": "3", "box": null}`
  parses to `target_text="9.35"`, `page_number=3`, and every other key
  `MISSING`. Unset keys of a field provenance inherit the record's values when
  the field refers to the same file; a field that cites a different file
  inherits none of the record's page, table, anchor, or source-type hints and
  must state its own. Absent keys, `None`, blank strings, and empty or all-blank
  `table_locator` mappings resolve to `MISSING`; explicit malformed locator or
  citation hints raise `pydantic.ValidationError`, while `id`, paper IDs,
  `normalized`, `box`, and `cell_coordinates` degrade to `MISSING`.

  Attributes:
    id: Annotation ID (defaults to `prov-<index>` or `prov-<index>-<field>`).
    paper_id: Untyped paper ID classified by format (see `PaperId.from_raw`).
    pmcid: PubMed Central ID (such as `"PMC1234567"`).
    pmid: PubMed ID (such as `"12345678"`).
    doi: DOI (such as `"10.1038/s41586-024-07487-w"`).
    arxiv: arXiv ID (such as `"2401.01234"`).
    openalex: OpenAlex work ID (such as `"W1234567890"`).
    file_path: Source file path, absolute or relative to `paper_directory`.
    source_type: Evidence kind (`"pdf_figure"` forces figure verification,
      `"pdf_table"`/`"xml_text"` sets `is_table`/`is_xml`, prose kinds drop
      inherited record `row_anchor`; otherwise the extension decides).
    type: `"text"` or `"image"` (`"image"` forces figure verification).
    page_number: Preferred 1-based page number.
    row_anchor: Row or entity label disambiguating repeated quotes.
    target_text: Verbatim source quote, or figure caption/description.
    normalized: Curator-normalized `bool`, `str`, `int`, or finite `float`.
    table_locator: Spreadsheet sheet, row, and cell hints.
    image_file: Cropped figure or rendered page image path.
    image_id: Figure identifier in `paper_manifest.json`.
    figure_label: Human-readable figure label (such as `"Figure 2b"`).
    box: Normalized figure box, used only when no manifest figure matches.
  """

  model_config = pydantic.ConfigDict(
      frozen=True, extra="ignore", coerce_numbers_to_str=True
  )

  id: _LenientHint[_NonEmptyStr] = MISSING
  paper_id: _LenientHint[_NonEmptyStr] = MISSING
  pmcid: _LenientHint[_NonEmptyStr] = MISSING
  pmid: _LenientHint[_NonEmptyStr] = MISSING
  doi: _LenientHint[_NonEmptyStr] = MISSING
  arxiv: _LenientHint[_NonEmptyStr] = MISSING
  openalex: _LenientHint[_NonEmptyStr] = MISSING
  file_path: Hint[_InputPath] = MISSING
  source_type: Hint[
      Annotated[_SourceType, pydantic.BeforeValidator(_strip_lower)]
  ] = MISSING
  type: Hint[
      Annotated[_EvidenceType, pydantic.BeforeValidator(_strip_lower)]
  ] = MISSING
  page_number: Hint[_InputPositiveInt] = MISSING
  row_anchor: Hint[_NonEmptyStr] = MISSING
  target_text: Hint[_NonEmptyStr] = MISSING
  normalized: _LenientHint[_Normalized] = MISSING
  table_locator: Annotated[
      TableLocatorInput | MISSING,
      pydantic.BeforeValidator(_blank_table_locator_to_missing),
  ] = MISSING
  image_file: Hint[_InputPath] = MISSING
  image_id: Hint[_NonEmptyStr] = MISSING
  figure_label: Hint[_NonEmptyStr] = MISSING
  # Only figures read `box`; PDF quote boxes are recomputed.
  box: _LenientHint[
      Annotated[BoundingBox, pydantic.BeforeValidator(_keep_box_keys)]
  ] = MISSING

  @property
  def paper_ids(self) -> PaperId | MISSING:
    """The paper IDs among this field's own keys, or `MISSING` if none."""
    return PaperId.from_raw(
        pmcid=self.pmcid,
        pmid=self.pmid,
        doi=self.doi,
        arxiv=self.arxiv,
        openalex=self.openalex,
        paper_id=self.paper_id,
    )

  @property
  def has_evidence(self) -> bool:
    """Whether any key locating or quoting the source is set."""
    return any(
        value is not MISSING
        for value in (
            self.target_text,
            self.file_path,
            self.page_number,
            self.table_locator,
            self.image_file,
            self.image_id,
            self.figure_label,
            self.row_anchor,
        )
    )


class ProvenanceInput(FieldInput):
  """A record's `provenance` object as written by the curator (see `SKILL.md`).

  Inherits every `FieldInput` key as the record-level default or standalone
  row-level citation.

  Attributes:
    fields: Field provenances keyed by record field name; non-object entries are
      dropped.
  """

  fields: Annotated[
      dict[str, FieldInput], pydantic.BeforeValidator(_drop_non_mappings)
  ] = pydantic.Field(default_factory=dict)


class ManifestFigure(pydantic.BaseModel):
  """One extracted PDF figure listed in `paper_manifest.json`.

  Attributes:
    image_file: Relative or absolute path to the cropped figure image.
    page_number: 1-based PDF page number where the figure appears.
    box: Normalized `[0.0, 1.0]` bounding box of the figure on `page_number`.
    image_id: Optional manifest figure identifier, or `MISSING`.
  """

  model_config = pydantic.ConfigDict(
      frozen=True, extra="ignore", coerce_numbers_to_str=True
  )

  image_file: _InputPath
  page_number: _InputPositiveInt
  box: BoundingBox
  image_id: _LenientHint[_NonEmptyStr] = MISSING


class ManifestPdf(pydantic.BaseModel):
  """One processed PDF listed in `paper_manifest.json`."""

  model_config = pydantic.ConfigDict(
      frozen=True, extra="ignore", coerce_numbers_to_str=True
  )

  source_pdf: _InputPath
  figures: tuple[ManifestFigure, ...] = ()


class PaperManifest(pydantic.BaseModel):
  """Parsed `paper_manifest.json` figure index."""

  model_config = pydantic.ConfigDict(
      frozen=True, extra="ignore", coerce_numbers_to_str=True
  )

  pdfs: tuple[ManifestPdf, ...] = ()


def _require_absolute(value: pathlib.Path) -> pathlib.Path:
  if not value.is_absolute():
    raise ValueError(f"Path must be absolute: {value}")
  return value


_AbsolutePath = Annotated[
    pathlib.Path, pydantic.AfterValidator(_require_absolute)
]


class _ResolvedClaim(pydantic.BaseModel):
  """Keys every claim kind has once inheritance and file resolution are done.

  Attributes:
    id: Non-empty annotation ID (defaulted when unset in curator input).
    paper_id: Normalized paper IDs for the claim.
    row_anchor: Effective row anchor after inheritance.
    normalized: Curator-normalized `bool`, `str`, `int`, or finite `float`.
  """

  model_config = pydantic.ConfigDict(frozen=True, extra="forbid", strict=True)
  id: _NonEmptyStr
  paper_id: PaperId | MISSING = MISSING
  row_anchor: _StrippedStr = ""
  normalized: _Normalized | MISSING = MISSING


class PdfQuoteClaim(_ResolvedClaim):
  """A quote to find and box in `pdf_path`, preferably on `page_number`.

  Attributes:
    pdf_path: Absolute PDF path to search (or companion PDF for a `.txt` path).
    target_text: Verbatim quote or `"anchor | value"` cell text to locate.
    page_number: 1-based page searched first.
    is_table: Whether the quote comes from a PDF table (`"pdf_table"`).
    allow_unanchored_fallback: Whether an inherited `row_anchor` may be dropped
      when absent or unaligned on the page.
  """

  pdf_path: _AbsolutePath
  target_text: _NonEmptyStr
  page_number: int | MISSING = pydantic.Field(default=MISSING, ge=1)
  is_table: bool
  allow_unanchored_fallback: bool = False


class TextQuoteClaim(_ResolvedClaim):
  """A quote to find in extracted text, markup, or a DOCX/DOC document.

  Attributes:
    file_path: Cited source file preserved on the verified `Provenance`, such as
      `supplement.docx` rather than its `.parsed.txt` cache.
    text_paths: On-disk text files to search in order: first `file_path` itself
      for text/markup files or `<name>.parsed.txt` for DOCX/DOC, followed when
      present by `<name>.parsed.txt` for `.xml` and `.tex` supplements. Empty
      `()` when no extracted text exists on disk, so `file_path` is parsed in
      memory.
    target_text: Verbatim quote to match.
    page_number: 1-based page hint from the curator, or `MISSING`.
    source_type: Curator `source_type` hint, or `MISSING` to infer from
      `file_path`.
    allow_unanchored_fallback: Whether an inherited `row_anchor` may fall back
      to unanchored matching when absent.
  """

  file_path: _AbsolutePath
  text_paths: tuple[_AbsolutePath, ...]
  target_text: _NonEmptyStr
  page_number: int | MISSING = pydantic.Field(default=MISSING, ge=1)
  source_type: _SourceType | MISSING = MISSING
  allow_unanchored_fallback: bool = False

  @property
  def is_xml(self) -> bool:
    """Whether the verified source kind is `"xml_text"`."""
    return self.source_type == "xml_text" or (
        self.source_type is MISSING and self.file_path.suffix.lower() == ".xml"
    )


class TableClaim(_ResolvedClaim):
  """A spreadsheet row or cell to match; the locator and quote are hints.

  Attributes:
    file_path: Absolute path to the spreadsheet or delimited supplement.
    table_locator: Sheet, row, and cell hints (empty when unspecified).
    target_text: Verbatim quote matched against row text.
  """

  file_path: _AbsolutePath
  table_locator: TableLocator = pydantic.Field(default_factory=TableLocator)
  target_text: _StrippedStr = ""


class FigureClaim(_ResolvedClaim):
  """A figure, with its `paper_manifest.json` location applied if listed.

  Attributes:
    file_path: Manifest `source_pdf` path when matched in `paper_manifest.json`,
      otherwise the resolved figure or PDF path.
    source: Verified `FigureSource` built from manifest metadata or curator
      hints.
  """

  file_path: Annotated[
      pathlib.Path, pydantic.AfterValidator(_reject_empty_path)
  ]
  source: FigureSource


# A record or field provenance after inheritance, path resolution, and
# classification by file type; each kind requires the keys its verifier reads.
Claim = PdfQuoteClaim | TextQuoteClaim | TableClaim | FigureClaim


class ProvenanceVerificationError(Exception):
  """A curated record or field failed provenance verification."""


class BlankCellError(ProvenanceVerificationError):
  """A tabular field provenance matched a row without a non-empty cell."""


NON_DATA_RECORD_KEYS: Final[frozenset[str]] = frozenset(
    {"provenance", "paper_id", *PaperId.model_fields}
)


def is_blank_value(value: Any) -> bool:
  """Returns whether `value` is `None`, a `NaN` float, or a blank string."""
  return (
      value is None
      or (isinstance(value, float) and math.isnan(value))
      or (isinstance(value, str) and not value.strip())
  )


def is_populated_data_value(value: Any) -> bool:
  """Returns whether `value` is a scalar that needs its own provenance.

  Blank values (`is_blank_value`), `False` (which encodes absence; `True` still
  needs provenance), and nested mappings or lists are excluded. Zeros and
  infinite floats are populated.

  Args:
    value: Curated record field value to inspect.
  """
  return not (
      is_blank_value(value)
      or value is False
      or isinstance(value, (Mapping, list))
  )


def is_figure_provenance(
    *, source_type: str, prov_type: str, path: pathlib.Path
) -> bool:
  """Returns whether the provenance metadata or path represents a figure.

  Args:
    source_type: Provenance `source_type` field value.
    prov_type: Provenance `type` field value.
    path: Source file path checked against `IMAGE_EXTENSIONS`.

  Returns:
    `True` if the provenance represents a figure, or `False` otherwise.
  """
  return (
      source_type.lower() == "pdf_figure"
      or prov_type.lower() == "image"
      or path.suffix.lower() in IMAGE_EXTENSIONS
  )


def _scalar_str(mapping: Mapping[str, Any], key: str) -> str:
  """Returns `mapping[key]` stripped if a non-empty scalar, else `""`."""
  value = mapping.get(key)
  if isinstance(value, bool):
    return ""
  if isinstance(value, str):
    return value.strip()
  if isinstance(value, int) or (
      isinstance(value, float) and math.isfinite(value)
  ):
    return str(value)
  return ""


def _normalize_paper_id(kind: str, text: str) -> str | MISSING:
  """Returns `text` as a normalized ID of `kind`, or `MISSING` if not one."""
  if match := _PATTERN_BY_PAPER_ID_KIND[kind].match(text):
    return _PREFIX_BY_PAPER_ID_KIND.get(kind, "") + match.group(1)
  return MISSING


def _classify_paper_id(text: str) -> str | MISSING:
  """Returns the matching `_PATTERN_BY_PAPER_ID_KIND` key, or `MISSING`."""
  for kind, pattern in _PATTERN_BY_PAPER_ID_KIND.items():
    if pattern.match(text):
      return kind
  return MISSING
