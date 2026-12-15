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

"""Functions for fetching content from PubMed Central.

Uses 3 APIs:
- NCBI ID conversion, to interconvert PMIDs/PMC ids and find associated DOIs.
- NCBI Eutils (efetch), for efficient abstract fetching.
- PMC S3 bucket, for fetching all other PMC open access content.
"""

import asyncio
from collections.abc import Sequence
import datetime
import functools
import itertools
import os
import pathlib
import re
from typing import Final
import urllib.parse
import xml.etree.ElementTree as ET
import common
from etils import epath
import paper
import polite_http

NCBI_POLITE_QPS = 10
NCBI_DEFAULT_QPS = 3
AWS_DEFAULT_QPS = 50

ID_CONV_METHOD: Final[str] = "pmc_idconv"
ID_CONV_BATCH_SIZE = 200
EFETCH_METHOD: Final[str] = "pmc_efetch"
EFETCH_BATCH_SIZE = 100
S3_METHOD: Final[str] = "pmc_s3"

_MAIN_FIGURE_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"""
    ^.*              # Any path or article prefix; match is grounded at the end
    (?:
        figure[-_]?  # Full "figure" prefix, such as figure-1.jpg
      | fig[-_]?     # Abbreviated "fig" prefix, such as fig1.png
      | f            # Figure code, such as mp201669f1.jpg
      | g            # Graphic code, such as pone.0116481.g001.tif
      | i            # Inline image code, such as mp201669i1.jpg
    )
    \d+[a-z]?        # Item number and optional subfigure letter, such as 2a
    \.
    (?:jpg|jpeg|png|gif|tif|tiff)$
    """,
    re.IGNORECASE | re.VERBOSE,
)
_SUPPLEMENT_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"""
    ^.*                  # Any path or article prefix; grounded at the end
    (?:
        supplement[-_]?  # Full prefix, such as NIHMS845776-supplement-1.docx
      | supp[-_]?        # Abbreviated prefix, such as supp1.pdf
      | s                # Supplement code, such as pone.0116481.s001.docx
      | t                # Table code, such as pone.0116481.t001.jpg
      | x                # Extra file code, such as mp201669x1.docx
    )
    \d+[a-z]?            # Item number and optional sub-item letter
    \.
    \w+$
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _is_main_figure(*, s3_key: str) -> bool:
  """Returns whether a PMC S3 object key represents a main article figure."""
  return bool(_MAIN_FIGURE_PATTERN.search(s3_key))


def _is_supplement(*, s3_key: str) -> bool:
  """Returns whether a PMC S3 object key represents a supplementary file."""
  return bool(_SUPPLEMENT_PATTERN.search(s3_key))


@functools.cache
def _get_pmc_client() -> polite_http.HttpClient:
  return polite_http.HttpClient(
      "https://pmc.ncbi.nlm.nih.gov",
      qps=NCBI_POLITE_QPS
      if os.environ.get("NCBI_API_KEY")
      else NCBI_DEFAULT_QPS,
      referer=common.REFERER,
      max_retries=1,
      timeout=10,
  )


@functools.cache
def _get_eutils_client() -> polite_http.HttpClient:
  return polite_http.HttpClient(
      "https://eutils.ncbi.nlm.nih.gov",
      qps=NCBI_POLITE_QPS
      if os.environ.get("NCBI_API_KEY")
      else NCBI_DEFAULT_QPS,
      referer=common.REFERER,
      max_retries=1,
      timeout=10,
  )


@functools.cache
def _get_pmc_s3_client() -> polite_http.HttpClient:
  return polite_http.HttpClient(
      "https://pmc-oa-opendata.s3.amazonaws.com",
      qps=AWS_DEFAULT_QPS,
      referer=common.REFERER,
      max_retries=1,
      timeout=30,
  )


def _ncbi_params() -> dict[str, str]:
  """Returns the NCBI tool, email and api_key params set in the environment."""
  params = {"tool": "get_papers"}
  if email := os.environ.get("USER_EMAIL"):
    params["email"] = email
  if api_key := os.environ.get("NCBI_API_KEY"):
    params["api_key"] = api_key
  return params


def _expand_ids_batch(papers: Sequence[paper.TargetPaper], idtype: str) -> None:
  """Tries to expand IDs for a batch of papers."""
  try:
    paper_by_id = {str(getattr(p, idtype)): p for p in papers}
    params = {
        "ids": ",".join(paper_by_id.keys()),
        "format": "json",
        "idtype": idtype,
    }
    params.update(_ncbi_params())
    url = "tools/idconv/api/v1/articles/?" + urllib.parse.urlencode(params)
    response = _get_pmc_client().fetch_json(url)
    for record in response.get("records", []):
      r_id = record.get(idtype)
      if r_id is None or str(r_id) not in paper_by_id:
        continue
      p = paper_by_id[str(r_id)]
      if record.get("status") == "error":
        p.logs[ID_CONV_METHOD].append(f"Error: {record.get('errmsg', '')}")
        continue
      for key in ("pmid", "pmcid", "doi"):
        if record.get(key) is not None and getattr(p, key) is None:
          setattr(p, key, record[key])
      p.logs[ID_CONV_METHOD].append("Completed")
  except Exception as e:
    for p in papers:
      p.logs[ID_CONV_METHOD].append(f"Error {str(e)[:100]}")


async def _expand_ids(papers: Sequence[paper.TargetPaper]) -> None:
  """Tries to find extra IDs for papers missing a PMID / PMCID / DOI."""
  valid_targets = [
      p
      for p in papers
      if (p.pmcid or p.pmid)
      and not (p.pmid and p.pmcid and p.doi)
      and ID_CONV_METHOD not in p.logs
  ]
  pmid_targets = [p for p in valid_targets if p.pmid]
  pmcid_targets = [p for p in valid_targets if p.pmcid and not p.pmid]

  tasks = []
  for id_type, targets in [("pmid", pmid_targets), ("pmcid", pmcid_targets)]:
    for batch in itertools.batched(targets, ID_CONV_BATCH_SIZE):
      tasks.append(
          asyncio.create_task(
              asyncio.to_thread(_expand_ids_batch, list(batch), id_type)
          )
      )
  await common.gather_with_progress(tasks)


def _extract_abstract_from_article(article: ET.Element) -> str | None:
  """Extracts abstract text from a JATS XML <article> element."""
  abstract_elems = article.findall(".//front/article-meta/abstract")
  if not abstract_elems:
    return None

  main_abstract = abstract_elems[0]
  # Ensure main abstract is preferred over graphical / key-points abstracts
  for elem in abstract_elems:
    abstract_type = elem.get("abstract-type", "").lower()
    if abstract_type in ("", "executive-summary", "summary"):
      main_abstract = elem
      break

  # If there are structured sub-sections, build abstract text from them.
  secs = main_abstract.findall("./sec") or main_abstract.findall(".//sec")
  if secs:
    sections = []
    for sec in secs:
      title_elem = sec.find("title")
      title = (
          "".join(title_elem.itertext()).strip()
          if title_elem is not None
          else ""
      )
      p_texts = [
          " ".join("".join(p.itertext()).split()) for p in sec.findall(".//p")
      ]
      body = "\n".join(p for p in p_texts if p)
      if title and body:
        sections.append(f"{title}: {body}")
      elif body:
        sections.append(body)
      elif title:
        sections.append(title)
    if sections:
      return "\n\n".join(sections)

  # If paragraph tags exist, use them.
  paragraphs = main_abstract.findall(".//p")
  if paragraphs:
    parts = [" ".join("".join(p.itertext()).split()) for p in paragraphs]
    parts = [p for p in parts if p]
    if parts:
      return "\n\n".join(parts)

  # Otherwise fallback to itertext over abstract
  text = " ".join("".join(main_abstract.itertext()).split())
  return text or None


def _extract_license_from_article(article: ET.Element) -> str | None:
  """Extracts all currently applicable licenses from abstract permissions."""
  licenses = []
  today = datetime.date.today()
  for elem in article.findall(".//front/article-meta/permissions//*"):
    if elem.tag.endswith("license_ref") and (uri := (elem.text or "").strip()):
      start_date = elem.get("start_date", "").strip()
      try:
        if start_date and datetime.date.fromisoformat(start_date[:10]) > today:
          continue
      except ValueError:
        pass
      licenses.append(uri)

  # If the newer license_ref tags aren't present, fall back to license tags.
  if not licenses:
    for lic in article.findall(".//front/article-meta/permissions//license"):
      for el in lic.iter():
        for k, v in el.attrib.items():
          if k.endswith("href") and (uri := v.strip()):
            licenses.append(uri)

  # Fall back to license_p contents if all other methods fail.
  if not licenses:
    for elem in article.findall(".//front/article-meta/permissions//*"):
      if elem.tag.endswith(("license-p", "license_p")):
        text = " ".join("".join(elem.itertext()).split())
        if text:
          licenses.append(text)

  return "; ".join(dict.fromkeys(licenses)) if licenses else None


def _fetch_abstracts_batch(
    papers: Sequence[paper.TargetPaper],
    output_dir: epath.PathLike,
) -> None:
  """Fetches abstracts for a batch of papers using the EUtils efetch API."""
  if not papers:
    return
  paper_by_pmcid = {p.pmcid: p for p in papers}

  params = {
      "db": "pmc",
      "id": ",".join(paper_by_pmcid.keys()),
      "retmode": "xml",
  }
  params.update(_ncbi_params())

  url = "entrez/eutils/efetch.fcgi?" + urllib.parse.urlencode(params)

  xml_text = ""
  try:
    xml_text = _get_eutils_client().fetch_text(url)
  except Exception as e:
    for p in papers:
      p.logs[EFETCH_METHOD].append(f"Error {str(e)[:100]}")
    return

  root = ET.fromstring(xml_text)
  for err in root.findall(".//error"):
    err_id = (err.get("id") or "").strip()
    p = paper_by_pmcid.get(f"PMC{err_id}")
    if p:
      p.logs[EFETCH_METHOD].append("Likely invalid PMC id")

  for article in root.findall(".//article"):
    a_pmcid = ""
    for aid in article.findall(".//front/article-meta/article-id"):
      pub_id_type = aid.get("pub-id-type", "").lower()
      if pub_id_type in ("pmcid", "pmc", "pmcaid"):
        val = (aid.text or "").strip()
        if m := re.match(r"(?i)^(?:pmc)?(\d+)$", val):
          a_pmcid = f"PMC{m.group(1)}"
          break
    if a_pmcid not in paper_by_pmcid:
      continue
    p = paper_by_pmcid[a_pmcid]
    abstract = _extract_abstract_from_article(article)
    license_info = _extract_license_from_article(article) or "unknown"
    if abstract:
      p.add_abstract(
          data=abstract,
          output_dir=output_dir,
          source=EFETCH_METHOD,
          license_str=license_info,
      )
      p.logs[EFETCH_METHOD].append("Completed")
    else:
      p.logs[EFETCH_METHOD].append("No abstract in XML")


async def _try_efetch_api(
    papers: Sequence[paper.TargetPaper], output_dir: epath.PathLike
) -> None:
  """Try to fetch abstracts via the efetch API."""
  targets = [
      p
      for p in papers
      if p.pmcid
      and p.need(paper.Content.ABSTRACT)
      and EFETCH_METHOD not in p.logs
  ]
  tasks = [
      asyncio.create_task(
          asyncio.to_thread(_fetch_abstracts_batch, list(b), output_dir)
      )
      for b in itertools.batched(targets, EFETCH_BATCH_SIZE)
  ]
  await common.gather_with_progress(tasks)


def _get_content_from_s3_sync(
    p: paper.TargetPaper, output_dir: epath.PathLike
) -> None:
  """Try to fetch paper content from S3."""
  url = f"/?prefix={p.pmcid}."
  try:
    root = ET.fromstring(_get_pmc_s3_client().fetch_text(url))
  except Exception as e:
    p.logs[S3_METHOD].append(f"Error in prefix lookup {str(e)[:100]}")
    return

  ns = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
  available_files = []
  for item in root.findall("s3:Contents", ns):
    key_node = item.find("s3:Key", ns)
    if key_node is not None and key_node.text:
      available_files.append(key_node.text)
  if not available_files:
    p.logs[S3_METHOD].append("Not in Open Access subset, no files")
    return

  version_pattern = re.compile(rf"^{p.pmcid}\.(\d+)")
  versions = {
      int(m.group(1))
      for f in available_files
      if (m := version_pattern.match(f))
  }
  if not versions:
    p.logs[S3_METHOD].append("No versioned files in S3 listing")
    return
  version_prefix = f"{p.pmcid}.{max(versions)}"
  available_files = [
      f for f in available_files if f.startswith(version_prefix + "/")
  ]

  license_info = "unknown"
  metadata_json = f"{version_prefix}/{version_prefix}.json"
  if metadata_json in available_files:
    try:
      metadata = _get_pmc_s3_client().fetch_json(metadata_json)
      license_info = metadata.get("license_code", "unknown")
    except Exception:
      pass
  if license_info == "unknown":
    p.logs[S3_METHOD].append("Unexpectedly missing metadata file")
    return

  if p.need(paper.Content.FULLTEXT_PDF):
    pdf_file = f"{version_prefix}/{version_prefix}.pdf"
    if pdf_file not in available_files:
      p.logs[S3_METHOD].append("PDF not in S3")
    else:
      try:
        content = _get_pmc_s3_client().fetch_bytes(pdf_file)
        p.add_fulltext_pdf(
            data=content,
            output_dir=output_dir,
            source=S3_METHOD,
            license_str=license_info,
        )
      except Exception as e:
        p.logs[S3_METHOD].append(f"Error fetching PDF: {str(e)[:100]}")

  if p.need(paper.Content.FULLTEXT_XML):
    xml_file = f"{version_prefix}/{version_prefix}.xml"
    if xml_file not in available_files:
      p.logs[S3_METHOD].append("XML not in S3")
    else:
      try:
        content = _get_pmc_s3_client().fetch_text(xml_file)
        p.add_fulltext_xml(
            data=content,
            output_dir=output_dir,
            source=S3_METHOD,
            license_str=license_info,
        )
      except Exception as e:
        p.logs[S3_METHOD].append(f"Error fetching XML: {str(e)[:100]}")

  if p.need(paper.Content.FULLTEXT_TXT):
    txt_file = f"{version_prefix}/{version_prefix}.txt"
    if txt_file not in available_files:
      p.logs[S3_METHOD].append("TXT not in S3")
    else:
      try:
        content = _get_pmc_s3_client().fetch_text(txt_file)
        p.add_fulltext_txt(
            data=content,
            output_dir=output_dir,
            source=S3_METHOD,
            license_str=license_info,
        )
      except Exception as e:
        p.logs[S3_METHOD].append(f"Error fetching txt: {str(e)[:100]}")

  if p.need(paper.Content.FIGURES):
    main_figures = [f for f in available_files if _is_main_figure(s3_key=f)]
    if not main_figures:
      p.logs[S3_METHOD].append("No figures in S3")
    else:
      content = []
      filenames = []
      for f in main_figures:
        try:
          content.append(_get_pmc_s3_client().fetch_bytes(f))
          filenames.append(pathlib.Path(f).name)
        except Exception as e:
          p.logs[S3_METHOD].append(f"Error fetching figures: {str(e)[:100]}")
      p.add_figures(
          data=content,
          filenames=filenames,
          output_dir=output_dir,
          source=S3_METHOD,
          license_str=license_info,
      )

  if p.need(paper.Content.SUPPLEMENTS):
    supplements = [f for f in available_files if _is_supplement(s3_key=f)]
    if not supplements:
      p.logs[S3_METHOD].append("No supplements in S3")
    else:
      content = []
      filenames = []
      for f in supplements:
        try:
          content.append(_get_pmc_s3_client().fetch_bytes(f))
          filenames.append(pathlib.Path(f).name)
        except Exception as e:
          p.logs[S3_METHOD].append(
              f"Error fetching supplements: {str(e)[:100]}"
          )
      p.add_supplements(
          data=content,
          filenames=filenames,
          output_dir=output_dir,
          source=S3_METHOD,
          license_str=license_info,
      )

  p.logs[S3_METHOD].append("Completed")


async def _try_s3(
    papers: Sequence[paper.TargetPaper], output_dir: epath.PathLike
) -> None:
  """Try to fetch paper content from S3."""
  valid_targets = [p for p in papers if p.pmcid and S3_METHOD not in p.logs]
  tasks = [
      asyncio.create_task(
          asyncio.to_thread(_get_content_from_s3_sync, p, output_dir)
      )
      for p in valid_targets
  ]
  await common.gather_with_progress(tasks)


async def try_pmc(
    papers: Sequence[paper.TargetPaper], output_dir: epath.PathLike
) -> Sequence[paper.TargetPaper]:
  """Entrypoint: try to fetch content from PMC."""
  print("Expanding PMC / PubMed IDs...")
  await _expand_ids(papers)
  print("Trying efetch API for abstracts requested...")
  await _try_efetch_api(papers, output_dir)
  print("Trying PMC S3 for other content...")
  await _try_s3(papers, output_dir)
  return papers
