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

r"""Reference candidate lookup library for Crossref and OpenAlex.

Searches paper-type references against Crossref and OpenAlex using cascading
strategies (prefetch cache, DOI lookups, title searches, title+author searches,
bibliographic queries, and autocomplete typeahead), and packages retrieved
candidate records.
"""

# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "anyascii",
#     "jsonschema",
#     "polite-http>=0.1.4",
#     "python-dotenv",
# ]
# ///

from collections.abc import Mapping, Sequence
import concurrent.futures
import json
import logging
import os
import pathlib
import re
import threading
import time
from typing import Any
import urllib.parse

import env_utils
from polite_http import http_client
import text_utils
import verify_refs_utils as vru

CROSSREF_BASE_URL = 'https://api.crossref.org'
OPENALEX_BASE_URL = 'https://api.openalex.org'
READ_TIMEOUT = 30.0

# Crossref Metadata Plus authentication header name.
_PLUS_API_TOKEN_HEADER = 'Crossref-Plus-API-Token'

# Number of results to request from OpenAlex.
NUM_RESULTS = 25

# Number of results for title-based searches.
NUM_RESULTS_FOR_TITLE_SEARCH = 5

# Number of title words to use as prefix for autocomplete queries.
OPENALEX_AUTOCOMPLETE_PREFIX_WORDS = 8

# Maximum plausible autocomplete hits fetched per reference in Strategy 5.
MAX_AUTOCOMPLETE_CANDIDATES = 5

# OpenAlex rate limits: 10 req/s keyless; 30 req/s with a free API key
# (annual plans allow 50 req/s). Cap keyed requests at 25 QPS for headroom
# below the free-key ceiling.
OPENALEX_KEYED_QPS = 25.0
OPENALEX_PUBLIC_QPS = 10.0

logger = logging.getLogger(__name__)

CROSSREF_API_KEY: str | None = None
OPENALEX_API_KEY: str | None = None

_openalex_client: http_client.HttpClient | None = None
_openalex_client_key: str | None = None
_crossref_client: http_client.HttpClient | None = None
# The (CROSSREF_API_KEY, mailto) pair that `_crossref_client` was built with.
_crossref_client_config: tuple[str | None, str | None] | None = None
_client_lock = threading.Lock()


def get_openalex_client() -> http_client.HttpClient:
  """Returns a shared HttpClient for OpenAlex requests."""
  global _openalex_client, _openalex_client_key
  with _client_lock:
    if _openalex_client is None or _openalex_client_key != OPENALEX_API_KEY:
      qps = OPENALEX_KEYED_QPS if OPENALEX_API_KEY else OPENALEX_PUBLIC_QPS
      _openalex_client = http_client.HttpClient(
          OPENALEX_BASE_URL,
          qps=qps,
          timeout=READ_TIMEOUT,
      )
      _openalex_client_key = OPENALEX_API_KEY
    return _openalex_client


def get_crossref_client() -> http_client.HttpClient:
  """Returns a shared HttpClient for Crossref requests."""
  global _crossref_client, _crossref_client_config
  with _client_lock:
    mailto = env_utils.polite_mailto()
    config = (CROSSREF_API_KEY, mailto)
    if _crossref_client is None or _crossref_client_config != config:
      if CROSSREF_API_KEY:
        qps = 150.0  # Metadata Plus.
      elif mailto:
        qps = 10.0  # Polite pool.
      else:
        qps = 5.0  # Public pool.
      headers = {}
      if CROSSREF_API_KEY:
        headers[_PLUS_API_TOKEN_HEADER] = f'Bearer {CROSSREF_API_KEY}'
      _crossref_client = http_client.HttpClient(
          CROSSREF_BASE_URL,
          qps=qps,
          default_headers=headers if headers else None,
          timeout=READ_TIMEOUT,
      )
      _crossref_client_config = config
    return _crossref_client


def use_private_rate_limit_dir(output_dir: str) -> None:
  """Gives this audit its own polite_http lock folder, emptied at the start.

  polite_http stores a `time.monotonic()` value in each lock file. That clock
  restarts at boot, so a file left from before a reboot can make every request
  sleep for days. A folder used only by this audit can be reset safely, and it
  keeps other conversations out of it.

  Sets `POLITE_HTTP_LOCK_DIR` to `<output_dir>/.polite_http` for this process,
  even if it was set before. Step 2 of SKILL.md passes the same folder to
  paper-finder.

  Args:
    output_dir: The audit's output folder.
  """
  global _openalex_client, _crossref_client
  lock_dir = pathlib.Path(output_dir, '.polite_http').resolve()
  lock_dir.mkdir(parents=True, exist_ok=True)
  for path in lock_dir.glob('polite-http-*.lock'):
    try:
      # An empty file is a fresh start for polite_http. Emptying is less
      # likely than deleting to fail on Windows when another handle is open.
      path.write_bytes(b'')
    except OSError as e:
      logger.warning('Could not reset %s: %s', path, e)
  os.environ['POLITE_HTTP_LOCK_DIR'] = str(lock_dir)
  # Each client picks its lock file when it is created, so drop cached ones.
  with _client_lock:
    _openalex_client = None
    _crossref_client = None
  logger.info('Rate-limit lock folder: %s', lock_dir)


