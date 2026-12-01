"""Calculate means and valid counts per existing CSV group, with an explicit observation key."""

import argparse
import csv
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sys


def grouped_means(source, group, value, observation):
    total = {}
    counts = {}
    seen = {}
    audit = {"input_rows": 0, "missing_rows": 0, "duplicate_rows": 0, "valid_rows": 0}
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {group, value, observation}.issubset(reader.fieldnames or []):
            raise ValueError("CSV header must contain the group, value and observation columns")
        for row in reader:
            audit["input_rows"] += 1
            key, label, raw = ((row[name] or "").strip() for name in (observation, group, value))
            if not key or not label or not raw:
                audit["missing_rows"] += 1
                continue
            try:
                number = Decimal(raw)
            except InvalidOperation as err:
                raise ValueError(f"line {reader.line_num}: invalid numeric value in {value}") from err
            if not number.is_finite():
                raise ValueError(f"line {reader.line_num}: {value} must be finite")
            if key in seen:
                if seen[key] != (label, number):
                    raise ValueError(f"line {reader.line_num}: conflicting rows for observation {key!r}")
                audit["duplicate_rows"] += 1
                continue
            seen[key] = (label, number)
            total[label] = total.get(label, Decimal(0)) + number
            counts[label] = counts.get(label, 0) + 1
            audit["valid_rows"] += 1
    return [(key, counts[key], total[key] / counts[key]) for key in sorted(total)], audit


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--group", required=True)
    parser.add_argument("--value", required=True)
    parser.add_argument("--observation", required=True, help="Column uniquely identifying the unit being averaged")
    args = parser.parse_args()
    try:
        rows, audit = grouped_means(args.source, args.group, args.value, args.observation)
    except (ValueError, OSError) as err:
        parser.exit(2, f"{parser.prog}: {err}\n")
    out = csv.writer(sys.stdout)
    out.writerow((args.group, "valid_count", "mean"))
    out.writerows(rows)
    print(json.dumps(audit, sort_keys=True), file=sys.stderr)
