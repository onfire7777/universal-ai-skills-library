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

"""Classes used in paper fetching."""

import collections
from collections.abc import Iterable, Mapping, Sequence
import enum
import io
import json
import re
import tarfile
from typing import Final
from etils import epath


class Content(enum.StrEnum):
  """The different types of content we can fetch for a paper."""

  ABSTRACT = enum.auto()
  FULLTEXT_ANY = enum.auto()
  FULLTEXT_PDF = enum.auto()
  FULLTEXT_XML = enum.auto()
  FULLTEXT_TXT = enum.auto()
  FULLTEXT_TEX = enum.auto()
  FIGURES = enum.auto()
  SUPPLEMENTS = enum.auto()


# What each type of content "counts" as providing. E.g.:
# - Getting a PDF also provides the abstract and figures.
# - Getting a TeX src directory from arXiv also provides supplements.
#
# The script will halt after downloading files that provide all the needed
# types of content. Metadata for the run indicates which file(s) to look at
# for each content type.
#
# In the skill, we tell the model what to ask for in common scenarios. E.g.:
# - For a human reader: (fulltext_any, fulltext_pdf). Will search thoroughly for
# a PDF, but still grab fulltext in another format as a fallback.
# - If an abstract is sufficient: (abstract). Stops after getting the abstract
# only. Will try abstract-only sources, but may get the fulltext if that happens
# to be the easiest way to access the abstract.
# - If figures are strictly required: (fulltext_any, figures). Will grab
# fulltext but also keep searching for figures, either as standalone files or
# from a PDF.
PROVIDES: Final[Mapping[Content, Sequence[Content]]] = {
    Content.ABSTRACT: [Content.ABSTRACT],
    Content.FULLTEXT_ANY: [Content.FULLTEXT_ANY, Content.ABSTRACT],
    Content.FULLTEXT_PDF: [
        Content.FULLTEXT_ANY,
        Content.ABSTRACT,
        Content.FIGURES,
        Content.FULLTEXT_PDF,
    ],
    Content.FULLTEXT_XML: [
        Content.FULLTEXT_ANY,
        Content.ABSTRACT,
        Content.FULLTEXT_XML,
    ],
    Content.FULLTEXT_TXT: [
        Content.FULLTEXT_ANY,
        Content.ABSTRACT,
        Content.FULLTEXT_TXT,
    ],
    Content.FULLTEXT_TEX: [
        Content.FULLTEXT_ANY,
        Content.ABSTRACT,
        Content.FIGURES,
        Content.SUPPLEMENTS,
        Content.FULLTEXT_TEX,
    ],
    Content.FIGURES: [Content.FIGURES],
    Content.SUPPLEMENTS: [Content.SUPPLEMENTS],
}


def _get_unique_path(
    directory: epath.PathLike,
    filename: str,
) -> epath.Path:
  """Helper for getting a unique path to save to."""
  dest = epath.Path(directory) / filename
  stem = dest.stem
  suffix = dest.suffix
  i = 1
  while dest.exists():
    dest = epath.Path(directory) / f"{stem}_{i}{suffix}"
    i += 1
  return dest