def _http_get_json(
    url: str,
    timeout: float = READ_TIMEOUT,
    max_retries: int = 3,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any] | None:
  """GET a URL via polite_http and return parsed JSON, or None on error.

  Args:
    url: An OpenAlex or Crossref URL.
    timeout: Read timeout in seconds.
    max_retries: Maximum number of retries on transient errors.
    extra_headers: Headers to add to the request.

  Returns:
    The parsed JSON, or None if the request or decoding failed.

  Raises:
    ValueError: If `url` is not an OpenAlex or Crossref URL.
  """
  domain = urllib.parse.urlparse(url).netloc or url
  # Outside the `try`, so the broad `except` below doesn't hide the error.
  if url.startswith(OPENALEX_BASE_URL):
    client = get_openalex_client()
  elif url.startswith(CROSSREF_BASE_URL):
    client = get_crossref_client()
  else:
    raise ValueError(f'Unsupported host: {url}')
  try:
    return client.fetch_json(
        url,
        headers=extra_headers,
        timeout=timeout,
        max_retries=max_retries,
    )
  except http_client.HttpError as e:
    logger.warning('HTTP error [%s]: %s', domain, e)
    return None
  except json.JSONDecodeError as e:
    logger.warning('JSON decode error [%s]: %s', domain, e)
    return None
  except Exception as e:
    logger.warning('Request error [%s]: %s', domain, e)
    return None


# ============================================================================
# Crossref API helpers
# ============================================================================
CROSSREF_SELECT_FIELDS = [
    'DOI',
    'title',
    'type',
    'published',
    'container-title',
    'author',
    'volume',
    'page',
    'URL',
]


def _crossref_headers() -> dict[str, str] | None:
  """Build extra headers for Crossref requests."""
  if CROSSREF_API_KEY:
    return {_PLUS_API_TOKEN_HEADER: f'Bearer {CROSSREF_API_KEY}'}
  return None


def _polite_pool_params() -> dict[str, str]:
  """Returns the polite-pool `mailto` param, or {} when no email is set."""
  mailto = env_utils.polite_mailto()
  return {'mailto': mailto} if mailto else {}


def _resolve_ref_doi(ref: dict[str, Any]) -> str:
  """Resolve a bare DOI from `ref['doi']` or fallback `ref['urls']`."""
  raw_doi = vru.clean_doi(str(ref.get('doi') or ''))
  if vru.BARE_DOI_PAT.match(raw_doi):
    return raw_doi
  raw_urls = ref.get('urls') or []
  if isinstance(raw_urls, str):
    raw_urls = [raw_urls]
  for url in raw_urls:
    if not url:
      continue
    cleaned = vru.clean_doi(str(url))
    if vru.BARE_DOI_PAT.match(cleaned):
      return cleaned
  for url in raw_urls:
    if not url:
      continue
    arxiv_id = vru.extract_arxiv_id(str(url))
    if arxiv_id and vru.NEW_ARXIV_BARE_PAT.fullmatch(arxiv_id):
      return f'10.48550/arXiv.{arxiv_id}'
  return raw_doi


def _quote_query_param(
    s: str | bytes, safe: str, encoding: str, errors: str
) -> str:
  return urllib.parse.quote(s, safe=safe, encoding=encoding, errors=errors)


def _encode_params(params: Mapping[str, str]) -> str:
  return urllib.parse.urlencode(params, quote_via=_quote_query_param)


def crossref_query_works(
    title: str, first_author: str | None = None, rows: int = 10
) -> list[dict[str, Any]]:
  """Query Crossref /works endpoint by title and optional first author."""
  params = {
      'query.title': title,
      'sort': 'relevance',
      'rows': str(rows),
      'select': ','.join(CROSSREF_SELECT_FIELDS),
      **_polite_pool_params(),
  }
  if first_author:
    params['query.author'] = first_author

  query_string = _encode_params(params)
  url = f'{CROSSREF_BASE_URL}/works?{query_string}'
  data = _http_get_json(url, extra_headers=_crossref_headers())
  if data:
    return data.get('message', {}).get('items', [])
  return []


def crossref_query_bibliographic(
    ref: dict[str, Any],
    first_author: str | None = None,
    rows: int = 5,
) -> list[dict[str, Any]]:
  """Query Crossref /works endpoint by bibliographic citation metadata."""
  parts = []
  authors = ref.get('authors') or []
  if authors:
    for author in authors:
      formatted = vru.to_match_format_extracted(author)
      surname = formatted.get('name', '').strip()
      atype = formatted.get('authortype', '').lower()
      if atype != 'et al.' and surname and surname.lower() != 'et al.':
        parts.append(surname)
  elif first_author:
    parts.append(first_author)
  for key in ('year', 'journal', 'volume', 'pages'):
    val = str(ref.get(key) or '').strip()
    if val:
      parts.append(val)
  bib_query = ' '.join(parts).strip()
  if not bib_query:
    return []

  params = {
      'query.bibliographic': bib_query,
      'sort': 'relevance',
      'rows': str(rows),
      'select': ','.join(CROSSREF_SELECT_FIELDS),
      **_polite_pool_params(),
  }
  first_surname = vru.get_first_author_surname(ref) or first_author
  if first_surname:
    params['query.author'] = first_surname

  query_string = _encode_params(params)
  url = f'{CROSSREF_BASE_URL}/works?{query_string}'
  data = _http_get_json(url, extra_headers=_crossref_headers())
  if data:
    return data.get('message', {}).get('items', [])
  return []


