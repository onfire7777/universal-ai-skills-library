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

"""Functions for fetching content from publisher / repository links."""

import asyncio
from collections.abc import Sequence
import functools
import html.parser
import json
import pathlib
import urllib.parse
import urllib.request

import common
from etils import epath
import paper
import polite_http


LANDING_PAGE_PARSING_PROMPT = """Here is some content from a publisher /
repository landing page:
{links}

Extract any onward links that point to:
- The PDF of the article
- Supplementary materials for the article
- Figures for the article

Return these in JSON format as follows:
{{"pdf_links": [], "supplementary_links": [], "figure_links": []}}
If there are no links of a given type, return an empty list.
Return only valid JSON starting with {{. No reasoning, no code fences.
"""


# In practice, landing pages may be DOIs / other persistant identifiers. We
# should use a higher QPS on the resolver domains; they can handle it, and
# otherwise all requests requiring e.g. DOI resolution will proceed at 1 QPS.
ID_RESOLVER_HOSTS = frozenset({
    "doi.org",
    "dx.doi.org",
    "hdl.handle.net",
})
ID_RESOLVER_QPS = 3


# For landing pages (as opposed to APIs/PDF links), redirects are fairly common.
# Below is a suggested way to handle rate limiting in such cases, by waiting to
# acquire the polite_http lock on each hop to a new domain.
# Note: this handler is a no-op if no redirects occur.
class _PoliteRedirectHandler(urllib.request.HTTPRedirectHandler):
  """Waits on the destination's rate limiter before following a redirect."""

  def redirect_request(self, req, fp, code, msg, headers, newurl):
    if (
        urllib.parse.urlparse(newurl).hostname
        != urllib.parse.urlparse(req.full_url).hostname
    ):
      _get_client(newurl).wait()
    return super().redirect_request(req, fp, code, msg, headers, newurl)


@functools.cache
def _get_polite_client(scheme: str, hostname: str) -> polite_http.HttpClient:
  urllib.request.install_opener(
      urllib.request.build_opener(_PoliteRedirectHandler)
  )
  qps = ID_RESOLVER_QPS if hostname in ID_RESOLVER_HOSTS else 1
  return polite_http.HttpClient(
      f"{scheme}://{hostname}",
      qps=qps,
      referer=common.REFERER,
      max_retries=1,
      timeout=30,
  )


def _get_client(url: str) -> polite_http.HttpClient:
  """Get a polite HTTP client for a specific hostname."""
  parsed = urllib.parse.urlparse(url)
  hostname = parsed.hostname or parsed.path
  if not hostname:
    raise ValueError(f"Could not get hostname for URL: {url}")
  hostname = hostname.lower()
  scheme = (parsed.scheme or "https").lower()
  return _get_polite_client(scheme, hostname)


def _get_pdf_from_publisher_sync(
    p: paper.TargetPaper, output_dir: epath.PathLike
) -> None:
  """Try to fetch a single paper from a direct PDF link."""
  for url, license_str in p.pdf_sources:
    if url in p.logs:
      continue
    try:
      client = _get_client(url)
      resp = client.fetch_bytes(url)
      p.add_fulltext_pdf(
          data=resp,
          output_dir=output_dir,
          source=url,
          license_str=license_str,
      )
      p.logs[url].append("Completed")
    except Exception as e:
      p.logs[url].append(f"Error fetching PDF: {str(e)[:100]}")


async def try_publisher_pdf_links(
    papers: Sequence[paper.TargetPaper], output_dir: epath.PathLike
) -> None:
  """Tries to fetch PDFs from publisher/repository direct PDF links."""
  valid_targets = [
      p for p in papers if p.pdf_sources and p.need(paper.Content.FULLTEXT_PDF)
  ]
  tasks = [
      asyncio.create_task(
          asyncio.to_thread(_get_pdf_from_publisher_sync, p, output_dir)
      )
      for p in valid_targets
  ]
  await common.gather_with_progress(tasks)


