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

"""Functions for interacting with the OpenAlex API."""

import asyncio
from collections.abc import Mapping, Sequence
import itertools
import json
import os
import re
from typing import Any, Final
import urllib.parse

import common
from etils import epath
import paper
import polite_http

# Per https://help.openalex.org/api/authentication/#rate-limits, there is no
# separate rate limit for the Content API. 100 QPS is the absolute max, with the
# real limiting factor being an individual's quota (refreshed daily).
OPENALEX_QPS: Final[int] = 10
OPENALEX_BATCH_SIZE: Final[int] = 50
OPENALEX_UNPAYWALL_METHOD: Final[str] = 'openalex_unpaywall_metadata'
OPENALEX_CONTENT_METHOD: Final[str] = 'openalex_content'
# Unpaywall has no max QPS. It has a daily quota of 100k requests, but doesn't
# return headers to indicate how much quota is left. Below is a conservative QPS
# that avoids hitting the daily limit within an 8 hour workday.
UNPAYWALL_QPS: Final[int] = 3


class OpenAlexClient:
  """Client for interacting with the OpenAlex and Unpaywall APIs.

  Primarily exists to encapsulate quota tracking.
  """

  def __init__(self):
    self.quota_exhausted = False
    self.api_client = polite_http.HttpClient(
        'https://api.openalex.org',
        qps=OPENALEX_QPS,
        referer=common.REFERER,
        max_retries=1,
        timeout=10,
    )
    self.content_client = polite_http.HttpClient(
        'https://content.openalex.org/',
        qps=OPENALEX_QPS,
        referer=common.REFERER,
        max_retries=1,
        timeout=30,
    )
    # Unpaywall is run by the same organization as OpenAlex, and is built on
    # identical data. Its daily limits are more generous, but its API is very
    # limited, so we only use it only as a fallback when quota is exhausted.
    self.unpaywall_client = polite_http.HttpClient(
        'https://api.unpaywall.org',
        qps=UNPAYWALL_QPS,
        referer=common.REFERER,
        max_retries=1,
        timeout=10,
    )
    self.env_params = {}
    if email := os.environ.get('USER_EMAIL'):
      self.env_params['mailto'] = email
    if api_key := os.environ.get('OPENALEX_API_KEY'):
      self.env_params['api_key'] = api_key

  def _update_quota_status(self, headers: Mapping[str, str]) -> None:
    """Sets quota_exhausted if both daily and prepaid credits are zero."""
    lower_headers = {k.lower(): v for k, v in headers.items()}
    remaining_str = lower_headers.get('x-ratelimit-remaining')
    # "onetime" refers to topup paid quota.
    onetime_str = lower_headers.get('x-ratelimit-onetime-remaining')
    if remaining_str is None and onetime_str is None:
      return
    try:
      remaining = int(remaining_str) if remaining_str is not None else 0
      onetime = int(onetime_str) if onetime_str is not None else 0
      if remaining <= 0 and onetime <= 0:
        self.quota_exhausted = True
        print('OpenAlex quota exhausted — skipping further requests.')
    except (ValueError, TypeError):
      pass

  def fetch(
      self, url: str, params: Mapping[str, Any] | None = None
  ) -> polite_http.HttpResponse:
    """Fetches url and checks headers to see whether quota is exhausted."""
    client = (
        self.content_client
        if url.endswith(('.pdf', '.grobid-xml'))
        else self.api_client
    )
    headers = None
    try:
      params = params or {}
      resp = client.fetch(
          f'{url}?{urllib.parse.urlencode({**params, **self.env_params})}'
      )
      headers = resp.headers
      return resp
    except Exception as e:
      raise e
    finally:
      if headers is not None:
        self._update_quota_status(headers)

  def fetch_unpaywall(
      self, url: str, params: Mapping[str, Any] | None = None
  ) -> polite_http.HttpResponse:
    """Fetches url via the Unpaywall API."""
    params = dict(params or {})
    params['email'] = self.env_params['mailto']
    return self.unpaywall_client.fetch(
        f'{url}?{urllib.parse.urlencode(params)}'
    )