def crossref_get_by_doi(doi: str) -> dict[str, Any] | None:
  """Retrieve a single work from Crossref by DOI."""
  doi = vru.normalize_doi(doi)
  encoded_doi = urllib.parse.quote(doi, safe='')
  params = urllib.parse.urlencode(_polite_pool_params())
  url = f'{CROSSREF_BASE_URL}/works/{encoded_doi}'
  if params:
    url = f'{url}?{params}'
  data = _http_get_json(url, extra_headers=_crossref_headers())
  if data:
    return data.get('message', {})
  return None


# ============================================================================
# OpenAlex API helpers
# ============================================================================
OPENALEX_SELECT_FIELDS = (
    'id,doi,title,publication_year,authorships,'
    'cited_by_count,biblio,primary_location,best_oa_location'
)


def _openalex_auth_params() -> dict[str, str]:
  """Return auth params for OpenAlex API requests."""
  if OPENALEX_API_KEY:
    return {'api_key': OPENALEX_API_KEY}
  return _polite_pool_params()


def _parse_openalex_display_name(display_name: str) -> tuple[str, str]:
  """Parse an OpenAlex display_name into (firstname, surname)."""
  if ',' in display_name:
    parts = display_name.split(',', 1)
    return parts[1].strip(), parts[0].strip()
  parts = display_name.rsplit(' ', 1)
  if len(parts) == 2:
    return parts[0].strip(), parts[1].strip()
  return '', parts[0].strip() if parts else ''


def _sanitize_openalex_query(text: str) -> str:
  """Sanitize a search query for OpenAlex to avoid HTTP 400 errors."""
  return re.sub(r'[:\[\]{}()+!?"\\\/]', ' ', text).strip()


def _has_good_title_match(
    query_title: str, results: list[dict[str, Any]]
) -> bool:
  """Check if any result has a title that matches the query title."""
  for item in results:
    cand_title = item.get('title') or item.get('display_name') or ''
    if cand_title and vru.titles_match(query_title, cand_title)[0]:
      return True
  return False


def openalex_query_works(
    title: str, per_page: int = NUM_RESULTS
) -> list[dict[str, Any]]:
  """Search OpenAlex /works by title."""
  sanitized = _sanitize_openalex_query(title)
  params = {
      'search': sanitized,
      'per_page': str(per_page),
      'select': OPENALEX_SELECT_FIELDS,
      **_openalex_auth_params(),
  }
  query_string = _encode_params(params)
  url = f'{OPENALEX_BASE_URL}/works?{query_string}'
  data = _http_get_json(url)

  results = []
  if data:
    results = data.get('results', [])

  if not results or not _has_good_title_match(title, results):
    dehyphenated = vru.normalize_hyphens(title).replace('-', ' ')
    if dehyphenated != title:
      logger.debug('[OpenAlex Fallback] Trying: %s', dehyphenated)
      sanitized = _sanitize_openalex_query(dehyphenated)
      params['search'] = sanitized
      query_string = _encode_params(params)
      url = f'{OPENALEX_BASE_URL}/works?{query_string}'
      data = _http_get_json(url)
      if data:
        fallback_results = data.get('results', [])
        if _has_good_title_match(title, fallback_results) or not results:
          results = fallback_results
        elif fallback_results:
          # If neither query had a confident match, prioritize fallback
          # results while keeping unique original results as candidates.
          seen_ids = {r.get('id') for r in fallback_results if r.get('id')}
          combined = list(fallback_results)
          for r in results:
            if r.get('id') and r.get('id') not in seen_ids:
              combined.append(r)
          results = combined

  return results


def _query_openalex_autocomplete(query: str) -> list[dict[str, str]]:
  """Run a query against OpenAlex /autocomplete/works endpoint."""
  sanitized = _sanitize_openalex_query(query)
  if not sanitized:
    return []
  params = {'q': sanitized, **_openalex_auth_params()}
  query_string = _encode_params(params)
  url = f'{OPENALEX_BASE_URL}/autocomplete/works?{query_string}'
  data = _http_get_json(url)
  if not data:
    return []

  results = []
  for ac_result in data.get('results', []):
    openalex_url = ac_result.get('id', '')
    openalex_id = openalex_url.split('/')[-1]
    if openalex_id:
      results.append({
          'openalex_id': openalex_id,
          'hint': ac_result.get('hint', ''),
          'display_name': ac_result.get('display_name', ''),
      })
  return results


