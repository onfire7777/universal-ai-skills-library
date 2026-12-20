# Repo comparison and claim audit

Recipe for "how similar are these two projects / which is better / is this
claim real". Work in `~/.hermes/cache/scratch/`; scratch is pruned after ~24h,
so re-clone rather than assume an old checkout exists.

## 1. Identify and pin

```bash
gh repo list <user> --limit 100 --json name,description,url,updatedAt   # find the user's repo
gh api repos/O/R --jq '{created_at,pushed_at,fork,parent:.parent.full_name,license:.license.spdx_id,stargazers_count}'
gh repo clone O/R ~/.hermes/cache/scratch/<name> -- --depth 30
git -C <dir> log -1 --format='%H %cI %s'
```

`fork`/`parent` answers "is it a GitHub fork" instantly. Compare declared
package names (`pyproject.toml` / `package.json`) and the registry owner
(PyPI/npm page) — a shared package name is a concrete, user-relevant collision.

First official release date: `gh api repos/O/R/releases/tags/<tag> --jq
'{name,created_at,published_at}'`; to find the first tag, open the last page of
`/releases` or sort `gh api repos/O/R/releases --paginate` by `published_at`.

## 2. Code-level resemblance

Exact blob overlap (fast, stdlib only):

```python
import subprocess
def blobs(root):
    out = subprocess.check_output(['git','-C',root,'ls-files','-s']).decode()
    return {l.split('\t',1)[1]: l.split()[1] for l in out.splitlines()}
a, b = blobs(A), blobs(B)
shared_paths = set(a) & set(b)
shared_blobs = set(a.values()) & set(b.values())   # ignore empty __init__.py
```

Then read the core modules of each (engine/storage, retrieval, consolidation)
and describe the organizing abstraction of each in one line. Report file
counts, shared paths, shared non-empty blobs, and the limit: this does not
detect rewritten/adapted code.

## 3. Feature overlap table

Rows = capability areas (capture/storage, memory types, recall, change over
time, consolidation/learning, safety/privacy, media, agent access). Columns =
"what both do" / "where they diverge". Cite README/docs/code per cell.

## 4. Wiring audit (designed vs wired)

For each headline feature symbol:

```bash
grep -rn 'SymbolName(' src/ --include=*.py | grep -v 'def SymbolName\|class SymbolName'
```

No call site outside its own module and tests ⇒ "built and tested, not used by
the running system". Also check: recorded outcome counters that nothing reads
(e.g. success counts never used for selection/retirement), and "promote"
endpoints that only flip a status field without running the gate. Projects'
own docs sometimes state "not wired" — search docs for `not wired`,
`library only`, `Status:`.

### Learning-loop audit ("does it actually learn?")

For agent-memory / self-improving systems, check five links and name the
first broken one:

1. **Act** with memory/skills/lessons in context.
2. **Outcome** from an external signal (test/exit code, user correction or
   acceptance, checkable result) — model self-grading does not count.
3. **Credit**: the outcome is linked to exactly what was used (hits + route,
   skill revision, lessons) via a receipt id.
4. **Behavior change**: that credit feeds back into ranking, skill selection/
   retirement, or lesson promotion (e.g. fusion actually accepts weights).
5. **Proof**: later *different* tasks improve vs memory-off and vs
   learning-frozen baselines, with no regression on older task families.

Stored counters that nothing reads, templated lessons, and status-flip
promotions break link 4; recall/abstention gates do not prove link 5.

### Remediation plan (closing the loop)

When the user wants a plan to make the system actually learn, follow
`learning-loop-design.md`. It covers the reuse inventory, the loop layers in
build order, the brain-mechanism design rules, and preregistered criteria.

## 5. Benchmark / score integrity

1. Reproduce: run the repo's documented command into scratch output paths and
   diff the summary JSON against the committed report.
2. Saturation: if the harness has a ceiling/non-saturation diagnostic, read it;
   a score at ceiling cannot rank improvements.
3. Held-out reuse: `gh api 'repos/O/R/commits?path=<heldout-report>'` — a
   held-out report regenerated after each tuning commit while the score climbs
   means the split no longer measures generalization, even if the dataset file
   itself never changed.
4. Template drift: grep the report generator for hard-coded verdicts or numbers
   (`grep -n 'FAIL\|0\.[0-9]\{4\}' run_*.py`); flag text that contradicts the
   table it sits beside.
5. Measurement side effects: check whether the eval runner's retrieval calls
   write to the store they measure (`grep -n 'retrieve(' eval/*.py` and look
   for `record_access` or similar defaults). Reads that bump access counts or
   salience mean later queries are scored against a store that earlier
   queries changed. Compare with the project's other runners, which often
   already pass the read-only flag.
6. Comparative claims ("supremacy", "beats X") need a same-dataset,
   same-judge head-to-head run; check the repo's own comparison doc before
   repeating a commit title.
7. For the other project's published numbers, note version measured, judge
   model, and any harness bypasses the project itself later disclosed.

## 6. Answer shape

Short verdict first, then a table, then what was verified (tests run, score
reproduced, SHAs), then what is missing and the concrete next steps. Use
grounded-citations for README/doc/code links.
