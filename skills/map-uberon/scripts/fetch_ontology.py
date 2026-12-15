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

"""Fetches and processes the Uberon ontology."""

# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "polite-http>=0.1.4",
# ]
# ///

import contextlib
import csv
import errno
import os
import pathlib
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

from polite_http import http_client

if sys.platform == "win32":
  import msvcrt
else:
  import fcntl

BASE_URL = "https://purl.obolibrary.org/obo"
URL = f"{BASE_URL}/uberon.owl"
ONTOLOGY_DIR = "~/.gemini/scratch/curator/ontologies/"
CLIENT = http_client.HttpClient(BASE_URL, qps=1.0, timeout=300.0)
_WIN_LOCK_RETRY_ERRNOS = frozenset(
    {errno.EDEADLK, errno.EACCES, errno.EAGAIN}
)
_WIN_LOCK_POLL_SEC = 0.05
_WIN_LOCK_TIMEOUT_SEC = 600.0


@contextlib.contextmanager
def _atomic_write_path(target_path: pathlib.Path):
  """Yields a unique sibling temp path and atomically replaces `target_path`."""
  fd, raw_tmp = tempfile.mkstemp(
      dir=target_path.parent,
      prefix=f"{target_path.name}.",
      suffix=".tmp",
  )
  os.close(fd)
  tmp_path = pathlib.Path(raw_tmp)
  try:
    yield tmp_path
    tmp_path.replace(target_path)
  except BaseException:
    tmp_path.unlink(missing_ok=True)
    raise


@contextlib.contextmanager
def _exclusive_lock(
    lock_path: pathlib.Path,
    timeout_sec: float = _WIN_LOCK_TIMEOUT_SEC,
):
  """Acquires a cross-platform exclusive lock on `lock_path`."""
  with open(lock_path, "a+b") as lf:
    if sys.platform == "win32":
      deadline = time.monotonic() + timeout_sec
      while True:
        lf.seek(0)
        try:
          msvcrt.locking(lf.fileno(), msvcrt.LK_NBLCK, 1)
          break
        except OSError as err:
          remaining = deadline - time.monotonic()
          if err.errno not in _WIN_LOCK_RETRY_ERRNOS or remaining <= 0:
            raise
          time.sleep(min(_WIN_LOCK_POLL_SEC, remaining))
      try:
        yield
      finally:
        lf.seek(0)
        msvcrt.locking(lf.fileno(), msvcrt.LK_UNLCK, 1)
    else:
      fcntl.flock(lf, fcntl.LOCK_EX)
      try:
        yield
      finally:
        fcntl.flock(lf, fcntl.LOCK_UN)


def main() -> None:
  """Downloads and processes the Uberon owl file."""
  output_dir = pathlib.Path(ONTOLOGY_DIR).expanduser()
  output_dir.mkdir(parents=True, exist_ok=True)

  lock_path = output_dir / "uberon.lock"
  ontology_file = output_dir / "uberon_full_ontology.csv"

  print(f"Acquiring lock on {lock_path}. This may take some time.")
  with _exclusive_lock(lock_path):
    print("Lock acquired.")

    if ontology_file.exists():
      print(f"Ontology file {ontology_file} already exists. Continue.")
      return

    owl_path = output_dir / "uberon.owl"
    if not owl_path.exists():
      print(f"Downloading {URL}...")
      try:
        owl_bytes = CLIENT.fetch_bytes(URL)
      except http_client.HttpError as err:
        print(f"Error downloading {URL}: {err}", file=sys.stderr)
        sys.exit(1)
      with _atomic_write_path(owl_path) as tmp_owl_path:
        tmp_owl_path.write_bytes(owl_bytes)
      print("Successfully fetched Uberon ontology.")
    else:
      print(f"Using existing OWL file at {owl_path}")

    print(f"Processing {owl_path}...")

    namespaces = {
        "owl": "http://www.w3.org/2002/07/owl#",
        "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
        "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
        "oboInOwl": "http://www.geneontology.org/formats/oboInOwl#",
    }

    with _atomic_write_path(ontology_file) as tmp_ontology_file:
      with open(tmp_ontology_file, "w", encoding="utf-8", newline="") as f_out:
        writer = csv.writer(f_out)
        writer.writerow(["term_name", "term_description"])

        context = ET.iterparse(owl_path, events=("end",))
        for _, elem in context:
          if elem.tag == f"{{{namespaces['owl']}}}Class":
            id_elem = elem.find(f"{{{namespaces['oboInOwl']}}}id")
            if (
                id_elem is not None
                and id_elem.text
                and (
                    id_elem.text.startswith("UBERON:")
                    or id_elem.text.startswith("CL:")
                )
            ):
              term_id = id_elem.text

              label_elem = elem.find(f"{{{namespaces['rdfs']}}}label")
              if label_elem is None:
                continue
              label = label_elem.text

              synonyms = []
              for syn_elem in elem.findall(
                  f"{{{namespaces['oboInOwl']}}}hasExactSynonym"
              ):
                if syn_elem.text:
                  synonyms.append(syn_elem.text)

              term_name = f"{term_id} {label}"
              term_description = "/".join(synonyms)

              writer.writerow([term_name, term_description])

            elem.clear()

    print(f"Successfully created {ontology_file}.")


if __name__ == "__main__":
  main()