def openalex_autocomplete_works(
    title: str,
    max_prefix_words: int | None = None,
    sanitize_title: bool = False,
) -> list[dict[str, str]]:
  """Search OpenAlex using the /autocomplete/works endpoint."""
  if sanitize_title:
    sanitized = _sanitize_openalex_query(title)
  else:
    sanitized = title

  if not sanitized:
    return []

  if max_prefix_words is None:
    max_prefix_words = OPENALEX_AUTOCOMPLETE_PREFIX_WORDS

  words = sanitized.split()
  prefix = ' '.join(words[:max_prefix_words])

  results = _query_openalex_autocomplete(prefix)
  if not results and prefix != sanitized:
    logger.debug(
        '[OpenAlex Autocomplete Fallback] Trying raw full title: %s', sanitized
    )
    results = _query_openalex_autocomplete(sanitized)

  return results


def openalex_get_by_doi(doi: str) -> dict[str, Any] | None:
  """Retrieve a single work from OpenAlex by DOI."""
  doi = vru.normalize_doi(doi)
  doi_url = f'https://doi.org/{doi}'
  params = {
      'filter': f'doi:{doi_url}',
      'select': OPENALEX_SELECT_FIELDS,
      **_openalex_auth_params(),
  }
  query_string = _encode_params(params)
  url = f'{OPENALEX_BASE_URL}/works?{query_string}'
  data = _http_get_json(url)
  if data:
    results = data.get('results', [])
    return results[0] if results else None
  return None


def _batched(iterable, n):
  """Yield successive n-sized chunks from an iterable."""
  batch = []
  for item in iterable:
    batch.append(item)
    if len(batch) == n:
      yield batch
      batch = []
  if batch:
    yield batch


def openalex_batch_get_by_dois(
    dois: list[str],
) -> dict[str, dict[str, Any]]:
  """Fetch multiple works by DOI in batched API calls using OR filter."""
  results = {}
  for chunk in _batched(dois, 50):
    doi_filter = '|'.join(f'https://doi.org/{d}' for d in chunk)
    params = {
        'filter': f'doi:{doi_filter}',
        'per_page': '100',
        'select': OPENALEX_SELECT_FIELDS,
        **_openalex_auth_params(),
    }
    query_string = _encode_params(params)
    url = f'{OPENALEX_BASE_URL}/works?{query_string}'
    data = _http_get_json(url, max_retries=5)
    if data:
      for work in data.get('results', []):
        raw_doi = vru.normalize_doi(work.get('doi', ''))
        if raw_doi:
          results[raw_doi] = work
  return results


def openalex_batch_search_titles(
    titles: list[str], per_page: int = 200
) -> list[dict[str, Any]]:
  """Search for multiple titles via Boolean OR in batched API calls."""
  all_results = []
  max_search_len = 3200
  max_titles_per_chunk = 20

  chunks = []
  current_chunk = []
  current_len = 0

  for title in titles:
    sanitized = _sanitize_openalex_query(title)
    if not sanitized.strip():
      continue
    if len(sanitized) > 75:
      sanitized = sanitized[:75].rsplit(' ', 1)[0]
    term_len = len(sanitized) + 6
    if (
        current_len + term_len > max_search_len
        or len(current_chunk) >= max_titles_per_chunk
    ) and current_chunk:
      chunks.append(current_chunk)
      current_chunk = []
      current_len = 0
    current_chunk.append(sanitized)
    current_len += term_len

  if current_chunk:
    chunks.append(current_chunk)

  logger.info(
      'Batch title search: %d titles -> %d API calls',
      len(titles),
      len(chunks),
  )

  for i, chunk in enumerate(chunks):
    search_query = ' OR '.join(f'"{t}"' for t in chunk)
    params = {
        'search': search_query,
        'per_page': str(per_page),
        'select': OPENALEX_SELECT_FIELDS,
        **_openalex_auth_params(),
    }
    query_string = _encode_params(params)
    url = f'{OPENALEX_BASE_URL}/works?{query_string}'
    data = _http_get_json(url, max_retries=5)
    if data:
      batch_results = data.get('results', [])
      all_results.extend(batch_results)
      logger.info(
          'Chunk %d/%d: %d titles -> %d results',
          i + 1,
          len(chunks),
          len(chunk),
          len(batch_results),
      )

  return all_results


def build_prefetch_cache(
    all_refs: list[dict[str, Any]],
) -> dict[str, Any]:
  """Build a prefetch cache by batch-querying OpenAlex for all references."""
  logger.info('=== Building prefetch cache ===')

  dois = set()
  titles = set()
  for ref in all_refs:
    if not vru.is_paper_reference(ref):
      continue
    doi = _resolve_ref_doi(ref)
    if doi:
      norm_doi = vru.normalize_doi(doi)
      if norm_doi:
        dois.add(norm_doi)
    title = str(ref.get('title') or '').strip()
    if title:
      titles.add(title)

  logger.info('Unique DOIs: %d', len(dois))
  logger.info('Unique titles: %d', len(titles))

  doi_works = {}
  if dois:
    logger.info('Fetching %d DOIs...', len(dois))
    raw_doi_works = openalex_batch_get_by_dois(list(dois))
    for doi_key, work in raw_doi_works.items():
      doi_works[doi_key] = normalize_openalex_work(work)
    logger.info('DOI hits: %d/%d', len(doi_works), len(dois))

  title_works = {}
  if titles:
    logger.info('Searching %d titles...', len(titles))
    raw_works = openalex_batch_search_titles(list(titles))
    for work in raw_works:
      norm = normalize_openalex_work(work)
      key = vru.normalize_text(norm['title'])
      if not key:
        continue
      if key not in title_works:
        title_works[key] = []
      title_works[key].append(norm)
    logger.info('Unique title keys indexed: %d', len(title_works))

  logger.info('=== Prefetch complete ===')
  return {'doi_works': doi_works, 'title_works': title_works}


