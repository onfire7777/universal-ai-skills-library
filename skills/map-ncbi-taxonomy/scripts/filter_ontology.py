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

"""Filters the NCBI taxonomy ontology to keep_tax_ids and their descendants."""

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

ONTOLOGY_DIR = "~/.gemini/scratch/curator/ontologies/"


def load_node_data(nodes_file):
  """Loads the tree structure of tax ids from nodes.dmp."""
  print(f"Loading node data from {nodes_file}...")
  child_map = collections.defaultdict(list)
  rank_map = {}
  with open(nodes_file, "r", encoding="utf-8") as f:
    for line in f:
      parts = line.split("\t|\t")
      if len(parts) < 3:
        continue
      tax_id = parts[0].strip()
      parent_id = parts[1].strip()
      rank = parts[2].strip()
      child_map[parent_id].append(tax_id)
      rank_map[tax_id] = rank
  return child_map, rank_map


def get_all_descendants(keep_tax_ids, child_map):
  """Gets all descendant nodes of keep_tax_ids."""
  print("Computing all descendants...")
  keep_set = set(keep_tax_ids)

  queue = collections.deque(keep_set)
  while queue:
    current = queue.popleft()
    for child in child_map.get(current, []):
      if child not in keep_set:
        keep_set.add(child)
        queue.append(child)
  return keep_set


def filter_ontology(ontology_file, keep_set, output_file):
  """Filters the input ontology file to nodes in keep_set."""
  print(f"Filtering {ontology_file}...")

  # Always keep tax id 32644 (unidentified species).
  # This gives the LLM user a place to map terms with no good match.
  keep_set.add("32644")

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
      tax_id = term_name.split(" ")[0]
      if tax_id in keep_set:
        writer.writerow(row)
        count += 1
  print(f"Kept {count} entries.")


def main():
  parser = argparse.ArgumentParser(description="Filter NCBI taxonomy ontology.")
  parser.add_argument(
      "--keep_tax_ids",
      required=True,
      help=(
          "Comma separated list of tax IDs. We keep these and all descendants."
          "Common choices: Bacteria=2, Archaea=2157, Eukaryotes=2759, "
          "Green plants=33090, Fungi=4751, Viruses=10239, Animals=33208. "
          "Grep / websearch for other good keep_tax_ids for a specific task."
      ),
  )
  parser.add_argument(
      "--keep_specific",
      action="store_true",
      help="Remove high-level, insufficiently specific ranks.",
  )
  parser.add_argument(
      "--output_dir",
      required=True,
      help="Directory to save the filtered ontology to.",
  )
  args = parser.parse_args()

  keep_tax_ids = [x.strip() for x in args.keep_tax_ids.split(",")]

  input_ontology_dir = pathlib.Path(ONTOLOGY_DIR).expanduser()
  nodes_file = input_ontology_dir / "nodes.dmp"
  ontology_file = input_ontology_dir / "ncbi_taxonomy_full_ontology.csv"

  if not nodes_file.exists():
    print(f"Error: {nodes_file} not found.")
    sys.exit(1)
  if not ontology_file.exists():
    print(f"Error: {ontology_file} not found.")
    sys.exit(1)

  child_map, rank_map = load_node_data(nodes_file)
  keep_set = get_all_descendants(keep_tax_ids, child_map)

  if args.keep_specific:
    specific_ranks = {
        "genus",
        "subgenus",
        "section",
        "subsection",
        "series",
        "species group",
        "species subgroup",
        "species",
        "subspecies",
        "varietas",
        "subvariety",
        "forma",
        "forma specialis",
        "strain",
        "isolate",
        "serotype",
        "serogroup",
        "biotype",
        "pathogroup",
        "genotype",
        "clade",
        "morph",
        "no rank",
    }
    print("Filtering for specific ranks...")
    keep_set = {tid for tid in keep_set if rank_map.get(tid) in specific_ranks}
    print(f"Kept {len(keep_set)} specific entries.")

  output_dir = pathlib.Path(args.output_dir)
  output_dir.mkdir(parents=True, exist_ok=True)
  timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
  output_file = output_dir / f"ncbi_taxonomy_ontology_filtered_{timestamp}.csv"

  filter_ontology(ontology_file, keep_set, output_file)
  print(f"Saved filtered ontology to {output_file}")


if __name__ == "__main__":
  main()
