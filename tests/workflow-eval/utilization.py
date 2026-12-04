"""Exercise plain-language routing and verified execution through the public workflow APIs."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import wave

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "breadth"))
from evaluate import Router


def selected(plan):
    return [(stage, c) for stage in plan["stages"] for c in stage["contributions"]
            if c["status"] != "blocked"]


def exercise_audio(call, directory):
    prompt = ("Measure the integrated loudness in LUFS of this WAV file. "
              "I only need the measured value. Do not normalize, resample, transcribe, or write a new audio file.")
    plan = call("plan", {"prompt": prompt})
    choices = selected(plan)
    assert choices and {c["skill"] for _, c in choices} == {"tone"}, choices
    stage, contribution = next((s, c) for s, c in choices if any(
        e["file"].endswith("game-audio-practices.md") for e in c["elements"]))
    assert any(t["name"] == "ffmpeg" and t["visibility"] == "visible"
               for t in contribution["toolReadiness"]["operations"])
    assert contribution["toolReadiness"]["state"] == "ready"
    addresses = contribution.get("procedureLines") or []
    assert addresses, "A read-only method needs a source line showing the permitted operation"
    assert all(e["title"] not in {"7. Complete Processing Pipeline Script", "JSFXR (Local Procedural SFX)"}
               for e in contribution["elements"])
    args = {"plan": plan, "stage": stage["requirement"]["id"], "contribution": contribution["id"]}
    first = call("load", args)["contributions"][0]
    asset = next(a for a in first["assets"] if a["file"].endswith("game-audio-practices.md"))
    assert "loudnorm=print_format=json -f null -" in asset["body"]
    repeat = call("load", {**args, "previousLoads": [
        {"contribution": contribution["id"], "receipt": first["receipt"]}]})["contributions"][0]
    assert repeat["entrypointReused"] and repeat["receipt"] == first["receipt"]
    assert any(a["file"] == asset["file"] and a.get("reused") for a in repeat["assets"])
    pending = call("review", {"plan": plan, "records": []})
    assert not pending["complete"]

    fixture = directory / "tone.wav"
    with wave.open(str(fixture), "wb") as stream:
        stream.setparams((1, 2, 48000, 0, "NONE", ""))
        stream.writeframes(b"".join(struct.pack("<h", round(4096 * math.sin(2 * math.pi * 440 * n / 48000)))
                                    for n in range(48000 * 3)))
    before = hashlib.sha256(fixture.read_bytes()).hexdigest()
    result = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", fixture.name, "-af",
                             "loudnorm=print_format=json", "-f", "null", "-"],
                            cwd=directory, capture_output=True, text=True, check=True)
    measured = float(json.loads(re.search(r'\{\s*"input_i".*?\}', result.stderr, re.S).group())["input_i"])
    assert -35 < measured < -15
    assert before == hashlib.sha256(fixture.read_bytes()).hexdigest()
    assert list(directory.iterdir()) == [fixture]
    # Link the observation to the specific source method executed on this input.
    method = next(e for e in contribution["elements"] if e["file"] == asset["file"] and
                  "loudness analysis" in e["title"].lower())
    pin = {k: method[k] for k in ("skill", "file", "startLine", "endLine", "digest")}
    requirement = {"id": "measure", "kind": "verification", "text": "Measure integrated WAV loudness in LUFS",
                   "selection": "explicit", "skills": [contribution["skill"]], "elements": [pin],
                   "inputs": {"tone.wav": before},
                   "checks": [{"id": "read-only-lufs", "text": "Measure the input and preserve its bytes.",
                               "evidenceKind": "test"}]}
    verified_plan = call("plan", {"prompt": prompt, "requirements": [requirement]})
    verified = call("load", {"plan": verified_plan, "stage": "measure"})["contributions"]
    assert len(verified) == 1
    entry = verified[0]
    record = {"contribution": entry["id"], "status": "verified", "receipt": entry["receipt"],
              "elements": entry["elements"],
              "evidence": [{"kind": "test", "checks": ["read-only-lufs"],
                            "reference": "tone.wav sha256 " + before,
                            "observation": f"Measured {measured} LUFS with null output and identical input bytes.",
                            "outcome": "passed"}]}
    assert call("review", {"plan": verified_plan, "records": [record]})["complete"]
    replacement = {**requirement, "inputs": {"tone.wav": "replacement revision"}}
    revised = call("plan", {"prompt": prompt, "requirements": [replacement]})
    assert not call("review", {"plan": revised, "records": [record]})["complete"]
    return {"inputLUFS": measured, "inputSHA256": before, "outputFiles": 0, "reviewed": True}


def exercise_planning(call):
    intake = call("plan", {"prompt": "I need to reconcile a supplier statement with our ledger, but neither file "
                          "is attached. List the inputs and matching fields you need before you can start. "
                          "Stop after that list."})
    assert intake.get("gaps") and not selected(intake), intake
    subtitles = call("plan", {"prompt": "I already have subtitles.srt. Import its cue text and timings into "
                             "Remotion captions, then display those same cues over my video in sync. "
                             "Keep the existing subtitle text."})
    display = next(s for s in subtitles["stages"] if "display" in s["requirement"]["text"].lower())
    assert display["requirement"].get("dependsOn")
    matches = [e for c in display["contributions"] for e in c["elements"]
               if e["file"].endswith("display-captions.md") and e["title"] == "Rendering with Sequences"]
    assert matches, display
    return {"clarificationStages": len(intake["stages"]), "captionSection": matches[0]["title"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--surface", choices=["cli", "mcp"], required=True)
    parser.add_argument("--repo", type=Path, default=HERE.parents[1])
    parser.add_argument("--binary", default=os.environ.get("SKILL_ROUTER_BIN", "skill-router"))
    parser.add_argument("--cache", type=Path)
    args = parser.parse_args()
    if not shutil.which("ffmpeg"):
        parser.error("The audio execution fixture requires ffmpeg on PATH.")
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        audio = directory / "audio"
        audio.mkdir()
        router = Router(args.binary, args.repo, (args.cache or directory / "cache").resolve())
        router.env["SKILL_ROUTER_SKILLS_SH"] = "0"
        if args.surface == "cli":
            def call(verb, req):
                command = [router.binary, "skills", "workflow", verb, "--request", "-"]
                packet = subprocess.run(command, input=json.dumps(req), cwd=router.repo, env=router.env,
                                        capture_output=True, text=True, check=True, timeout=240)
                return json.loads(packet.stdout)
            output = {"plans": exercise_planning(call), "audio": exercise_audio(call, audio)}
        else:
            with router:
                def call(verb, req):
                    packet = router.rpc("tools/call", {"name": "workflow_" + verb, "arguments": req})
                    assert not packet.get("isError"), packet["content"][0]["text"][:500]
                    return json.loads(packet["content"][0]["text"])
                output = {"plans": exercise_planning(call), "audio": exercise_audio(call, audio)}
        print(json.dumps({"surface": args.surface, **output}, indent=2))


if __name__ == "__main__":
    main()