# ============================================================================
# Unified result normalization
# ============================================================================
def normalize_crossref_work(work: dict[str, Any]) -> dict[str, Any]:
  """Convert a Crossref work dict to a normalized comparison dict."""
  titles = work.get('title', [])
  title = titles[0] if titles else ''

  authors = []
  for a in work.get('author', []):
    authors.append({
        'firstname': a.get('given', ''),
        'surname': a.get('family', ''),
    })

  published = work.get('published', {})
  date_parts = published.get('date-parts', [])
  year = date_parts[0][0] if (date_parts and date_parts[0]) else None

  ct = work.get('container-title', [])
  journal = ct[0] if ct else ''

  doi = work.get('DOI', '') or ''
  url = work.get('URL') or work.get('url') or ''
  if not url and doi:
    url = f'https://doi.org/{doi}'
  arxiv_id = vru.extract_arxiv_id(doi) or vru.extract_arxiv_id(url)

  return {
      'source': 'crossref',
      'title': title,
      'authors': authors,
      'year': year,
      'journal': journal,
      'volume': work.get('volume', '') or '',
      'pages': work.get('page', '') or '',
      'doi': doi,
      'arxiv_id': arxiv_id,
      'cited_by': work.get('is-referenced-by-count', 0),
      'url': url,
  }


def normalize_openalex_work(work: dict[str, Any]) -> dict[str, Any]:
  """Convert an OpenAlex work dict to a normalized comparison dict."""
  authors = []
  for authorship in work.get('authorships', []):
    display_name = authorship.get('author', {}).get('display_name', '')
    firstname, surname = _parse_openalex_display_name(display_name)
    authors.append({'firstname': firstname, 'surname': surname})

  biblio = work.get('biblio', {}) or {}
  volume = biblio.get('volume', '') or ''
  first_page = biblio.get('first_page', '') or ''
  last_page = biblio.get('last_page', '') or ''
  if first_page and last_page and first_page != last_page:
    pages = f'{first_page}-{last_page}'
  elif first_page:
    pages = first_page
  else:
    pages = ''

  loc = work.get('primary_location', {}) or {}
  best_oa = work.get('best_oa_location', {}) or {}
  source = loc.get('source', {}) or {}
  journal = source.get('display_name', '') or ''

  doi = vru.normalize_doi(work.get('doi', '') or '')

  work_id = work.get('id') or work.get('openalex_id') or ''

  # TODO: Might not be reliable. URL can be gotten better
  # from work (landing_page_url, oa_url, ..)
  url = work.get('url', '') or ''
  if not url and work_id:
    url = (
        work_id
        if str(work_id).startswith('http')
        else f'https://openalex.org/{work_id}'
    )
  if not url and doi:
    url = f'https://doi.org/{doi}'

  arxiv_id = None
  for raw_val in (
      doi,
      loc.get('landing_page_url'),
      loc.get('pdf_url'),
      best_oa.get('landing_page_url'),
      best_oa.get('pdf_url'),
      url,
  ):
    arxiv_id = vru.extract_arxiv_id(raw_val)
    if arxiv_id:
      break

  return {
      'source': 'openalex',
      'id': work_id,
      'url': url,
      'title': work.get('title', '') or '',
      'authors': authors,
      'year': work.get('publication_year'),
      'journal': journal,
      'volume': volume,
      'pages': pages,
      'doi': doi,
      'arxiv_id': arxiv_id,
      'cited_by': work.get('cited_by_count', 0),
  }


# ============================================================================
# Candidate Lookup & Evidence Gathering
# ============================================================================
def is_confident_match(ref: dict[str, Any], work: dict[str, Any]) -> bool:
  """Determine whether a candidate work is a strong match for early search exit.

  A match is considered confident if:
    1. Both DOIs are non-empty and match exactly after normalization, OR
    2. The title fuzzy matches (within Levenshtein threshold) AND the first
       author's surname matches.

  Args:
    ref: Extracted reference dictionary.
    work: Normalized work candidate dictionary.

  Returns:
    True if candidate is confident enough to terminate cascading searches.
  """
  ref_doi = vru.normalize_doi(_resolve_ref_doi(ref))
  cand_doi = vru.normalize_doi(work.get('doi', ''))
  if ref_doi and cand_doi and ref_doi == cand_doi:
    return True

  ref_title = str(ref.get('title') or '').strip()
  cand_title = str(work.get('title') or '').strip()
  if ref_title and cand_title:
    matched, _, _ = vru.titles_match(ref_title, cand_title)
    if matched:
      ref_surname = vru.get_first_author_surname(ref)
      cand_authors = work.get('authors', [])
      cand_surname = cand_authors[0].get('surname', '') if cand_authors else ''
      if ref_surname and cand_surname:
        if vru.check_equality_str_only_letters_and_numbers(
            ref_surname, cand_surname
        ):
          return True
  return False


