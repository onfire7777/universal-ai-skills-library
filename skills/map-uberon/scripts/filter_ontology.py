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

"""Filters the Uberon ontology CSV to particular relevant subsets."""

# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///

import argparse
import collections
import csv
import datetime
import pathlib
import sys
import xml.etree.ElementTree as ET

ONTOLOGY_DIR = "~/.gemini/scratch/curator/ontologies/"

namespaces = {
    "owl": "http://www.w3.org/2002/07/owl#",
    "oboInOwl": "http://www.geneontology.org/formats/oboInOwl#",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
}


def load_subsets(owl_path):
  """Determines what subsets a particular Uberon term is in."""
  print(f"Loading subsets from {owl_path}...")
  term_to_subsets = collections.defaultdict(set)
  try:
    context = ET.iterparse(owl_path, events=("end",))
    for _, elem in context:
      if elem.tag == f"{{{namespaces['owl']}}}Class":
        id_elem = elem.find(f"{{{namespaces['oboInOwl']}}}id")
        if (
            id_elem is not None
            and id_elem.text
            and (
                id_elem.text.startswith("UBERON")
                or id_elem.text.startswith("CL")
            )
        ):
          term_id = id_elem.text
          subsets = elem.findall(f"{{{namespaces['oboInOwl']}}}inSubset")
          for subset in subsets:
            resource = subset.get(f"{{{namespaces['rdf']}}}resource")
            if resource:
              subset_name = resource.split("#")[-1]
              term_to_subsets[term_id].add(subset_name)
        elem.clear()  # Clear element to save memory
  except Exception as e:
    print(f"Error parsing OWL file: {e}")
    sys.exit(1)
  return term_to_subsets


def filter_ontology(
    ontology_file, term_to_subsets, output_file, slim, organs_only, subsets
):
  """Writes a new ontology file based on the selected filters."""
  print(f"Filtering {ontology_file}...")
  count = 0
  with (
      open(ontology_file, "r", encoding="utf-8", newline="") as f_in,
      open(output_file, "w", encoding="utf-8", newline="") as f_out,
  ):
    reader = csv.reader(f_in)
    writer = csv.writer(f_out)

    header = next(reader)
    writer.writerow(header)

    for row in reader:
      if not row:
        continue
      term_name = row[0]
      # term_name is "ID Label", we need to extract ID
      parts = term_name.split(" ")
      if not parts:
        continue
      term_id = parts[0]

      term_subsets = term_to_subsets.get(term_id, set())

      keep = True
      if slim and "uberon_slim" not in term_subsets:
        keep = False
      if organs_only and "organ_slim" not in term_subsets:
        keep = False
      if subsets:
        # Check if term is in any of the requested per-organism subsets.
        if not any(s in term_subsets for s in subsets):
          keep = False

      if keep:
        writer.writerow(row)
        count += 1
  print(f"Kept {count} entries.")


def main():
  parser = argparse.ArgumentParser(description="Filter Uberon ontology CSV.")
  parser.add_argument(
      "--slim",
      action="store_true",
      help="Only include higher-level terms in uberon_slim",
  )
  parser.add_argument(
      "--organs_only",
      action="store_true",
      help="Only include terms for organs in organ_slim",
  )
  parser.add_argument(
      "--keep_subset",
      nargs="+",
      choices=["mouse_subset", "human_subset", "vertebrate_core"],
      help="Organism subsets to keep",
  )
  parser.add_argument(
      "--output_dir",
      required=True,
      help="Directory to save the filtered ontology to.",
  )

  args = parser.parse_args()

  requested_subsets = args.keep_subset or []

  input_ontology_dir = pathlib.Path(ONTOLOGY_DIR).expanduser()
  owl_file = input_ontology_dir / "uberon.owl"
  input_ontology_path = input_ontology_dir / "uberon_full_ontology.csv"

  if not owl_file.exists():
    print(f"Error: {owl_file} not found.")
    sys.exit(1)
  if not input_ontology_path.exists():
    print(f"Error: {input_ontology_path} not found.")
    sys.exit(1)

  term_to_subsets = load_subsets(owl_file)

  output_dir = pathlib.Path(args.output_dir)
  output_dir.mkdir(parents=True, exist_ok=True)
  timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
  output_file = output_dir / f"uberon_ontology_filtered_{timestamp}.csv"

  filter_ontology(
      input_ontology_path,
      term_to_subsets,
      output_file,
      args.slim,
      args.organs_only,
      requested_subsets,
  )
  print(f"Saved filtered ontology to {output_file}")


if __name__ == "__main__":
  main()
