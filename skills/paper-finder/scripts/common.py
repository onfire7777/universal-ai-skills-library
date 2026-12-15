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

"""Shared utilities for paper fetching."""

import asyncio
from collections.abc import Sequence
import functools
import json
import logging
import os
import threading
from typing import Any, Final
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

# Referrer for all polite HTTP clients.
REFERER: Final[str] = 'https://github.com/google-deepmind/science-skills/'

# Disallowed strings, used to filter landing page URLs.
# Scraping PMC is disallowed and generally not useful.
DISALLOWED_LANDING: Final[tuple[str, ...]] = ('europepmc', 'pmc.ncbi')

_LLM_SEMAPHORE = threading.Semaphore(5)

# Model tier keys returned by `GetAvailableModels` (`tieredModelIds`), ordered
# from smallest/fastest to largest for fallback when a tier is unavailable.
_MODEL_TIER_FALLBACKS: Final[tuple[str, ...]] = ('flashLite', 'flash', 'pro')


def llm_available() -> bool:
  """Returns True if Antigravity Language Server environment is configured."""
  return bool(
      os.environ.get('ANTIGRAVITY_LS_ADDRESS', '').strip()
      and os.environ.get('ANTIGRAVITY_CSRF_TOKEN', '').strip()
  )


@functools.cache
def _get_no_proxy_opener() -> urllib.request.OpenerDirector:
  """Returns a shared OpenerDirector that bypasses all HTTP and OS proxies."""
  return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _call_ls(
    method: str, payload: dict[str, Any], timeout_s: float
) -> dict[str, Any]:
  """Makes a POST request to the Antigravity Language Server."""
  ls_addr = os.environ.get('ANTIGRAVITY_LS_ADDRESS', '').strip()
  csrf = os.environ.get('ANTIGRAVITY_CSRF_TOKEN', '').strip()
  if not ls_addr or not csrf:
    raise RuntimeError(
        'ANTIGRAVITY_LS_ADDRESS and ANTIGRAVITY_CSRF_TOKEN must be set.'
    )
  if not ls_addr.lower().startswith(('http://', 'https://')):
    ls_addr = f'http://{ls_addr}'
  url = (
      f"{ls_addr.rstrip('/')}/exa.language_server_pb.LanguageServerService/"
      f'{method}'
  )
  req = urllib.request.Request(
      url,
      data=json.dumps(payload).encode('utf-8'),
      headers={
          'Content-Type': 'application/json',
          'Connect-Protocol-Version': '1',
          'x-codeium-csrf-token': csrf,
      },
      method='POST',
  )
  try:
    with _get_no_proxy_opener().open(req, timeout=timeout_s) as resp:
      return json.loads(resp.read().decode('utf-8'))
  except urllib.error.HTTPError as e:
    with e:
      body = e.read(200).decode('utf-8', errors='replace')
    logger.warning(
        'Language Server %s failed with HTTP %s: %r', method, e.code, body
    )
    raise


@functools.cache
def _resolve_model_enum(tier: str) -> str:
  """Resolves a model tier to a MODEL_PLACEHOLDER enum string."""
  avail = _call_ls('GetAvailableModels', {}, timeout_s=10)['response']
  tiered_ids = avail.get('tieredModelIds') or {}
  models = avail.get('models') or {}
  candidate_tiers = (tier,) + tuple(
      t for t in _MODEL_TIER_FALLBACKS if t != tier
  )
  for candidate in candidate_tiers:
    for tier_key in tiered_ids.get(candidate) or ():
      model_enum = (models.get(tier_key) or {}).get('model')
      if model_enum:
        return model_enum
  raise RuntimeError(
      f'No available Antigravity model found for tier {tier!r} or fallbacks'
      f' {_MODEL_TIER_FALLBACKS}.'
  )


def call_llm(
    prompt: str,
    timeout_s: int = 30,
    tier: str = 'flashLite',
) -> str:
  """Calls Gemini via the Antigravity Language Server."""
  with _LLM_SEMAPHORE:
    model_enum = _resolve_model_enum(tier)
    resp = _call_ls(
        'GetModelResponse',
        {'prompt': prompt, 'model': model_enum},
        timeout_s=timeout_s,
    )
    return resp.get('response', '')


async def gather_with_progress(
    tasks: Sequence[asyncio.Task],
    *,
    interval: float = 10.0,
) -> list[Any]:
  """Gathers asyncio tasks while printing progress every `interval` seconds.

  Allows the LLM to give clearer progress updates to the user.

  Args:
    tasks: The tasks to gather.
    interval: The interval in seconds to print progress.

  Returns:
    The task results, minus any exceptions (which are logged).
  """

  async def _report_progress():
    while True:
      await asyncio.sleep(interval)
      completed = sum(t.done() for t in tasks)
      print(f'{completed}/{len(tasks)} tasks complete')

  reporter = asyncio.create_task(_report_progress())
  try:
    raw_results = await asyncio.gather(*tasks, return_exceptions=True)
  finally:
    reporter.cancel()
    try:
      await reporter
    except asyncio.CancelledError:
      pass

  errors = [r for r in raw_results if isinstance(r, BaseException)]
  if errors:
    print(f'{len(errors)}/{len(raw_results)} tasks failed:')
    for e in errors:
      print(f'  {type(e).__name__}: {e}')

  return [r for r in raw_results if not isinstance(r, BaseException)]