def _short_openalex_id(openalex_id: str | None) -> str:
  """Extracts a bare OpenAlex entity ID (e.g. 'W4387322976')."""
  cleaned = str(openalex_id or '').strip().rstrip('/')
  if '/' in cleaned:
    cleaned = cleaned.rsplit('/', 1)[-1]
  return cleaned


def openalex_get_work_by_id_no_search(
    openalex_id: str,
) -> dict[str, Any] | None:
  """Fetch a full OpenAlex work by its short ID (e.g. 'W4387322976').

  Note: this does not search for works, but instead looks up a known ID.

  Args:
    openalex_id: The short OpenAlex ID (or URL) of the work to fetch.

  Returns:
    The OpenAlex work dict, or None if the ID is not retrieved.
  """
  short_id = _short_openalex_id(openalex_id)
  if not short_id:
    return None
  encoded_id = urllib.parse.quote(short_id, safe='')
  params = {
      'select': OPENALEX_SELECT_FIELDS,
      **_openalex_auth_params(),
  }
  query_string = _encode_params(params)
  url = f'{OPENALEX_BASE_URL}/works/{encoded_id}?{query_string}'
  data = _http_get_json(url)
  if data:
    return data
  return None


def openalex_batch_get_by_ids(
    openalex_ids: Sequence[str],
) -> list[dict[str, Any]]:
  """Fetch multiple OpenAlex works by ID in batched API calls.

  Uses a singleton `/works/{id}` request when fetching one ID (free in OpenAlex
  credits) and `/works?filter=openalex_id:W1|W2|...` for multiple IDs to avoid
  N+1 HTTP calls.

  Args:
    openalex_ids: Sequence of short OpenAlex work IDs or OpenAlex URLs.

  Returns:
    List of retrieved OpenAlex work dicts.
  """
  unique_ids: list[str] = []
  seen: set[str] = set()
  for raw_id in openalex_ids:
    short_id = _short_openalex_id(raw_id).upper()
    if short_id and short_id not in seen:
      seen.add(short_id)
      unique_ids.append(short_id)
  if not unique_ids:
    return []
  if len(unique_ids) == 1:
    work = openalex_get_work_by_id_no_search(unique_ids[0])
    return [work] if work else []

  by_id: dict[str, dict[str, Any]] = {}
  extra: list[dict[str, Any]] = []
  for chunk in _batched(unique_ids, 50):
    id_filter = '|'.join(chunk)
    params = {
        'filter': f'openalex_id:{id_filter}',
        'per_page': str(len(chunk)),
        'select': OPENALEX_SELECT_FIELDS,
        **_openalex_auth_params(),
    }
    query_string = _encode_params(params)
    url = f'{OPENALEX_BASE_URL}/works?{query_string}'
    data = _http_get_json(url)
    if data:
      for work in data.get('results', []):
        work_id = _short_openalex_id(
            work.get('id') or work.get('openalex_id')
        ).upper()
        if work_id and work_id in seen:
          by_id.setdefault(work_id, work)
        else:
          extra.append(work)
  ordered = [by_id[uid] for uid in unique_ids if uid in by_id]
  ordered.extend(extra)
  return ordered


def _is_plausible_autocomplete_match(
    query_title: str, display_name: str
) -> bool:
  """Returns True if autocomplete `display_name` plausibly matches `query_title`."""
  if not query_title or not display_name:
    return False
  if vru.titles_match(query_title, display_name)[0]:
    return True
  q_list = vru.normalize_text(query_title).split()
  d_list = vru.normalize_text(display_name).split()
  if not q_list or not d_list:
    return False
  norm_q = ' '.join(q_list)
  norm_d = ' '.join(d_list)
  shorter, longer = (
      (norm_q, norm_d) if len(norm_q) <= len(norm_d) else (norm_d, norm_q)
  )
  if len(shorter) >= 12 and longer.startswith(shorter):
    return True
  q_tokens = set(q_list)
  d_tokens = set(d_list)
  min_tokens = min(len(q_tokens), len(d_tokens))
  overlap = len(q_tokens & d_tokens) / min_tokens
  jaccard = len(q_tokens & d_tokens) / len(q_tokens | d_tokens)
  return overlap >= 0.6 and jaccard >= 0.4