def _extract_ids_from_work(work: Mapping[str, Any]) -> dict[str, str | None]:
  """Extracts normalized identifiers from a work record."""
  # We use a placeholder paper to take advantage of TargetPaper's validation and
  # normalization.
  placeholder = paper.TargetPaper(name_by='title', title='fake paper')

  def _try_set(attr: str, val: str | None) -> None:
    if not val or getattr(placeholder, attr) is not None:
      return
    try:
      setattr(placeholder, attr, val)
    except ValueError:
      pass

  ids_block = work.get('ids') or {}
  _try_set('openalex', work.get('id'))
  _try_set('doi', ids_block.get('doi'))
  _try_set('pmid', ids_block.get('pmid'))

  # Scan landing page urls for pmcid and arxiv ids, since these aren't
  # present as top-level ids.
  for loc in work.get('locations') or work.get('oa_locations') or []:
    landing = (
        loc.get('landing_page_url') or loc.get('url_for_landing_page') or ''
    )
    landing_lower = landing.lower()
    if any(s in landing_lower for s in ('europepmc', 'epmc', 'ncbi')):
      _try_set('pmcid', landing)
    if 'arxiv' in landing_lower:
      _try_set('arxiv', landing)

  return {
      'openalex': placeholder.openalex,
      'doi': placeholder.doi,
      'pmid': placeholder.pmid,
      'pmcid': placeholder.pmcid,
      'arxiv': placeholder.arxiv,
  }


def _reconstruct_abstract(
    inverted_index: Mapping[str, Sequence[int]],
) -> str:
  """Reconstructs a plain-text abstract from an OpenAlex inverted index."""
  words_by_pos = {}
  for word, positions in inverted_index.items():
    for pos in positions:
      words_by_pos[pos] = word
  return ' '.join(words_by_pos[pos] for pos in sorted(words_by_pos))


def _apply_work(
    p: paper.TargetPaper,
    work_ids: Mapping[str, str | None],
    work: Mapping[str, Any],
    output_dir: epath.PathLike,
) -> None:
  """Applies metadata from a work record to a TargetPaper."""
  for id_type in ('openalex', 'doi', 'pmid', 'pmcid', 'arxiv'):
    looked_up_id = work_ids.get(id_type)
    if looked_up_id is not None and getattr(p, id_type) is None:
      setattr(p, id_type, looked_up_id)
  if not p.title:
    p.title = work.get('title') or work.get('display_name')
  p.oa_status = (work.get('open_access') or work).get('oa_status')

  # Gather all locations referenced, distinguishing between direct
  # PDF links and landing pages. Prioritise open access locations and remove
  # duplicates.
  pdf_oa = []
  landing_page_oa = []
  pdf_other = []
  landing_page_other = []
  best = work.get('best_oa_location') or {}
  locations = work.get('locations') or work.get('oa_locations') or []
  seen = set()

  def _add_location(loc: Mapping[str, Any]) -> None:
    is_oa = loc.get('is_oa', False)
    pdf_link = loc.get('pdf_url') or loc.get('url_for_pdf')
    landing_link = loc.get('landing_page_url') or loc.get(
        'url_for_landing_page'
    )
    license_info = loc.get('license', 'unknown')
    if pdf_link and pdf_link not in seen:
      seen.add(pdf_link)
      if is_oa:
        pdf_oa.append((pdf_link, license_info))
      else:
        pdf_other.append((pdf_link, license_info))
    if (
        landing_link
        and landing_link not in seen
        and not any(
            s in urllib.parse.urlparse(landing_link).netloc.lower()
            for s in common.DISALLOWED_LANDING
        )
    ):
      seen.add(landing_link)
      if is_oa:
        landing_page_oa.append((landing_link, license_info))
      else:
        landing_page_other.append((landing_link, license_info))

  _add_location(best)
  p.best_oa_location_license = best.get('license') or 'unknown'
  for loc in locations:
    _add_location(loc)
  p.pdf_sources = pdf_oa + pdf_other
  p.landing_page_sources = landing_page_oa + landing_page_other

  p.has_openalex_pdf = (work.get('has_content') or {}).get('pdf', False)
  p.has_openalex_xml = (work.get('has_content') or {}).get('grobid_xml', False)

  # If we need an abstract, might as well grab it from the OpenAlex API
  # at the same time as looking up this metadata.
  if p.need(paper.Content.ABSTRACT):
    abstract = _reconstruct_abstract(work.get('abstract_inverted_index') or {})
    if abstract:
      p.add_abstract(
          data=abstract,
          output_dir=output_dir,
          source=OPENALEX_UNPAYWALL_METHOD,
          license_str=(
              'OpenAlex reports best open access location license:'
              f' {p.best_oa_location_license}'
          ),
      )


