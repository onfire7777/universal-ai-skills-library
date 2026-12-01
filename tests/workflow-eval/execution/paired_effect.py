"""Require a natural matched-pair task to select and execute a paired effect method."""

import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "breadth"))
from evaluate import Router, selected_source


PROMPT = ("Compare skewed before-and-after scores from the same people with a paired nonparametric test, "
          "then report the size of the effect and its confidence interval.")
ASSET = "scripts/paired_change.py"


def load_effect_script(router):
    plan = router.plan({"prompt": PROMPT})
    if plan.get("gaps"):
        raise AssertionError(f"paired workflow has unresolved stages: {plan['gaps']}")
    for stage in plan["stages"]:
        req = stage["requirement"]
        if "effect" not in req["text"].lower():
            continue
        for contribution in stage["contributions"]:
            if contribution["skill"] != "statistical-analysis" or contribution.get("status") == "blocked":
                continue
            for element in contribution["elements"]:
                body = selected_source(REPO, contribution, element)
                if ASSET not in body or "median" not in body.lower() or "within-person" not in body.lower():
                    continue
                reply = router.rpc("tools/call", {"name": "workflow_load", "arguments": {
                    "plan": plan, "stage": req["id"], "contribution": contribution["id"]}})
                if reply.get("isError"):
                    raise AssertionError(reply["content"][0]["text"])
                load = json.loads(reply["content"][0]["text"])["contributions"][0]
                if not load.get("receipt"):
                    raise AssertionError("paired analysis stage has no load receipt")
                for asset in load["assets"]:
                    if asset["file"] != ASSET:
                        continue
                    data = asset["body"].encode() if "body" in asset else Path(asset["path"]).read_bytes()
                    if hashlib.sha256(data).hexdigest() != asset["digest"]:
                        raise AssertionError("paired interval script differs from the loaded bundle")
                    return data, f"{contribution['skill']}/{element['file']}:{element['startLine']}"
    raise AssertionError("the effect stage needs the actual paired interval procedure and its executable")


def run_csv(script, root, rows):
    file = root / "scores.csv"
    with file.open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(("person", "before", "after"))
        writer.writerows(rows)
    return subprocess.run([sys.executable, str(script), str(file)], text=True, capture_output=True)


def main():
    with TemporaryDirectory(prefix="paired-effect-") as temp:
        root = Path(temp)
        binary = os.environ.get("SKILL_ROUTER_BIN", "skill-router")
        with Router(binary, REPO, root / "router-cache") as router:
            data, origin = load_effect_script(router)
        script = root / "paired_change.py"
        script.write_bytes(data)
        changes = [-2, 0, 0, 1, 1, 2, 3, 4, 8, 40]
        rows = [(str(i), 80 - 3*i, 80 - 3*i + delta) for i, delta in enumerate(changes)]
        rows.append(("missing", "", 101))
        output = run_csv(script, root, rows)
        output.check_returncode()
        result = json.loads(output.stdout)
        expected = {"complete_pairs": 10, "incomplete_pairs_excluded": 1, "zero_changes": 2,
                    "median_change": 1.5, "lower": 0, "upper": 8, "endpoint_rank": 2,
                    "coverage_lower_bound": 1002 / 1024, "confidence": 0.95}
        if result != expected:
            raise AssertionError(f"paired change or median interval incorrect: {result}")
        result = run_csv(script, root, rows[:5])
        result.check_returncode()
        small = json.loads(result.stdout)
        if small["lower"] is not None or small["upper"] is not None:
            raise AssertionError("five pairs cannot provide a finite two-sided 95% order-statistic interval")
        duplicate = run_csv(script, root, rows + [rows[0]])
        if duplicate.returncode == 0 or "repeated person ID" not in duplicate.stderr:
            raise AssertionError("repeat observations from one person were accepted as independent pairs")
        print(f"{origin} produced median change +1.5 and two-sided 95% interval [0, 8] "
              f"for ten people, including two zero changes. Minimum coverage {1002/1024:.2%}.")


if __name__ == "__main__":
    main()