def lookup_single_reference(
    idx: int,
    ref: dict[str, Any],
    prefetch_cache: dict[str, Any] | None = None,
    exhaustive: bool = False,
) -> dict[str, Any]:
  """Search Crossref and OpenAlex to gather candidate works for a reference.

  For references without a title, performs lookup by DOI and falls back to
  Crossref bibliographic search when bibliographic metadata is present.

  Args:
    idx: 0-based reference index.
    ref: Parsed reference dictionary.
    prefetch_cache: In-memory prefetch cache from build_prefetch_cache.
    exhaustive: If True, executes all search strategies without early stopping.

  Returns:
    Dict containing ref_num, is_paper, extracted ref data, and list of
    retrieved candidates.
  """
  ref_num = idx + 1
  if not vru.is_paper_reference(ref):
    return {
        'ref_num': ref_num,
        'is_paper': False,
        'extracted': ref,
        'candidates': [],
    }

  title = str(ref.get('title') or '').strip()
  first_author = vru.get_first_author_name(ref)
  doi = _resolve_ref_doi(ref)

  candidates = []

  def _add_candidate(work: dict[str, Any], strategy: str, source: str) -> None:
    candidates.append({
        'candidate_id': len(candidates) + 1,
        'retrieval_strategy': strategy,
        'retrieval_source': source,
        'work': work,
    })

  # --- Strategy 0: Check Prefetch Cache ---
  if prefetch_cache:
    if doi:
      norm_doi = vru.normalize_doi(doi)
      if norm_doi and norm_doi in prefetch_cache['doi_works']:
        cached_work = prefetch_cache['doi_works'][norm_doi]
        _add_candidate(cached_work, 'doi_batch', 'openalex')
        if not exhaustive and is_confident_match(ref, cached_work):
          return {
              'ref_num': ref_num,
              'is_paper': True,
              'extracted': ref,
              'candidates': candidates,
          }

    if title:
      norm_title = vru.normalize_text(title)
      if norm_title and norm_title in prefetch_cache['title_works']:
        cached_works = prefetch_cache['title_works'][norm_title]
        for w in cached_works:
          _add_candidate(w, 'title_batch', 'openalex')
        if not exhaustive:
          for w in cached_works:
            if is_confident_match(ref, w):
              return {
                  'ref_num': ref_num,
                  'is_paper': True,
                  'extracted': ref,
                  'candidates': candidates,
              }

  # --- Strategy 1: OpenAlex DOI ---
  if doi:
    oa_work = openalex_get_by_doi(doi)
    if oa_work and oa_work.get('title'):
      norm = normalize_openalex_work(oa_work)
      _add_candidate(norm, 'doi', 'openalex')
      if not exhaustive and is_confident_match(ref, norm):
        return {
            'ref_num': ref_num,
            'is_paper': True,
            'extracted': ref,
            'candidates': candidates,
        }

  # --- Strategy 2: OpenAlex Title Search ---
  if title:
    oa_items = openalex_query_works(
        title, per_page=NUM_RESULTS_FOR_TITLE_SEARCH
    )
    confident_found = False
    for item in oa_items:
      norm = normalize_openalex_work(item)
      _add_candidate(norm, 'title', 'openalex')
      if is_confident_match(ref, norm):
        confident_found = True

    if not exhaustive and confident_found:
      return {
          'ref_num': ref_num,
          'is_paper': True,
          'extracted': ref,
          'candidates': candidates,
      }

  # --- Strategy 3: Crossref DOI ---
  if doi:
    cr_work = crossref_get_by_doi(doi)
    if cr_work and cr_work.get('title'):
      norm = normalize_crossref_work(cr_work)
      _add_candidate(norm, 'doi', 'crossref')
      if not exhaustive and is_confident_match(ref, norm):
        return {
            'ref_num': ref_num,
            'is_paper': True,
            'extracted': ref,
            'candidates': candidates,
        }

  # --- Strategy 4: Crossref Title + Author ---
  if title:
    cr_items = crossref_query_works(title, first_author=first_author, rows=5)
    confident_found = False
    for item in cr_items:
      norm = normalize_crossref_work(item)
      _add_candidate(norm, 'title_author', 'crossref')
      if is_confident_match(ref, norm):
        confident_found = True

    if not exhaustive and confident_found:
      return {
          'ref_num': ref_num,
          'is_paper': True,
          'extracted': ref,
          'candidates': candidates,
      }

  # --- Strategy 5: OpenAlex Autocomplete ---
  if title:
    ac_results = openalex_autocomplete_works(title)
    existing_oa_ids = {
        _short_openalex_id(c['work'].get('id'))
        for c in candidates
        if c.get('retrieval_source') == 'openalex'
    }
    existing_oa_ids.discard('')
    ac_ids: list[str] = []
    seen_ac_ids: set[str] = set()
    for ac in ac_results:
      oa_id = _short_openalex_id(ac.get('openalex_id'))
      if not oa_id or oa_id in existing_oa_ids or oa_id in seen_ac_ids:
        continue
      if not _is_plausible_autocomplete_match(
          title, ac.get('display_name', '')
      ):
        continue
      seen_ac_ids.add(oa_id)
      ac_ids.append(oa_id)
      if len(ac_ids) >= MAX_AUTOCOMPLETE_CANDIDATES:
        break
    for work in openalex_batch_get_by_ids(ac_ids):
      if work and work.get('title'):
        norm = normalize_openalex_work(work)
        _add_candidate(norm, 'autocomplete', 'openalex')

  # --- Strategy 6: Crossref Bibliographic Search (titleless fallback) ---
  if not title:
    year = str(ref.get('year') or '').strip()
    journal = str(ref.get('journal') or '').strip()
    volume = str(ref.get('volume') or '').strip()
    pages = str(ref.get('pages') or '').strip()
    if first_author and year and (journal or volume or pages):
      cr_items = crossref_query_bibliographic(
          ref, first_author=first_author, rows=5
      )
      for item in cr_items:
        norm = normalize_crossref_work(item)
        _add_candidate(norm, 'bibliographic', 'crossref')

  return {
      'ref_num': ref_num,
      'is_paper': True,
      'extracted': ref,
      'candidates': candidates,
  }