async def _works_lookup(
    *,
    papers: Sequence[paper.TargetPaper],
    paper_id: str,
    filter_field: str,
    output_dir: epath.PathLike,
    oa_client: OpenAlexClient,
) -> None:
  """Batches a list of papers and looks up works for each batch."""
  tasks = [
      asyncio.create_task(
          asyncio.to_thread(
              _works_lookup_batch,
              list(b),
              paper_id,
              filter_field,
              output_dir,
              oa_client,
          )
      )
      for b in itertools.batched(papers, OPENALEX_BATCH_SIZE)
  ]
  await common.gather_with_progress(tasks)


def _works_lookup_batch(
    papers: Sequence[paper.TargetPaper],
    paper_id: str,
    filter_field: str,
    output_dir: epath.PathLike,
    oa_client: OpenAlexClient,
) -> None:
  """Fetches works for one batch of papers and applies the metadata."""
  if oa_client.quota_exhausted:
    for p in papers:
      p.logs[OPENALEX_UNPAYWALL_METHOD].append('OpenAlex quota exhausted')
    return
  paper_by_id = {getattr(p, paper_id).lower(): p for p in papers}
  params = {
      'filter': (
          f'{filter_field}:{"|".join(getattr(p, paper_id) for p in papers)}'
      ),
      'select': (
          'id,ids,title,display_name,abstract_inverted_index,best_oa_location,locations,has_content,open_access'
      ),
      'per_page': OPENALEX_BATCH_SIZE,
  }
  results = []
  try:
    resp = oa_client.fetch('works', params=params)
    results = json.loads(resp.data.decode(resp.encoding)).get('results', [])
  except Exception as e:
    for p in papers:
      p.logs[OPENALEX_UNPAYWALL_METHOD].append(f'Openalex error {str(e)[:100]}')
    return
  found_papers = set()
  for work in results:
    work_ids = _extract_ids_from_work(work)
    p = paper_by_id.get((work_ids[paper_id] or '').lower())
    if p is None:
      continue
    found_papers.add(getattr(p, paper_id).lower())
    _apply_work(p, work_ids, work, output_dir)
    p.logs[OPENALEX_UNPAYWALL_METHOD].append('Completed')
  for p in papers:
    if getattr(p, paper_id).lower() not in found_papers:
      p.logs[OPENALEX_UNPAYWALL_METHOD].append('Not in OpenAlex works response')


