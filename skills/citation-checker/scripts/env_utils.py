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

"""Loads user credentials and shared settings for the citation scripts."""

import os
import pathlib

from dotenv import load_dotenv


def load_user_env() -> None:
  """Loads ~/.env without overriding variables that are already set."""
  load_dotenv(
      pathlib.Path.home() / ".env", encoding="utf-8-sig", override=False
  )


def polite_mailto() -> str | None:
  """Returns the contact address for API polite pools, or None when unset."""
  for name in ("CROSSREF_EMAIL", "USER_EMAIL"):
    value = (os.environ.get(name) or "").strip()
    if value:
      return value
  return None


# Errors from a Language Server call that a retry may fix. URL errors and
# socket timeouts are `OSError` subclasses; bad JSON is a `ValueError`.
RETRYABLE_LLM_ERRORS: tuple[type[Exception], ...] = (
    OSError,
    ValueError,
    RuntimeError,
)
