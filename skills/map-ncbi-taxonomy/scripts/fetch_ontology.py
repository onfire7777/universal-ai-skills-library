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

"""Fetches and processes the NCBI taxonomy database."""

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
import shutil
import sys
import tempfile
import time
import zipfile

from polite_http import http_client

if sys.platform == "win32":
  import msvcrt
else:
  import fcntl

BASE_URL = "https://ftp.ncbi.nih.gov/pub/taxonomy"
URL = f"{BASE_URL}/taxdmp.zip"
ONTOLOGY_DIR = "~/.gemini/scratch/curator/ontologies/"
CLIENT = http_client.HttpClient(BASE_URL, qps=1.0, timeout=300.0)
# Only names.dmp (used here to build the taxonomy CSV) and nodes.dmp (used by
# filter_ontology.py to traverse parent-child ranks) are needed from taxdmp.zip.
_NAMES_DMP = "names.dmp"
_NODES_DMP = "nodes.dmp"
_TAXDMP_MEMBERS = (_NAMES_DMP, _NODES_DMP)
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


def _flush_node(writer, tax_id, sci_name, descriptions) -> None:
  """Writes a single taxonomy node entry to the CSV output."""
  if tax_id is not None:
    term_name = f"{tax_id} {sci_name or 'Unknown'}"
    term_description = "/".join(dict.fromkeys(descriptions))
    writer.writerow([term_name, term_description])


def main() -> None:
  """Downloads and processes the NCBI taxdmp file."""
  output_dir = pathlib.Path(ONTOLOGY_DIR).expanduser()
  output_dir.mkdir(parents=True, exist_ok=True)

  lock_path = output_dir / "ncbi_taxonomy.lock"
  ontology_file = output_dir / "ncbi_taxonomy_full_ontology.csv"

  print(f"Acquiring lock on {lock_path}...")
  with _exclusive_lock(lock_path):
    print("Lock acquired.")

    if ontology_file.exists():
      print(f"Ontology file {ontology_file} already exists. Continue.")
      return

    zip_path = output_dir / "taxdmp.zip"
    print(f"Downloading {URL}...")
    try:
      archive_bytes = CLIENT.fetch_bytes(URL)
    except http_client.HttpError as err:
      print(f"Error downloading {URL}: {err}", file=sys.stderr)
      sys.exit(1)
    with _atomic_write_path(zip_path) as tmp_zip_path:
      tmp_zip_path.write_bytes(archive_bytes)

    print(f"Extracting {zip_path} to {output_dir}...")
    with zipfile.ZipFile(zip_path, "r") as zip_ref:
      for member in _TAXDMP_MEMBERS:
        with _atomic_write_path(output_dir / member) as tmp_member_path:
          with (
              zip_ref.open(member, "r") as src,
              open(tmp_member_path, "wb") as dst,
          ):
            shutil.copyfileobj(src, dst)
    os.remove(zip_path)
    print("Successfully fetched and extracted NCBI taxonomy.")

    # Build a csv of taxonomy ids and associated names from names.dmp
    names_file = output_dir / _NAMES_DMP
    print(f"Processing {names_file}...")

    current_tax_id = None
    current_sci_name = None
    current_descriptions = []

    with _atomic_write_path(ontology_file) as tmp_ontology_file:
      with (
          open(names_file, "r", encoding="utf-8") as f_in,
          open(tmp_ontology_file, "w", encoding="utf-8", newline="") as f_out,
      ):
        writer = csv.writer(f_out)
        writer.writerow(["term_name", "term_description"])
        for line in f_in:
          parts = line.split("\t|\t")
          if len(parts) < 4:
            continue
          tax_id = parts[0].strip()
          name_txt = parts[1].strip()
          name_class = parts[3].strip().rstrip("\t|").strip()

          if tax_id != current_tax_id:
            _flush_node(
                writer, current_tax_id, current_sci_name, current_descriptions
            )
            current_tax_id = tax_id
            current_sci_name = None
            current_descriptions = []

          if name_class == "scientific name":
            if current_sci_name is None:
              current_sci_name = name_txt
            else:
              current_descriptions.append(name_txt)
          # Try to reduce the number of names by limiting to these classes.
          if name_class in [
              "genbank common name",
              "common name",
              "acronym",
              "equivalent name",
              "synonym",
              "type material",
          ]:
            current_descriptions.append(name_txt)

        _flush_node(
            writer, current_tax_id, current_sci_name, current_descriptions
        )

    print(f"Successfully created {ontology_file}.")


if __name__ == "__main__":
  main()