def _works_lookup_from_title(
    p: paper.TargetPaper,
    output_dir: epath.PathLike,
    oa_client: OpenAlexClient,
) -> None:
  """Try to fetch metadata from OpenAlex using only the title."""
  if oa_client.quota_exhausted:
    p.logs[OPENALEX_UNPAYWALL_METHOD].append('OpenAlex quota exhausted')
    return
  title_no_wildcards = re.sub(r'[*?]', ' ', p.title).strip()
  params = {
      'search': title_no_wildcards,
      'select': (
          'id,ids,title,display_name,abstract_inverted_index,best_oa_location,locations,has_content,open_access'
      ),
      'per_page': 5,
  }
  try:
    resp = oa_client.fetch('works', params=params)
    data = json.loads(resp.data.decode(resp.encoding))
    results = data.get('results', [])
  except Exception as e:
    p.logs[OPENALEX_UNPAYWALL_METHOD].append(
        f'Title search error {str(e)[:100]}'
    )
    return
  for work in results:
    work_title = work.get('title') or work.get('display_name') or ''
    if re.sub(r'[^a-z0-9]', '', p.title.lower()) == re.sub(
        r'[^a-z0-9]', '', work_title.lower()
    ):
      work_ids = _extract_ids_from_work(work)
      _apply_work(p, work_ids, work, output_dir)
      p.logs[OPENALEX_UNPAYWALL_METHOD].append('Completed')
      return
  p.logs[OPENALEX_UNPAYWALL_METHOD].append('No OpenAlex match found for title')


def _unpaywall_lookup_by_doi(
    p: paper.TargetPaper,
    output_dir: epath.PathLike,
    oa_client: OpenAlexClient,
) -> None:
  """Fetches metadata for a DOI from Unpaywall; applies metadata to paper."""
  doi_encoded = urllib.parse.quote(p.doi, safe='')
  try:
    resp = oa_client.fetch_unpaywall(f'v2/{doi_encoded}')
    work = json.loads(resp.data.decode(resp.encoding))
    work_ids = _extract_ids_from_work(work)
    _apply_work(p, work_ids, work, output_dir)
    p.logs[OPENALEX_UNPAYWALL_METHOD].append('Completed')
  except Exception as e:
    p.logs[OPENALEX_UNPAYWALL_METHOD].append(f'Unpaywall error {str(e)[:100]}')


async def try_openalex_metadata(
    papers: Sequence[paper.TargetPaper],
    output_dir: epath.PathLike,
    oa_client: OpenAlexClient,
) -> None:
  """Fetch metadata from OpenAlex's works endpoint and update papers with it."""
  # Don't process papers where OpenAlex / Unpaywall has already been tried, or
  # where there's no content or oa_status left to fetch
  valid_targets = [
      p
      for p in papers
      if OPENALEX_UNPAYWALL_METHOD not in p.logs
      and (p.work_remaining() or p.oa_status is None)
  ]
  # Look up papers by their most reliable identifier.
  # IDs are less error-prone than DOIs, which are less ambiguous than titles.
  use_openalex = [p for p in valid_targets if p.openalex]
  use_pmid = [p for p in valid_targets if not p.openalex and p.pmid]
  use_doi = [
      p for p in valid_targets if not p.openalex and not p.pmid and p.doi
  ]
  use_title = [
      p
      for p in valid_targets
      if not p.openalex and not p.pmid and not p.doi and p.title
  ]
  print('Fetching metadata from OpenAlex, looking up by ID / DOI...')
  await _works_lookup(
      papers=use_openalex,
      paper_id='openalex',
      filter_field='openalex_id',
      output_dir=output_dir,
      oa_client=oa_client,
  )
  await _works_lookup(
      papers=use_pmid,
      paper_id='pmid',
      filter_field='ids.pmid',
      output_dir=output_dir,
      oa_client=oa_client,
  )
  await _works_lookup(
      papers=use_doi,
      paper_id='doi',
      filter_field='doi',
      output_dir=output_dir,
      oa_client=oa_client,
  )
  print('Fetching metadata from OpenAlex, looking up by title...')
  await common.gather_with_progress([
      asyncio.create_task(
          asyncio.to_thread(_works_lookup_from_title, p, output_dir, oa_client)
      )
      for p in use_title
  ])

  if oa_client.quota_exhausted:
    quota_warning = 'Out of OpenAlex quota.'
    if 'api_key' not in oa_client.env_params:
      quota_warning += ' Strongly consider getting an OpenAlex API key'
    print(quota_warning)
    if 'mailto' not in oa_client.env_params:
      print('Cannot fall back to Unpaywall. Consider setting USER_EMAIL.')
    else:
      unpaywall_doi = [
          p
          for p in valid_targets
          if p.doi and 'Completed' not in p.logs.get(OPENALEX_UNPAYWALL_METHOD)
      ]
      print('Fetching metadata from Unpaywall, looking up by DOI...')
      await common.gather_with_progress([
          asyncio.create_task(
              asyncio.to_thread(
                  _unpaywall_lookup_by_doi, p, output_dir, oa_client
              )
          )
          for p in unpaywall_doi
      ])


