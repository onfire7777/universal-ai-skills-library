"""Estimate median after-minus-before change and a two-sided order-statistic interval."""

import argparse
import csv
from fractions import Fraction
import json
import math
from pathlib import Path
from statistics import median


def median_change(changes, confidence=0.95):
    """Choose the narrowest equal-tail rank interval meeting the requested coverage."""
    level = Fraction(str(confidence))
    if not 0 < level < 1:
        raise ValueError("confidence must be strictly between zero and one")
    ordered = sorted(changes)
    n = len(ordered)
    if not n or not all(math.isfinite(d) for d in ordered):
        raise ValueError("provide at least one finite paired change")

    outcomes = 1 << n
    tail = 0
    count = 1
    rank = 0
    accepted_tail = 0
    for k in range(1, (n + 1) // 2 + 1):
        # At this step count is the binomial coefficient n choose k-1.
        tail += count
        if 2 * tail * level.denominator > (level.denominator - level.numerator) * outcomes:
            break
        rank, accepted_tail = k, tail
        count = count * (n - k + 1) // k

    lower, upper = (ordered[rank - 1], ordered[n - rank]) if rank else (None, None)
    return {
        "complete_pairs": n,
        "zero_changes": ordered.count(0),
        "median_change": median(ordered),
        "confidence": float(level),
        "lower": lower,
        "upper": upper,
        "endpoint_rank": rank or None,
        "coverage_lower_bound": 1 - 2 * accepted_tail / outcomes,
    }


def read_pairs(path):
    """Read one wide row per participant. A blank score excludes the entire pair."""
    changes = []
    people = set()
    excluded = 0
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not {"person", "before", "after"}.issubset(reader.fieldnames or []):
            raise ValueError("expected CSV columns person,before,after")
        for row in reader:
            person = (row["person"] or "").strip()
            if not person or person in people:
                raise ValueError(f"line {reader.line_num}: missing or repeated person ID")
            people.add(person)
            scores = [(row[key] or "").strip() for key in ("before", "after")]
            if not all(scores):
                excluded += 1
                continue
            before, after = map(float, scores)
            if not math.isfinite(before) or not math.isfinite(after):
                raise ValueError(f"line {reader.line_num}: scores must be finite")
            changes.append(after - before)
    return changes, excluded


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--confidence", type=float, default=0.95)
    args = parser.parse_args()
    try:
        changes, excluded = read_pairs(args.csv)
        summary = median_change(changes, args.confidence)
    except (OSError, ValueError) as err:
        parser.exit(2, f"{parser.prog}: {err}\n")
    summary["incomplete_pairs_excluded"] = excluded
    print(json.dumps(summary, indent=2, allow_nan=False))
