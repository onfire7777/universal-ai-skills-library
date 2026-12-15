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
"""A script for downloading papers in various formats."""

# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "etils",
#   "google-cloud-storage",
#   "polite-http>=0.1.4",
#   "python-dotenv",
# ]
# ///

import argparse
import asyncio
from collections.abc import Sequence
import json
import os
import pathlib

import arxiv
import dotenv
import openalex
import paper
import pmc
import publisher


async def main(args: Sequence[str] | None = None) -> None:
  parser = argparse.ArgumentParser(
      description="Download papers from a JSON list or file."
  )
  input_group = parser.add_mutually_exclusive_group(required=True)
  input_group.add_argument(
      "-i",
      "--input-json",
      "--input_json",
      dest="input_json",
      metavar="JSON",
      help=(
          "A JSON list (or single object) of {name_by, content_needed,"
          " pmcid|doi|pmid|arxiv|openalex|title}."
      ),
  )
  input_group.add_argument(
      "-p",
      "--input-json-path",
      "--input_json_path",
      dest="input_json_path",
      type=_resolve_path,
      metavar="PATH",
      help="Path to a file containing a JSON list of paper descriptors.",
  )
  parser.add_argument(
      "-d",
      "--download-dir",
      "--download_dir",
      dest="download_dir",
      type=_resolve_path,
      required=True,
      metavar="DIR",
      help=(
          "Created if missing; one subdirectory per paper named by name_by;"
          " summary in DIR/logs.json and DIR/<paper>/logs.json."
      ),
  )

  parsed_args = parser.parse_args(args)
  dotenv.load_dotenv(os.path.expanduser("~/.env"))
  if parsed_args.input_json_path:
    with open(parsed_args.input_json_path, "r", encoding="utf-8") as f:
      parsed = json.load(f)
  else:
    parsed = json.loads(parsed_args.input_json)

  if isinstance(parsed, dict):
    parsed = [parsed]

  if not isinstance(parsed, list):
    raise ValueError(
        f"Expected a JSON list or dict, but got {type(parsed).__name__}"
    )

  papers = [paper.TargetPaper(**p) for p in parsed]
  output_dir = pathlib.Path(parsed_args.download_dir)
  # The download dir may not exist yet (e.g. when no source returns content),
  # and `logs.json` is always written into it below.
  output_dir.mkdir(parents=True, exist_ok=True)

  # First pass over PMC and arXiv.
  # Important sources for our users and cheap to try.
  await pmc.try_pmc(papers, output_dir)
  await arxiv.try_arxiv(papers, output_dir)

  oa_client = openalex.OpenAlexClient()
  await openalex.try_openalex_metadata(papers, output_dir, oa_client)

  # The OpenAlex metadata lookup may update a paper object, adding a PMC / arXiv
  # id for a paper previously specified only by title / DOI. So we do a second
  # pass over PMC and arXiv immediately after metadata lookup.
  await pmc.try_pmc(papers, output_dir)
  await arxiv.try_arxiv(papers, output_dir)
  # Then try the OpenAlex Content API, if we have quota.
  if not oa_client.quota_exhausted:
    await openalex.try_openalex_content(papers, output_dir, oa_client)
  await publisher.try_publisher_pdf_links(papers, output_dir)
  await publisher.try_publisher_landing_pages(papers, output_dir)

  # Save grep-able logs for the LLM, strictly one line per paper
  print("Saving logs...")
  _write_log(output_dir / "logs.json", papers)
  for p in papers:
    if (output_dir / p.dirname).is_dir():
      _write_log(output_dir / p.dirname / "logs.json", [p])


def _write_log(path: pathlib.Path, papers: Sequence[paper.TargetPaper]) -> None:
  """Writes `papers` to `path` as a JSON list, one line per paper."""
  lines = ",\n".join(str(p) for p in papers)
  path.write_text(f"[\n{lines}\n]\n" if papers else "[]\n", encoding="utf-8")


def _resolve_path(raw: str) -> pathlib.Path:
  return pathlib.Path(raw).expanduser().resolve()


if __name__ == "__main__":
  asyncio.run(main())