def _fetch_pdf_content(
    p: paper.TargetPaper,
    output_dir: epath.PathLike,
    oa_client: OpenAlexClient,
) -> None:
  """Try to fetch fulltext PDF content from OpenAlex."""
  if oa_client.quota_exhausted:
    p.logs[OPENALEX_CONTENT_METHOD].append('Openalex quota exhausted')
    return
  try:
    resp = oa_client.fetch(f'works/{p.openalex}.pdf')
    p.add_fulltext_pdf(
        data=resp.data,
        output_dir=output_dir,
        source=OPENALEX_CONTENT_METHOD,
        license_str=(
            'OpenAlex reports best open access location license:'
            f' {p.best_oa_location_license}'
        ),
    )
    p.logs[OPENALEX_CONTENT_METHOD].append('Complete')
  except Exception as e:
    p.logs[OPENALEX_CONTENT_METHOD].append(f'Openalex error {str(e)[:100]}')


def _fetch_xml_content(
    p: paper.TargetPaper,
    output_dir: epath.PathLike,
    oa_client: OpenAlexClient,
) -> None:
  """Try to fetch fulltext XML from OpenAlex."""
  if oa_client.quota_exhausted:
    p.logs[OPENALEX_CONTENT_METHOD].append('Openalex quota exhausted')
    return
  try:
    resp = oa_client.fetch(f'works/{p.openalex}.grobid-xml')
    p.add_fulltext_xml(
        data=resp.data.decode(resp.encoding),
        output_dir=output_dir,
        source=OPENALEX_CONTENT_METHOD,
        license_str=(
            'OpenAlex reports best open access location license:'
            f' {p.best_oa_location_license}'
        ),
    )
    p.logs[OPENALEX_CONTENT_METHOD].append('Complete')
  except Exception as e:
    p.logs[OPENALEX_CONTENT_METHOD].append(f'Openalex error {str(e)[:100]}')


async def try_openalex_content(
    papers: Sequence[paper.TargetPaper],
    output_dir: epath.PathLike,
    oa_client: OpenAlexClient,
) -> None:
  """Try to fetch fulltext content from OpenAlex."""
  valid_targets = [
      p
      for p in papers
      if OPENALEX_CONTENT_METHOD not in p.logs
      and (
          (p.has_openalex_pdf and p.need(paper.Content.FULLTEXT_PDF))
          or (p.has_openalex_xml and p.need(paper.Content.FULLTEXT_XML))
      )
  ]
  if 'api_key' not in oa_client.env_params:
    for p in valid_targets:
      p.logs[OPENALEX_CONTENT_METHOD].append('No OpenAlex API key')
    return
  get_pdf = [
      p
      for p in valid_targets
      if p.has_openalex_pdf and p.need(paper.Content.FULLTEXT_PDF)
  ]
  print('Fetching PDFs from OpenAlex Content API...')
  await common.gather_with_progress([
      asyncio.create_task(
          asyncio.to_thread(_fetch_pdf_content, p, output_dir, oa_client)
      )
      for p in get_pdf
  ])
  get_xml = [
      p
      for p in valid_targets
      if p.has_openalex_xml and p.need(paper.Content.FULLTEXT_XML)
  ]
  print('Fetching XML from OpenAlex Content API...')
  await common.gather_with_progress([
      asyncio.create_task(
          asyncio.to_thread(_fetch_xml_content, p, output_dir, oa_client)
      )
      for p in get_xml
  ])
