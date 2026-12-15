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

"""Functions for fetching papers from arXiv."""

import asyncio
from collections.abc import Sequence
import functools
import html.parser
import re
from typing import Final
import common
from etils import epath
from google.cloud import storage as gcs
import paper
import polite_http

ARXIV_EXPORT_QPS = 2.0
ARXIV_EXPORT_METHOD: Final[str] = "arxiv_export_domain"

ARXIV_GCP_METHOD: Final[str] = "arxiv_gcp"
# Endorsed source for full text PDFs in bulk, per
# https://info.arxiv.org/help/bulk_data.html.
# See also https://www.kaggle.com/datasets/Cornell-University/arxiv
GCS_BUCKET = "arxiv-dataset"


# The only arXiv API that provides license info is OAI-PMH, and it has no batch
# option, making it inefficient for routine use. Therefore we provide this
# blanket advice on licenses for arXiv papers.
BLANKET_LICENSE_ADVISORY = (
    "Most arXiv papers are distributed under"
    " http://arxiv.org/licenses/nonexclusive-distrib/1.0/. Use arXiv's OAI-PMH"
    " API to confirm."
)


@functools.cache
def _get_arxiv_export_client() -> polite_http.HttpClient:
  return polite_http.HttpClient(
      "https://export.arxiv.org",
      qps=ARXIV_EXPORT_QPS,
      referer=common.REFERER,
      max_retries=1,
      timeout=30,
  )


def _try_kaggle_dataset_sync(
    p: paper.TargetPaper, output_dir: epath.PathLike
) -> None:
  """Try to fetch a PDF from the "Kaggle" dataset on GCP."""
  # This is one of the recommended sources for bulk PDF downloads.
  arxiv_id = p.arxiv
  pdf_prefix = f"arxiv/arxiv/pdf/{arxiv_id}"
  # New-style ids: YYMM.NNNNN[vN]
  if re.match(r"^\d{4}\.", arxiv_id):
    yymm = arxiv_id[:4]
    pdf_prefix = f"arxiv/arxiv/pdf/{yymm}/{arxiv_id}"
  # Old-style ids: subject/YYMMNNN[vN]
  slash = arxiv_id.find("/")
  if slash != -1:
    category = arxiv_id[:slash]
    rest = arxiv_id[slash + 1 :]
    yymm = rest[:4]
    pdf_prefix = f"arxiv/{category}/pdf/{yymm}/{rest}"
  try:
    client = gcs.Client.create_anonymous_client()
    bucket = client.bucket(GCS_BUCKET)
    blobs = list(bucket.list_blobs(prefix=pdf_prefix))
    if blobs:
      # Blobs are named like '...v3.pdf'; sort by the integer version suffix.
      def _version(blob: gcs.Blob) -> int:
        m = re.search(r"v(\d+)\.pdf$", blob.name)
        return int(m.group(1)) if m else 0

      latest_blob = max(blobs, key=_version)
      p.add_fulltext_pdf(
          data=latest_blob.download_as_bytes(),
          output_dir=output_dir,
          source=ARXIV_GCP_METHOD,
          license_str=BLANKET_LICENSE_ADVISORY,
      )
      p.logs[ARXIV_GCP_METHOD].append("Completed")
    else:
      p.logs[ARXIV_GCP_METHOD].append("Not found in Kaggle dataset")
  except Exception as e:
    p.logs[ARXIV_GCP_METHOD].append(f"Error fetching PDF: {str(e)[:100]}")


async def _try_kaggle_dataset(
    papers: Sequence[paper.TargetPaper], output_dir: epath.PathLike
) -> None:
  """Try to fetch PDFs from the "Kaggle" dataset on GCP."""
  targets = [
      p
      for p in papers
      if p.arxiv
      and p.need(paper.Content.FULLTEXT_PDF)
      and ARXIV_GCP_METHOD not in p.logs
  ]
  tasks = [
      asyncio.create_task(
          asyncio.to_thread(_try_kaggle_dataset_sync, p, output_dir)
      )
      for p in targets
  ]
  await common.gather_with_progress(tasks)


class _AbstractHTMLParser(html.parser.HTMLParser):
  """Extracts inner text of elements with class containing 'abstract'."""

  def __init__(self):
    super().__init__()
    self._target_tag: str | None = None
    self.chunks: list[str] = []

  def handle_starttag(
      self, tag: str, attrs: list[tuple[str, str | None]]
  ) -> None:
    if not self._target_tag and "abstract" in (dict(attrs).get("class") or ""):
      self._target_tag = tag

  def handle_endtag(self, tag: str) -> None:
    if tag == self._target_tag:
      self._target_tag = None

  def handle_data(self, data: str) -> None:
    if self._target_tag:
      self.chunks.append(data)


