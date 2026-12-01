"""Verify that an entire request can follow one consistent set of source-backed handoffs."""
from itertools import product


def register_handoffs(case):
    operations = {r["id"] for r in case["requirements"]}
    edges = case.get("handoffs", [])
    if len(edges) < 2 or len({op for edge in edges for op in edge}) < 3:
        raise ValueError(f"{case['id']}: register dependencies between at least three operations")
    for producer, consumer in edges:
        if producer not in operations or consumer not in operations or producer == consumer:
            raise ValueError(f"{case['id']}: invalid handoff from {producer} to {consumer}")


def score_handoffs(case, row):
    edges = case["handoffs"]
    operations = sorted({op for edge in edges for op in edge})
    stages = {op: set() for op in operations}
    for contribution in row["contributions"]:
        for op in contribution["checks"]:
            if op in stages:
                stages[op].add(contribution["stage"])
    ancestors = {}
    for stage in row["stageTrace"]:
        parents = set(stage["dependsOn"])
        ancestors[stage["id"]] = parents.union(*(ancestors[p] for p in parents))

    # Some criteria match several stages. One assignment must demonstrate
    # the complete workflow. Separate favorable readings of the same middle
    # operation could otherwise give credit to two disconnected chains.
    best = []
    assignment = {}
    for choices in product(*(sorted(stages[op]) or [None] for op in operations)):
        candidate = dict(zip(operations, choices))
        supported = [edge for edge in edges if candidate[edge[0]] in ancestors.get(candidate[edge[1]], set())]
        if len(supported) > len(best):
            best, assignment = supported, candidate
        if len(best) == len(edges):
            break
    missing = [edge for edge in edges if edge not in best]
    return {"supported": best, "missing": missing, "stages": assignment,
            "complete": bool(row["allCriteria"] and row["executable"] and row["groundedStages"] >= 3 and not missing)}