class _LinkParser(html.parser.HTMLParser):
  """Extracts potentially useful onward links from a landing page."""

  def __init__(self, final_url: str):
    super().__init__()
    self._final_url = final_url
    self._seen: set[str] = set()
    self.hrefs: list[str] = []

  def _add_link(self, url: str | None) -> None:
    if url and not url.startswith(("#", "javascript:")):
      full_link = urllib.parse.urljoin(self._final_url, url)
      if full_link not in self._seen:
        self._seen.add(full_link)
        self.hrefs.append(full_link)

  def handle_starttag(
      self, tag: str, attrs: list[tuple[str, str | None]]
  ) -> None:
    if tag in ("a", "link"):
      for name, value in attrs:
        if name == "href":
          self._add_link(value)
    elif tag == "meta":
      attrs_dict = {k.lower(): v for k, v in attrs}
      meta_name = (
          attrs_dict.get("name") or attrs_dict.get("property") or ""
      ).lower()
      if (
          meta_name
          in (
              "citation_pdf_url",
              "dc.identifier",
              "prism.url",
              "bepress_citation_pdf_url",
          )
          or "pdf" in meta_name
      ):
        self._add_link(attrs_dict.get("content"))


def _get_content_from_landing_page_sync(
    p: paper.TargetPaper, output_dir: epath.PathLike
):
  """Try to fetch content from a single publisher/repository landing page."""
  for url, license_str in p.landing_page_sources:
    if not p.work_remaining():
      break
    if url in p.logs:
      continue
    try:
      client = _get_client(url)
      resp = client.fetch(url)
      final_url = resp.url
      parser = _LinkParser(final_url)
      parser.feed(resp.text)
      links = json.loads(
          common.call_llm(
              LANDING_PAGE_PARSING_PROMPT.format(links="\n".join(parser.hrefs))
          )
      )
    except Exception as e:
      p.logs[url].append(f"Error processing landing page: {str(e)[:100]}")
      continue

    if p.need(paper.Content.FULLTEXT_PDF):
      for pdf_link in links.get("pdf_links", []):
        if not p.need(paper.Content.FULLTEXT_PDF):
          break
        try:
          pdf_bytes = _get_client(pdf_link).fetch_bytes(pdf_link)
          p.add_fulltext_pdf(
              data=pdf_bytes,
              output_dir=output_dir,
              source=url,
              license_str=license_str,
          )
        except Exception as e:
          p.logs[url].append(f"Error fetching PDF: {str(e)[:100]}")

    if p.need(paper.Content.FIGURES):
      content = []
      filenames = []
      for fig_link in links.get("figure_links", []):
        try:
          content.append(_get_client(fig_link).fetch_bytes(fig_link))
          filenames.append(
              pathlib.Path(urllib.parse.urlparse(fig_link).path).name
              or "figure"
          )
        except Exception as e:
          p.logs[url].append(f"Error fetching figures: {str(e)[:100]}")
      p.add_figures(
          data=content,
          filenames=filenames,
          output_dir=output_dir,
          source=url,
          license_str=license_str,
      )

    if p.need(paper.Content.SUPPLEMENTS):
      content = []
      filenames = []
      for supp_link in links.get("supplementary_links", []):
        try:
          content.append(_get_client(supp_link).fetch_bytes(supp_link))
          filenames.append(
              pathlib.Path(urllib.parse.urlparse(supp_link).path).name
              or "supplement"
          )
        except Exception as e:
          p.logs[url].append(f"Error fetching supplements: {str(e)[:100]}")
      p.add_supplements(
          data=content,
          filenames=filenames,
          output_dir=output_dir,
          source=url,
          license_str=license_str,
      )

    p.logs[url].append("Completed")


async def try_publisher_landing_pages(
    papers: Sequence[paper.TargetPaper], output_dir: epath.PathLike
) -> None:
  """Tries to fetch content by scraping publisher/repository landing pages."""
  valid_targets = [
      p for p in papers if p.landing_page_sources and p.work_remaining()
  ]
  if not valid_targets:
    return
  if not common.llm_available():
    print(
        "Warning: Skipping publisher landing-page scraping because"
        " ANTIGRAVITY_LS_ADDRESS and ANTIGRAVITY_CSRF_TOKEN are not set."
    )
    return
  tasks = [
      asyncio.create_task(
          asyncio.to_thread(_get_content_from_landing_page_sync, p, output_dir)
      )
      for p in valid_targets
  ]
  await common.gather_with_progress(tasks)