def _try_arxiv_export_sync(
    p: paper.TargetPaper, output_dir: epath.PathLike
) -> None:
  """Try to fetch other content from the arXiv export domain."""
  if p.need(paper.Content.ABSTRACT):
    try:
      html_text = _get_arxiv_export_client().fetch_text(
          f"https://export.arxiv.org/abs/{p.arxiv}"
      )
      parser = _AbstractHTMLParser()
      parser.feed(html_text)
      abstract = (
          " ".join("".join(parser.chunks).split())
          .removeprefix("Abstract:")
          .strip()
      )
      if abstract:
        p.add_abstract(
            data=abstract,
            output_dir=output_dir,
            source=ARXIV_EXPORT_METHOD,
            license_str=BLANKET_LICENSE_ADVISORY,
        )
      else:
        p.logs[ARXIV_EXPORT_METHOD].append("No abstract found in HTML")
    except Exception as e:
      p.logs[ARXIV_EXPORT_METHOD].append(
          f"Error fetching abstract: {str(e)[:100]}"
      )

  if p.need(paper.Content.FULLTEXT_PDF):
    try:
      content = _get_arxiv_export_client().fetch_bytes(
          f"https://export.arxiv.org/pdf/{p.arxiv}.pdf"
      )
      p.add_fulltext_pdf(
          data=content,
          output_dir=output_dir,
          source=ARXIV_EXPORT_METHOD,
          license_str=BLANKET_LICENSE_ADVISORY,
      )
    except Exception as e:
      p.logs[ARXIV_EXPORT_METHOD].append(f"Error fetching PDF: {str(e)[:100]}")

  if p.need(paper.Content.FULLTEXT_TEX):
    try:
      content = _get_arxiv_export_client().fetch_bytes(
          f"https://export.arxiv.org/src/{p.arxiv}"
      )
      p.add_fulltext_tex(
          data=content,
          output_dir=output_dir,
          source=ARXIV_EXPORT_METHOD,
          license_str=BLANKET_LICENSE_ADVISORY,
      )
    except Exception as e:
      p.logs[ARXIV_EXPORT_METHOD].append(f"Error fetching src: {str(e)[:100]}")

  p.logs[ARXIV_EXPORT_METHOD].append("Completed")


async def _try_arxiv_export(
    papers: Sequence[paper.TargetPaper], output_dir: epath.PathLike
) -> None:
  """Try to fetch other content from the arXiv export domain."""
  targets = [
      p
      for p in papers
      if p.arxiv
      and (
          p.need(paper.Content.ABSTRACT)
          or p.need(paper.Content.FULLTEXT_PDF)
          or p.need(paper.Content.FULLTEXT_TEX)
      )
      and ARXIV_EXPORT_METHOD not in p.logs
  ]
  tasks = [
      asyncio.create_task(
          asyncio.to_thread(_try_arxiv_export_sync, p, output_dir)
      )
      for p in targets
  ]
  await common.gather_with_progress(tasks)


def _arxiv_id_from_doi(doi: str) -> str:
  """Extracts an arXiv ID from a 10.48550/arXiv.* DOI."""
  if not re.match(r"^10\.48550/arxiv\.", doi, re.IGNORECASE):
    raise ValueError(f"Not an arXiv DOI: {doi}")
  return doi.split(".", 2)[2]


async def try_arxiv(
    papers: Sequence[paper.TargetPaper],
    output_dir: epath.PathLike,
) -> Sequence[paper.TargetPaper]:
  """Try to fetch content from arXiv."""
  print("Expanding arXiv IDs...")
  for p in papers:
    # Construct DOIs from arXiv IDs. Facilitates lookups with APIs that use DOIs
    if p.arxiv and not p.doi:
      p.doi = f"10.48550/arXiv.{p.arxiv}"
    # Conversely, if the DOI is an arXiv DOI, grab the arXiv id from it.
    elif not p.arxiv and p.doi:
      try:
        p.arxiv = _arxiv_id_from_doi(p.doi)
      except ValueError:
        pass
  print("Trying arXiv 'Kaggle' dataset for PDFs...")
  await _try_kaggle_dataset(papers, output_dir)
  print("Trying arXiv export domain for other content...")
  await _try_arxiv_export(papers, output_dir)
  return papers
