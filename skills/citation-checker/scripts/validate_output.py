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

"""Validate skill output JSON files against their schemas."""

# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "jsonschema",
#     "referencing",
# ]
# ///

import argparse
from collections.abc import Sequence
import json
import os
import pathlib
import sys

import jsonschema
from referencing import Registry, Resource


def _build_registry(schema_dir: pathlib.Path) -> Registry:
  """Loads every *.schema.json in the directory into a registry."""
  registry = Registry()
  for schema_file in schema_dir.glob("*.schema.json"):
    with open(schema_file, encoding="utf-8") as f:
      contents = json.load(f)
    resource = Resource.from_contents(contents)
    schema_id = contents.get("$id", schema_file.name)
    registry = registry.with_resource(schema_id, resource)
  return registry


def _failing_entry(
    data: object, path: Sequence[object]
) -> dict[str, object] | None:
  """Returns the top-level array entry an error path points into, or None."""
  if isinstance(data, list) and path and isinstance(path[0], int):
    entry = data[path[0]]
    if isinstance(entry, dict):
      return entry
  return None


def validate(data_path: str, schema_path: str) -> bool:
  """Validates a JSON data file against a JSON schema.

  Args:
    data_path: The path to the JSON data file.
    schema_path: The path to the JSON schema file.

  Returns:
    True if validation succeeds, False otherwise.
  """
  schema_abs = pathlib.Path(os.path.abspath(schema_path))
  with open(schema_abs, encoding="utf-8") as f:
    schema = json.load(f)
  with open(data_path, encoding="utf-8") as f:
    data = json.load(f)

  registry = _build_registry(schema_abs.parent)

  try:
    jsonschema.validate(data, schema, registry=registry)
    print(f"✅ {pathlib.Path(data_path).name} is valid", file=sys.stderr)
    return True
  except jsonschema.ValidationError as e:
    print(f"❌ {pathlib.Path(data_path).name}: {e.message}", file=sys.stderr)
    print(
        f"   Path: {'.'.join(str(p) for p in e.absolute_path)}", file=sys.stderr
    )
    # The messages from the status rules (the allOf block in
    # verification.schema.json) can mislead: a MINOR_INCONSISTENCY entry whose
    # fields all match fails with "'partial' was expected".
    entry = _failing_entry(data, e.absolute_path)
    if (
        entry is not None
        and "status" in entry
        and "allOf" in e.absolute_schema_path
    ):
      print(
          f"   Entry {entry.get('ref_id')} has status {entry['status']}."
          " Check the status rules in references/schemas.md.",
          file=sys.stderr,
      )
    return False


# Alias for verify_refs and callers expecting validate_report.
validate_report = validate


def build_parser() -> argparse.ArgumentParser:
  """Builds the CLI argument parser for schema validation."""
  parser = argparse.ArgumentParser(
      description="Validate a JSON file against a JSON schema."
  )
  parser.add_argument("data_path", help="Path to the JSON data file.")
  parser.add_argument("schema_path", help="Path to the JSON schema file.")
  return parser


def main(argv: Sequence[str] | None = None) -> int:
  """CLI entry point returning 0 on valid data and 1 on invalid data."""
  args = build_parser().parse_args(argv)
  return 0 if validate(args.data_path, args.schema_path) else 1


if __name__ == "__main__":
  sys.exit(main())