def generate_lookup_report(
    source_name: str,
    references: list[dict[str, Any]],
    lookup_results: list[dict[str, Any]],
) -> dict[str, Any]:
  """Package lookup results into the canonical lookup report JSON format."""
  doc_id = (
      text_utils.extract_stem(os.path.basename(source_name))
      if source_name
      else ''
  )

  paper_count = sum(1 for r in lookup_results if r.get('is_paper'))
  skipped_count = sum(1 for r in lookup_results if not r.get('is_paper'))
  with_cand_count = sum(
      1 for r in lookup_results if r.get('is_paper') and r.get('candidates')
  )
  no_cand_count = sum(
      1 for r in lookup_results if r.get('is_paper') and not r.get('candidates')
  )

  return {
      'doc_id': doc_id,
      'source_file': source_name,
      'lookup_timestamp': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
      'summary': {
          'total_references': len(references),
          'paper_references': paper_count,
          'skipped_references': skipped_count,
          'references_with_candidates': with_cand_count,
          'references_without_candidates': no_cand_count,
      },
      'references': lookup_results,
  }


def process_file(
    input_data: Mapping[str, Any],
    output_path: str | None = None,
    source_name: str = '',
    workers: int = 3,
    prefetch_cache: dict[str, Any] | None = None,
    exhaustive: bool = False,
) -> dict[str, Any] | None:
  """Process references in-memory mapping and return lookup results.

  Args:
    input_data: In-memory parsed references mapping.
    output_path: Optional path to write output lookup report JSON
      (*_lookup_report.json).
    source_name: Optional source file name or path for logging and report.
    workers: Parallel worker threads for searching individual references.
    prefetch_cache: In-memory prefetch cache from build_prefetch_cache.
    exhaustive: If True, executes all search strategies without early stopping.

  Returns:
    Dict containing canonical lookup report data, or None if no references
    found.
  """
  references = input_data.get('references', [])
  if not references:
    logger.info(
        'No references found%s.',
        f' in {os.path.basename(source_name)}' if source_name else '',
    )
    return None

  logger.info(
      'Searching %d references%s...',
      len(references),
      f' from {os.path.basename(source_name)}' if source_name else '',
  )

  results = []
  with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
    future_to_idx = {
        executor.submit(
            lookup_single_reference,
            idx,
            ref,
            prefetch_cache=prefetch_cache,
            exhaustive=exhaustive,
        ): idx
        for idx, ref in enumerate(references)
    }
    for future in concurrent.futures.as_completed(future_to_idx):
      res = future.result()
      results.append(res)
      idx = res['ref_num'] - 1
      title_short = references[idx].get('title', '')[:50]
      cand_count = len(res['candidates'])
      if not res.get('is_paper'):
        logger.info(
            '[%d/%d] [SKIPPED] %s',
            idx + 1,
            len(references),
            title_short or '(no title)',
        )
      else:
        logger.info(
            '[%d/%d] (%d candidate%s) %s',
            idx + 1,
            len(references),
            cand_count,
            's' if cand_count != 1 else '',
            title_short,
        )

  results.sort(key=lambda x: x['ref_num'])

  report_data = generate_lookup_report(source_name, references, results)
  if output_path:
    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
      json.dump(report_data, f, indent=2, ensure_ascii=False)
    logger.info('Lookup report saved to %s', output_path)
  return report_data


def configure_api_keys(
    openalex_key: str | None = None,
    crossref_key: str | None = None,
) -> None:
  """Sets OpenAlex and Crossref API keys and resets clients whose key changed."""
  global OPENALEX_API_KEY, CROSSREF_API_KEY
  global _openalex_client, _openalex_client_key
  global _crossref_client, _crossref_client_config

  oa_key = (
      (openalex_key or '').strip()
      or (os.environ.get('OPENALEX_API_KEY') or '').strip()
      or None
  )
  cr_key = (
      (crossref_key or '').strip()
      or (os.environ.get('CROSSREF_API_KEY') or '').strip()
      or None
  )

  with _client_lock:
    if oa_key != OPENALEX_API_KEY:
      OPENALEX_API_KEY = oa_key
      _openalex_client = None
      _openalex_client_key = None
    if cr_key != CROSSREF_API_KEY:
      CROSSREF_API_KEY = cr_key
      _crossref_client = None
      _crossref_client_config = None

  mailto = env_utils.polite_mailto()
  if OPENALEX_API_KEY:
    logger.info('Using OpenAlex API key.')
  elif mailto:
    logger.info('No OpenAlex API key set. Using keyless pool with mailto.')
  else:
    logger.info('No OpenAlex API key set. Using keyless pool.')

  if CROSSREF_API_KEY:
    logger.info('Using Crossref Metadata Plus API key.')
  elif mailto:
    logger.info('No Crossref API key set. Using polite pool.')
  else:
    logger.info('No Crossref API key or email set. Using public pool.')
