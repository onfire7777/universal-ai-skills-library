"""Route ordinary research and newsletter requests, then verify the generated files offline."""

import argparse
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
import hashlib
import html
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "breadth"))
from evaluate import Router  # Reuse the real MCP session and the complete canonical checkout.

CASES = {
    "history": ("deep-research", "templates/historical-evidence-map.md",
                "Investigate the disputed story about when delegates signed the Declaration of Independence. "
                "Build a historical evidence map that distinguishes firsthand testimony and later accounts. "
                "Weigh the competing records and say what we still cannot establish."),
    "email": ("email-marketing", "templates/legacy-launch.html",
              "Make a launch newsletter for members of a lending library. Older Outlook inboxes should show one "
              "column with readable text, one reservation button and a working way to opt out at the bottom."),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def fill(template, values):
    slots = set(re.findall(r"{{([a-z_]+)}}", template))
    require(slots == set(values), f"Template slots changed: {slots ^ set(values)}")
    return re.sub(r"{{([a-z_]+)}}", lambda m: values[m[1]], template)


def call(router, name, args):
    result = router.rpc("tools/call", {"name": name, "arguments": args})
    if result.get("isError"):
        raise RuntimeError(result["content"][0]["text"])
    return json.loads(result["content"][0]["text"])


def load_task(router, name, out):
    skill, asset, prompt = CASES[name]
    natural = router.plan({"prompt": prompt})
    save(out / "natural-plan.json", natural)
    candidates = [e for s in natural["stages"] for c in s["contributions"] if c["skill"] == skill
                  and c["status"] != "blocked" for e in c["elements"]]
    # Natural routing must identify the usable procedure or its template.
    chosen = next((e for e in candidates if asset in e.get("references", []) or e["file"] == asset), None)
    require(chosen, f"The natural {name} plan did not select a section delivering {asset}.")
    # The last instruction is a second task: weigh accounts or prepare the inbox layout.
    followup = natural["stages"][-1]
    methods = [c for c in followup["contributions"] if c["status"] != "blocked"]
    title, incompatible = (
        ("Grade historical source quality and identify gaps", "impeccable") if name == "history"
        else ("Send-ready HTML newsletters for legacy mail clients", "image-to-code-skill")
    )
    operation = next((e for c in methods if c["skill"] == skill for e in c["elements"] if e["title"] == title), None)
    require(operation and len(natural["stages"]) >= 2, f"Follow-up did not select {title}: {followup['requirement']['text']}")
    require(not any(c["skill"] == incompatible for c in methods), f"Follow-up selected an incompatible medium: {incompatible}")
    locators = [{k: e[k] for k in ("skill", "file", "startLine", "endLine", "digest")}
                for e in ([chosen] if chosen == operation else [chosen, operation])]
    checks = (["source-records", "qualified-judgment"] if name == "history" else ["layout", "delivery-links"])
    plan = router.plan({"prompt": prompt, "requirements": [
        {"id": name, "kind": "verification", "text": prompt, "selection": "explicit", "elements": locators,
         "checks": [{"id": check, "text": check.replace("-", " "), "evidenceKind": "test"} for check in checks]}
    ]})
    require(not plan.get("gaps"), plan.get("gaps"))
    contribution = plan["stages"][0]["contributions"][0]
    loaded = call(router, "workflow_load", {"plan": plan, "stage": name, "contribution": contribution["id"]})
    require(not loaded.get("gaps"), loaded.get("gaps"))
    source = loaded["contributions"][0]
    base = REPO / "skills" / skill
    require(source["body"] == (base / "SKILL.md").read_text(encoding="utf-8"), "Incomplete entrypoint")
    require(source.get("receipt"), "Missing full-load receipt")
    read_files, assets = [], {}
    for a in source["assets"]:
        if a.get("path"):
            content = Path(a["path"]).read_bytes()
            read_files.append(a["file"])
        else:
            content = a.get("body", "").encode("utf-8")
        require(content == (base / a["file"]).read_bytes() and hashlib.sha256(content).hexdigest() == a["digest"],
                f"Asset delivery mismatch: {a['file']}")
        assets[a["file"]] = content
    template = assets[asset].decode("utf-8")
    record = {"contribution": contribution["id"], "receipt": source["receipt"], "readFiles": read_files,
              "elements": [f"{e['file']}#L{e['startLine']}-L{e['endLine']}" for e in contribution["elements"]]}
    revision = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    save(out / "source.json", {"locators": locators, "checkoutRevision": revision,
                               "entrypointSHA256": hashlib.sha256(source["body"].encode()).hexdigest(),
                               "template": asset, "templateSHA256": hashlib.sha256(assets[asset]).hexdigest()})
    save(out / "execution-plan.json", plan)
    return template, plan, record, checks


def confirm_review(router, out, plan, record, checks, observations, negative):
    def evidence(i, observation, outcome):
        reference, message = observation
        return {"kind": "test", "outcome": outcome, "checks": [checks[i]],
                "reference": reference, "observation": message}
    all_evidence = [evidence(i, observation, "passed") for i, observation in enumerate(observations)]
    for label, entries, expected in [
        ("missing", all_evidence[:1], False),
        ("failed", [all_evidence[0], evidence(1, negative, "failed")], False),
        ("complete", all_evidence, True),
    ]:
        rec = dict(record, status="verified" if all(e["outcome"] == "passed" for e in entries) else "applied", evidence=entries)
        review = call(router, "workflow_review", {"plan": plan, "records": [rec]})
        save(out / f"review-{label}.json", review)
        require(review["complete"] == expected, f"Unexpected {label} review: {review}")
        require([c["satisfied"] for c in review["stages"][0]["checks"]] == [True, expected], checks)


# These are explicit judgments about the supplied packet, not inferred by a string classifier.
APPRAISALS = {
    "JEF": ("supports in part", "Limited. A participant describes signing but the retrospective account does not identify the sheet."),
    "J19": ("contradicts", "Strong for chronology. The order concerns the future engrossed parchment, not individual attendance."),
    "A02": ("contradicts", "Strong for the signing proceeding. The journal gives no delegate-by-delegate signing dates."),
    "MCK": ("qualifies", "Independent about his own later signature. His 1796 letter is retrospective and cannot date other signatures."),
    "NAR": ("context", "The archivists interpret the journal; their account adds no independent signing witness."),
}


def build_history(template, packet):
    rows = []
    for item in packet["records"]:
        side, reason = APPRAISALS[item["id"]]
        finding = item["observation"] + (f' “{item["excerpt"]}”' if item["excerpt"] else "")
        rows.append(f"| {item['id']} [{item['author']}, {item['date']}]({item['url']}) · {item['locator']} "
                    f"| {item['kind']} · {item['family']} | {finding} | {side} | {reason} |")
    return fill(template, {
        "claim_title": "When was the surviving Declaration signed?", "claim": packet["claim"], "source_rows": "\n".join(rows),
        "judgment": "High confidence that the surviving parchment was signed after July 4. Congress ordered its preparation on July 19 and recorded signing on August 2. McKean independently separates his own vote and signature. Jefferson supports an earlier signing without identifying the parchment.",
        "gap": "This packet cannot establish the precise day each delegate signed or whether a different sheet received signatures on July 4.",
        "next_record": "Seek dated delegate diaries or letters identifying the sheet and the act of signing, then compare their provenance with the congressional entries.",
    })


def check_history(path, packet):
    report = path.read_text(encoding="utf-8")
    rows = [s.split(" | ") for s in report.splitlines() if re.match(r"^\| (JEF|J19|A02|MCK|NAR) ", s)]
    require(len(rows) == len(packet["records"]), "A source was lost or duplicated")
    by_id = {r[0].split()[1]: r for r in rows}
    for source in packet["records"]:
        row = by_id[source["id"]]
        require(source["url"] in row[0] and source["locator"] in row[0], "Missing source location")
        require(row[1] == f"{source['kind']} · {source['family']}", "False source classification or independence")
        require(source["observation"] in row[2] and source["excerpt"] in row[2], "Source finding or passage changed")
        require(row[3] == APPRAISALS[source["id"]][0] and len(row[4].split()) > 6, "Missing bearing or limitation")
    require(by_id["J19"][1] == by_id["A02"][1] and "congress-journal" in by_id["NAR"][1],
            "Repeated journal evidence counted as independent")
    judgment = report.partition("## Judgment\n")[2].partition("## Open question\n")[0]
    require(all(s in judgment for s in ["after July 4", "July 19", "August 2", "McKean", "Jefferson"]),
            "Judgment omits the chronology or counter-witness")
    require("precise day each delegate" in report.partition("## Open question\n")[2] and
            "diaries or letters" in report.partition("## Next record to consult\n")[2], "Uncertainty or next source missing")
    return [("historical-evidence-map.md", "Five cited rows preserve the packet's dates, excerpts, classification and source families."),
            ("historical-evidence-map.md#judgment", "The judgment distinguishes adoption from signing, keeps contrary testimony and identifies the unresolved dates.")]


BRIEF = {"brand": "Elm Street Lending Library", "headline": "Reserve the new repair kits", "offer": "Borrow a repair kit for seven days. Members can reserve one from the new collection.",
         "cta_label": "Reserve a repair kit", "cta_url": "https://library.example/reservations/repair-kits",
         "sender_address": "Elm Street Lending Library, 18 Elm Street", "unsubscribe_url": "https://members.example/unsubscribe/member-42"}


class InspectEmail(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self.links, self.comments, self.text, self.styles, self.tags = [], [], [], [], [], []
        self.open_tables, self.open_cells = [], []
        self.link_tables, self.link_cells = [], []
        self.link_depth = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append(tag)
        self.styles.append(attrs.get("style", ""))
        if tag == "table":
            self.tables.append(attrs)
            self.open_tables.append(attrs)
        if tag == "td":
            self.open_cells.append([])
        if tag == "a":
            self.links.append([attrs.get("href"), ""])
            self.link_tables.append(tuple(self.open_tables))
            self.link_cells.append(self.open_cells[-1] if self.open_cells else [])
            self.link_depth = True

    def handle_endtag(self, tag):
        if tag == "a":
            self.link_depth = False
        if tag == "td" and self.open_cells:
            self.open_cells.pop()
        if tag == "table" and self.open_tables:
            self.open_tables.pop()

    def handle_data(self, text):
        self.text.append(text)
        if self.open_cells:
            self.open_cells[-1].append(text)
        if self.link_depth:
            self.links[-1][1] += text

    def handle_comment(self, data):
        self.comments.append(data)


def build_email(template):
    body = fill(template, {k: html.escape(v, quote=True) for k, v in BRIEF.items()})
    msg = EmailMessage()
    msg["Subject"] = BRIEF["headline"]
    msg["From"] = "Library <newsletter@library.example>"
    msg["To"] = "member@example.org"
    msg.set_content(f"{BRIEF['headline']}\n\n{BRIEF['offer']}\n\n{BRIEF['cta_label']}: {BRIEF['cta_url']}\n\n"
                    f"{BRIEF['sender_address']}\nUnsubscribe: {BRIEF['unsubscribe_url']}\n")
    msg.add_alternative(body, subtype="html")
    return msg


def check_email(path):
    msg = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
    require(msg.get_content_type() == "multipart/alternative", "Plain-text alternative is absent")
    body = msg.get_body(preferencelist=("html",)).get_content()
    plain = msg.get_body(preferencelist=("plain",)).get_content()
    doc = InspectEmail()
    doc.feed(body)
    require(len(doc.tables) >= 3 and all(t.get("role") == "presentation" for t in doc.tables), "Missing presentation tables")
    require(any(t.get("width") == "100%" and t.get("align") == "center" and "max-width:600px" in t.get("style", "")
                for t in doc.tables), "Centered fluid content table missing")
    mso = InspectEmail()
    mso.feed(re.sub(r"<!--\[if mso\]>(.*?)<!\[endif\]-->", r"\1", body, flags=re.I | re.S))
    require(len(mso.link_tables) == 2 and not mso.open_tables and
            all(any(t.get("width") == "600" and t.get("role") == "presentation" and t.get("align") == "center"
                    for t in parents) for parents in mso.link_tables), "Outlook width fallback missing")
    require(not ({"script","iframe","svg"} & set(doc.tags)) and
            not re.search(r'display\s*:\s*(?:inline-)?(?:grid|flex)|var\(', " ".join(doc.styles)), "Browser-only dependency in the layout")
    require(BRIEF["headline"] in "".join(doc.text) and BRIEF["offer"] in "".join(doc.text), "Message depends on images")
    require(doc.links == [[BRIEF["cta_url"], BRIEF["cta_label"]], [BRIEF["unsubscribe_url"], "Unsubscribe"]],
            "Incorrect CTA, duplicate action or broken opt-out")
    require(BRIEF["sender_address"] in "".join(doc.link_cells[1]), "Opt-out missing from address footer")
    require(all(plain.count(BRIEF[k]) == 1 for k in ["cta_url","unsubscribe_url","sender_address","offer"]), "Plain-text delivery differs")
    require("{{" not in body, "Unfilled template token")
    return [("launch.eml#html", "Decoded the MIME message, found the centered fluid tables, 600px Outlook fallback and readable offer."),
            ("launch.eml#links", "One reservation CTA and one footer opt-out match the plain-text destinations and supplied brief.")]


def expect_rejection(check, reason):
    try:
        check()
    except ValueError as exc:
        require(reason in str(exc), f"Verifier failed for the wrong reason: {exc}")
        return str(exc)
    raise ValueError("The verifier accepted the deliberately incorrect artifact")


def check_browser(chrome, folder, body):
    # Frames give headless Chromium a true 320px document viewport, even when its
    # outer desktop window has a larger minimum width. The EML stays script-free.
    unstyled = re.sub(r'\s+style="[^"]*"', "", body, flags=re.I)
    views = [(320, body), (840, body), (320, unstyled)]
    frames = [f'<iframe width="{width}" height="750" srcdoc="{html.escape(content, quote=True)}"></iframe>'
              for width, content in views]
    probe = folder / "browser-check.html"
    probe.write_text("""<!doctype html><html><body>""" + "".join(frames) + """
<pre id="observations"></pre><script>
window.addEventListener("load", () => {
  const data = Array.from(document.querySelectorAll("iframe"), frame => {
    const doc = frame.contentDocument;
    const table = doc.querySelector('table[align="center"][width="100%"]');
    const rect = table.getBoundingClientRect();
    const links = Array.from(doc.links, a => ({text:a.textContent.trim(), width:a.getBoundingClientRect().width}));
    return { viewport: doc.documentElement.clientWidth, scroll: doc.documentElement.scrollWidth,
             left: rect.left, right: rect.right, width: rect.width, links };
  });
  document.getElementById("observations").textContent = JSON.stringify(data);
});
</script></body></html>""", encoding="utf-8")
    with TemporaryDirectory(prefix="email-render-") as profile:
        result = subprocess.run([chrome, "--headless", "--disable-background-networking", "--disable-gpu",
                                 "--no-sandbox", f"--user-data-dir={profile}", "--virtual-time-budget=2000",
                                 "--dump-dom", probe.as_uri()], capture_output=True, text=True, timeout=45)
    require(result.returncode == 0, "Chromium failed: " + result.stderr[-300:])
    marked = re.search(r'<pre id="observations">(.*?)</pre>', result.stdout, re.S)
    require(marked and marked[1], "Missing in-frame layout measurements")
    data = json.loads(html.unescape(marked[1]))
    require(len(data) == len(views), "Missing browser condition")
    for (width, _), v in zip(views, data):
        require(v["viewport"] == width and v["scroll"] <= width and 0 <= v["left"] < v["right"] <= width,
                f"Horizontal overflow or wrong viewport: {v}")
        require([a["text"] for a in v["links"]] == [BRIEF["cta_label"], "Unsubscribe"] and
                all(a["width"] > 0 for a in v["links"]), "Links were not visible")
    require(abs(data[1]["width"] - 600) < 1 and abs(data[1]["left"] - (840 - data[1]["right"])) < 1,
            f"Desktop column was not centered at 600px: {data[1]}")
    save(folder / "browser-measurements.json", data)


def run(router, out, chrome):
    for name in CASES:
        folder = out / name
        folder.mkdir()
        template, plan, record, checks = load_task(router, name, folder)
        if name == "history":
            packet = json.loads((HERE / "historical_source_packet.json").read_text())
            report = build_history(template, packet)
            path = folder / "historical-evidence-map.md"
            path.write_text(report, encoding="utf-8")
            observed = check_history(path, packet)
            broken = folder / "incorrect-signing-map.md"
            broken.write_text(report.replace("High confidence that the surviving parchment was signed after July 4.",
                                             "High confidence that everyone signed on July 4."), encoding="utf-8")
            rejected = expect_rejection(lambda: check_history(broken, packet), "Judgment omits")
            derivative = folder / "double-counted-source.md"
            derivative.write_text(report.replace("secondary · congress-journal", "primary · independent witness"), encoding="utf-8")
            expect_rejection(lambda: check_history(derivative, packet), "False source classification")
        else:
            message = build_email(template)
            path = folder / "launch.eml"
            path.write_bytes(message.as_bytes(policy=policy.SMTP))
            body = message.get_body(preferencelist=("html",)).get_content()
            (folder / "launch.html").write_text(body, encoding="utf-8")
            observed = check_email(path)
            if chrome:
                check_browser(chrome, folder, body)
                observed[0] = ("browser-measurements.json + launch.eml",
                               observed[0][1] + " Chromium rendered a 320px and 840px viewport and preserved readable links with styles removed.")
            broken = folder / "unusable-opt-out.eml"
            bad = message.get_body(preferencelist=("html",))
            bad.set_content(body.replace(BRIEF["unsubscribe_url"], "#"), subtype="html")
            broken.write_bytes(message.as_bytes(policy=policy.SMTP))
            rejected = expect_rejection(lambda: check_email(broken), "broken opt-out")
            broken_layout = folder / "incorrect-outlook-width.eml"
            bad.set_content(body.replace('width="600"', 'width="900"'), subtype="html")
            broken_layout.write_bytes(message.as_bytes(policy=policy.SMTP))
            expect_rejection(lambda: check_email(broken_layout), "Outlook width fallback missing")
        confirm_review(router, folder, plan, record, checks, observed, (broken.name, rejected))
        print(f"{name}: natural route, full template, artifact, independent checks, and negative control passed.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--router", default=os.environ.get("SKILL_ROUTER_BIN", "skill-router"))
    parser.add_argument("--cache", type=Path, help="Reuse the derived workflow index")
    parser.add_argument("--output", type=Path, help="Preserve evidence, full source locations, artifacts and reviews")
    parser.add_argument("--chrome", help="Chromium binary for rendering (auto-detected when installed).")
    args = parser.parse_args()
    chrome = args.chrome or os.environ.get("CHROME_BIN") or shutil.which("google-chrome") or shutil.which("chromium")
    mac_chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if not chrome and mac_chrome.is_file():
        chrome = str(mac_chrome)
    if not chrome:
        print("Chromium unavailable. Static email and MIME checks will run; browser rendering is unverified.")

    with TemporaryDirectory(prefix="research-email-") as scratch:
        out = (args.output or Path(scratch) / "results").resolve()
        out.mkdir(parents=True, exist_ok=True)
        require(not any((out / n).exists() for n in CASES), "Use an output directory without prior case artifacts")
        with Router(args.router, REPO, args.cache or Path(scratch) / "cache") as router:
            run(router, out, chrome)


if __name__ == "__main__":
    main()