class TargetPaper:
  """Class representing a paper to fetch."""

  def __init__(
      self,
      *,
      name_by: str,
      content_needed: Iterable[str] = ("fulltext_any",),
      pmcid: str | int | None = None,
      doi: str | None = None,
      pmid: str | int | None = None,
      arxiv: str | None = None,
      openalex: str | None = None,
      title: str | None = None,
  ):
    """Initializes a TargetPaper.

    Args:
      name_by: Which id to use to name the paper's directory. Must be one of
        "pmcid", "doi", "pmid", "arxiv", "openalex", or "title". The
        corresponding id must be provided.
      content_needed: The list of content types we need to fetch.
      pmcid: The PMC ID of the paper, if known.
      doi: The DOI of the paper, if known.
      pmid: The PubMed ID of the paper, if known.
      arxiv: The arXiv ID of the paper, if known.
      openalex: The OpenAlex ID of the paper, if known.
      title: The title of the paper, if known.
    """
    # Paper IDs
    self.pmcid = pmcid
    self.doi = doi
    self.pmid = pmid
    self.arxiv = arxiv
    self.openalex = openalex
    self.title = title

    if not all(c in Content for c in content_needed):
      raise ValueError(
          f"Unexpected content type in content_needed: {content_needed}. Valid "
          f"values are: {', '.join(list(Content))}"
      )

    # Get a sanitized directory name for this paper, for saving files.
    raw_id = getattr(self, name_by)
    if raw_id is None:
      raise ValueError(
          f"Paper cannot be named by {name_by}; that id is not populated."
      )
    self.dirname = re.sub(r"[^a-zA-Z0-9._-]", "_", raw_id)

    # Logs tracks what's already been tried.
    # Provides a summary for the LLM, and prevents us retrying failed requests.
    self.logs = collections.defaultdict(list)

    # Records information about content that's been successfully fetched.
    self.found = {
        c: {"source": None, "license": "unknown", "filenames": []}
        for c in content_needed
    }

    # Other metadata that may be populated later.
    # From OpenAlex / Unpaywall
    self.oa_status = None
    self.best_oa_location_license = "unknown"
    self.has_openalex_pdf = False
    self.has_openalex_xml = False
    # From any provider
    self.pdf_sources = []
    self.landing_page_sources = []

  # ----------------------------------------------------------------------------
  # Setters for the different ids, so standardization and validation is built in
  # ----------------------------------------------------------------------------

  @property
  def pmcid(self) -> str | None:
    return self._pmcid

  @property
  def pmid(self) -> str | None:
    return self._pmid

  @property
  def doi(self) -> str | None:
    return self._doi

  @property
  def arxiv(self) -> str | None:
    return self._arxiv

  @property
  def openalex(self) -> str | None:
    return self._openalex

  @property
  def title(self) -> str | None:
    return self._title

  @pmcid.setter
  def pmcid(self, value: str | int | None):
    if value is None:
      self._pmcid = None
      return
    pmcid_str = str(value).strip().rstrip("/")
    # Strip URL prefixes
    if m := re.match(
        r"(?i)^(?:https?://)?(?:www\.|europe)?(?:pmc\.ncbi\.nlm\.nih\.gov|ncbi\.nlm\.nih\.gov/pmc|e(?:urope)?pmc\.org)/articles?/(?:pmc/)?(.*)$",
        pmcid_str,
    ):
      pmcid_str = m.group(1).rstrip("/")
    # Standardize on PMC<number> format.
    if m := re.match(r"(?i)^(?:pmc(?:id)?:?\s*)?(?:pmc)?(\d+)$", pmcid_str):
      self._pmcid = f"PMC{m.group(1)}"
    else:
      raise ValueError(f"Invalid PMC ID: {value}")

  @pmid.setter
  def pmid(self, value: str | int | None):
    if value is None:
      self._pmid = None
      return
    pmid_str = str(value).strip().rstrip("/")
    # Strip URL prefixes
    if m := re.match(
        r"(?i)^(?:https?://)?(?:www\.)?(?:pubmed\.ncbi\.nlm\.nih\.gov|ncbi\.nlm\.nih\.gov/pubmed)/(.*)$",
        pmid_str,
    ):
      pmid_str = m.group(1).rstrip("/")
    # Standardize on number only format.
    if m := re.match(r"(?i)^(?:pmid:?\s*)?(\d+)$", pmid_str):
      self._pmid = m.group(1)
    else:
      raise ValueError(f"Invalid PMID: {value}")

  @doi.setter
  def doi(self, value: str | None):
    if value is None:
      self._doi = None
      return
    doi_str = str(value).strip().rstrip("/")
    # Strip prefixes.
    if m := re.match(r"(?i)^(?:https?://)?(?:dx\.)?doi\.org/(.*)$", doi_str):
      doi_str = m.group(1)
    if m := re.match(r"(?i)^doi:(.*)$", doi_str):
      doi_str = m.group(1)
    # Check for valid DOI format.
    if not doi_str.startswith("10."):
      raise ValueError(f"Invalid DOI: {value}")
    self._doi = doi_str

  @arxiv.setter
  def arxiv(self, value: str | None):
    if value is None:
      self._arxiv = None
      return
    arxiv_str = str(value).strip().rstrip("/")
    # Strip URL prefixes.
    if m := re.match(
        r"(?i)^(?:https?://)?(?:www\.|export\.)?arxiv\.org/(?:pdf/|abs/)?(.*?)(?:\.pdf)?$",
        arxiv_str,
    ):
      arxiv_str = m.group(1)
    # New-style ID: arXiv:YYMM.NNNNN or just YYMM.NNNNN (with optional vN)
    _new_style = r"^(?:arXiv:)?(\d{4}\.\d+)(?:v\d+)?$"
    # Old-style ID: category[.XX]/NNNNNNN (with optional vN)
    _old_style = r"^([a-z][a-z0-9-]+(?:\.[A-Z]{2})?/\d+)(?:v\d+)?$"
    if m := re.match(_new_style, arxiv_str):
      self._arxiv = m.group(1)
    elif m := re.match(_old_style, arxiv_str):
      self._arxiv = m.group(1)
    else:
      raise ValueError(f"Invalid arXiv ID: {value}")

  @openalex.setter
  def openalex(self, value: str | None):
    if value is None:
      self._openalex = None
      return
    openalex_str = str(value).strip().rstrip("/")
    # Strip URL prefixes.
    if m := re.match(
        r"(?i)^(?:https?://)?(?:www\.)?openalex\.org/(.*)$", openalex_str
    ):
      openalex_str = m.group(1)
    # Check for W<number> format.
    if m := re.match(r"(?i)^W(\d+)$", openalex_str):
      self._openalex = f"W{m.group(1)}"
    else:
      raise ValueError(f"Invalid OpenAlex ID: {value}")

  @title.setter
  def title(self, value: str | None):
    if value is None:
      self._title = None
      return
    self._title = str(value).strip()

  # ----------------------------------------------------------------------------
  # Methods for adding content we've found.
  # ----------------------------------------------------------------------------

  def add_fulltext_pdf(
      self,
      *,
      data: bytes,
      output_dir: epath.PathLike,
      source: str,
      license_str: str,
  ):
    """Add a fulltext PDF for this paper."""
    if not data.startswith(b"%PDF-") or len(data) < 1024:
      self.logs[source].append("Got non-PDF or corrupted PDF content")
      return
    out_path = epath.Path(output_dir) / self.dirname / "main.pdf"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(data)
    self.mark_found(
        content=Content.FULLTEXT_PDF,
        source=source,
        license_str=license_str,
        filenames=["main.pdf"],
    )

  def add_fulltext_txt(
      self,
      *,
      data: str,
      output_dir: epath.PathLike,
      source: str,
      license_str: str,
  ):
    """Add a fulltext .txt for this paper."""
    out_path = epath.Path(output_dir) / self.dirname / "main.txt"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(data)
    self.mark_found(
        content=Content.FULLTEXT_TXT,
        source=source,
        license_str=license_str,
        filenames=["main.txt"],
    )

  def add_fulltext_xml(
      self,
      *,
      data: str,
      output_dir: epath.PathLike,
      source: str,
      license_str: str,
  ):
    """Add a fulltext .xml for this paper."""
    out_path = epath.Path(output_dir) / self.dirname / "main.xml"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(data)
    self.mark_found(
        content=Content.FULLTEXT_XML,
        source=source,
        license_str=license_str,
        filenames=["main.xml"],
    )

  def add_fulltext_tex(
      self,
      *,
      data: bytes | str,
      output_dir: epath.PathLike,
      source: str,
      license_str: str,
  ):
    """Add a fulltext .tex for this paper."""
    out_path = epath.Path(output_dir) / self.dirname / "src"
    out_path.mkdir(parents=True, exist_ok=True)
    try:
      with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(path=out_path, filter="data")
      self.mark_found(
          content=Content.FULLTEXT_TEX,
          source=source,
          license_str=license_str,
          filenames=["src/"],
      )
    except tarfile.TarError as e:
      self.logs[source].append(f"TeX src not a tarfile: {e}")

  def add_abstract(
      self,
      *,
      data: str,
      output_dir: epath.PathLike,
      source: str,
      license_str: str,
  ):
    """Add an abstract for this paper."""
    out_path = epath.Path(output_dir) / self.dirname / "abstract.txt"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(data)
    self.mark_found(
        content=Content.ABSTRACT,
        source=source,
        license_str=license_str,
        filenames=["abstract.txt"],
    )

  def add_figures(
      self,
      *,
      data: Sequence[bytes],
      filenames: Sequence[str],
      output_dir: epath.PathLike,
      source: str,
      license_str: str,
  ):
    """Add a figure for this paper."""
    if not data:
      return
    if len(data) != len(filenames):
      raise ValueError(
          f"Length of figure data ({len(data)}) doesn't match number of"
          f" filenames ({len(filenames)})"
      )
    out_path = epath.Path(output_dir) / self.dirname
    out_path.mkdir(parents=True, exist_ok=True)
    final_filenames = []
    for d, f in zip(data, filenames):
      dest = _get_unique_path(out_path, f)
      dest.write_bytes(d)
      final_filenames.append(dest.name)
    self.mark_found(
        content=Content.FIGURES,
        source=source,
        license_str=license_str,
        filenames=final_filenames,
    )

  def add_supplements(
      self,
      *,
      data: Sequence[bytes | str],
      filenames: Sequence[str],
      output_dir: epath.PathLike,
      source: str,
      license_str: str,
  ):
    """Add supplements for this paper."""
    if not data:
      return
    if len(data) != len(filenames):
      raise ValueError(
          f"Number of supplement data ({len(data)}) does not match number of"
          f" filenames ({len(filenames)})"
      )
    out_path = epath.Path(output_dir) / self.dirname
    out_path.mkdir(parents=True, exist_ok=True)
    final_filenames = []
    for d, f in zip(data, filenames):
      dest = _get_unique_path(out_path, f)
      dest.write_bytes(d)
      final_filenames.append(dest.name)
    self.mark_found(
        content=Content.SUPPLEMENTS,
        source=source,
        license_str=license_str,
        filenames=final_filenames,
    )

  def need(self, content: Content) -> bool:
    """Checks if the given content type would be useful to download."""
    provided_content = PROVIDES[content]
    return any(
        c.value in self.found and self.found[c.value]["source"] is None
        for c in provided_content
    )

  def work_remaining(self) -> bool:
    """Checks if there's any content we still need to download."""
    return any(c["source"] is None for c in self.found.values())

  def mark_found(
      self,
      *,
      content: Content,
      source: str,
      license_str: str,
      filenames: Sequence[str],
  ):
    """Mark the given content type as done, and record metadata."""
    for c in PROVIDES[content]:
      if c.value in self.found and self.found[c.value]["source"] is None:
        self.found[c.value]["source"] = source
        self.found[c.value]["license"] = license_str
        self.found[c.value]["filenames"] = filenames

  def __str__(self) -> str:
    """Returns a single-line JSON string representation of the paper."""
    log_fields = [
        "pmcid",
        "doi",
        "pmid",
        "arxiv",
        "openalex",
        "title",
        "dirname",
        "oa_status",
        "found",
        "logs",
    ]
    return json.dumps(
        {k: getattr(self, k) for k in log_fields}, separators=(",", ":")
    )

  def __repr__(self) -> str:
    return self.__str__()
