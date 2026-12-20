# Project health audit ("what else is missing / what can we improve")

Recipe for auditing the user's OWN repo beyond a single feature. The audit is
read-only: no commits, no dependency syncs, no regenerated reports. The output
is the complete list of findings, grouped by area and numbered, in which every
item carries a number you verified.

## 0. Re-pin state before every answer

A repo audited earlier in the session (or described in a compaction summary)
has usually moved: other agents commit, history gets rewritten, branches
disappear, bugs get fixed. Quoting old findings is the fastest way to be wrong.

```bash
git -C <repo> worktree list
# per worktree:
git -C <wt> status -sb | head -1; git -C <wt> log -3 --format='%h %cI %s'; git -C <wt> status --porcelain | wc -l
git -C <repo> ls-remote origin | grep refs/heads     # what is actually pushed
git -C <repo> reflog -5 --format='%h %ci %gs'        # did a commit land while you were reading
ps -Ao pid,etime,command | grep '<repo path>' | grep -v grep   # other agents, test runs
lsof -a -p <pid> -d cwd                               # which worktree that process is in
```

- While the tree has staged or uncommitted work, read committed state with
  `git show <sha>:path` and `git grep <pattern> <sha> -- <path>`, so a
  half-finished change is not reported as the project's state.
- Run `git rev-parse HEAD` again just before writing. If it moved, re-check
  every fact that came from the working tree.
- When earlier findings are now fixed, the answer opens by saying the earlier
  list is out of date and what changed.

## 1. CI and test health

Commands for run history, per-job conclusions and splitting failed logs by job
are in the github skill, `references/ci-troubleshooting.md` ("Multi-job runs
and CI history"). Report: last green run, how many of the recent runs passed,
and the failing test ids per job at the newest commit.

Classify every failure before calling it a bug:

| Kind | How to tell | Report as |
|---|---|---|
| Product bug | The assertion on the behaviour under test fails | What breaks for a user, in plain words |
| Vacuous test | It fails at its own control/sanity assertion ("own marker is present", "the pair really did contest") | "This test currently proves nothing about X" — not a leak or violation |
| Runner-only | Error names the CI environment (sandbox cannot create a namespace, missing service) | Not reproducible locally; say so |
| Candidate stale fixture | Reference/golden output differs after a change | Investigate the delta; regenerate only after the intended semantics are independently verified |

Read the failing line in the test source before choosing the kind; the
assertion message alone often reads like the opposite of what failed.

Check branch triggers, pull-request runs and manual runs, then match their
head SHA to the candidate. A branch absent from `on.push.branches` has no
push-triggered coverage; that alone does not prove its commit was never tested.

Record the suite's summary line too (passed, skipped, deselected, duration).
Hundreds of skipped or deselected tests are a finding of their own: list what
gates them.

### Verifying locally

- Run only the previously failing files against the newest commit, in the
  background, into a log that ends with `echo EXIT=$?`. Read the log
  afterwards. Never pipe the run straight into `grep`: a command that failed
  to start then prints nothing, which looks like "no failures".
- Use the repo's existing virtualenv binary (`.venv/bin/python -m pytest`)
  with `-p no:cacheprovider` and `PYTHONDONTWRITEBYTECODE=1`, so the audit
  neither re-syncs dependencies nor leaves files in a checkout someone else
  is working in.
- Check a test file for write modes (`grep -n 'write_bytes\|write_text\|environ'`)
  before running reference-output tests in the user's checkout.

### Locating a stalled quiet run

A `-q` run that stops printing gives no test name. Count result characters
against the per-file collection counts:

```python
import re
res = ''.join(c for c in re.sub(r'\[ *\d+%\]', '', open(LOG).read()) if c in '.FEsxX')
# `pytest --collect-only -q` prints node ids or `path: N` lines depending on
# the project's addopts; build [(file, count), ...] from whichever appears.
acc = 0
for f, n in counts:
    for i, c in enumerate(res[acc:acc + n]):
        if c in 'FE': print('failed in', f)
    if acc <= len(res) < acc + n: print('stuck in', f, 'at test', len(res) - acc)
    acc += n
```

A killed or stalled run gives a partial count only. Say "N of M ran" and take
the full failure list from CI instead of extrapolating.

## 2. Claims versus code

- **README results table vs the report it links.** They drift in both
  directions; a regenerated report beside an unchanged README is common.
- **Commit message vs call sites.** For each thing the message says was added
  or wired, `git grep -n 'Symbol' <sha> -- src | grep -v <defining file>`.
  A class with no caller was added, not wired.
- **Counts and names in docs vs the registry.** Import the registry with the
  repo's interpreter and count it
  (`.venv/bin/python -c 'from pkg.mod import REGISTRY; print(len(REGISTRY))'`);
  a regex over the source file miscounts entries that are built or extended
  programmatically. Then check each item the docs name against the registry's
  names, since a doc can list a command that was never added.
- **Old baseline numbers in docs.** A weakness recorded months ago may be
  fixed. When the repo ships the measuring script and the data is already
  local, re-run it on the development split with its output in scratch. First
  grep the script for other writes or an attempts ledger, and never run the
  held-out split, which spends it. A figure that cannot be re-run is quoted
  with its month.
- **The project's own limitation notes are the primary source for what is
  unproven.** `grep -n -iE 'not claimed|does not establish|limitation|single-seed|remaining'`
  over eval READMEs, coverage notes and validation docs, then read the hits in
  full. Cite them as "the repo's own docs say", separate from what you ran.

## 3. Evaluation provenance

- **Commit stamp vs executed source.** Compare the recorded revision, dirty
  state, source fingerprints and run times. Generation before the report's
  commit is normal when that commit merely adds results; it is not proof of
  a wrong stamp. Check whether runtime changes were uncommitted during the
  run and whether the recorded source reproduces it. Require start/end source
  fingerprints for long runs, including relevant untracked files and excluding
  generated outputs; a HEAD stamp alone misses edits during execution.
- **Metric jumps in the commit that re-scored held-out.** Diff the dev and
  held-out report JSON between the two commits. A metric that lands just under
  its target on held-out, in the same commit that changed the formula, means
  that split is spent for that metric. State the numbers and that intent
  cannot be determined from the repo; do not accuse.
- **Hand-set constants vs fitted parameters.** Read the function behind the
  improved metric. Literal multipliers and caps are tuning, whatever the
  commit calls them.
- **Saturation.** If the gate's own diagnostic says it is at ceiling, it
  cannot rank further improvements; recommend a harder fresh set.
- **Reference outputs regenerated with the behaviour change.** Review the
  semantic delta and independent assertions before accepting new goldens.
  Co-changing engine and golden files is a review risk, not proof the tests
  are useless; determine whether an independent oracle justified the update.
- **Headline configuration.** Read the run summary for prompt tokens per
  question, reasoning effort and embedding model. A score produced with the
  most expensive setup needs a default or cheap configuration reported beside
  it, and a large per-question context is itself a finding.
- **Speed and scale evidence.** Check the date and corpus size of committed
  latency reports (`ls -t`, `generated_at`, document count) and read scale
  receipts for flags such as `measured = False`. A months-old report on a
  dozen documents means there is no current speed evidence.
- **Evidence a reader can open.** `git grep -l '/Users/' -- '*.md' | wc -l`
  finds docs citing local or temp paths, and
  `gh repo view O/<linked repo> --json visibility` shows whether a repo the
  README sends readers to is private.

## 4. Does the headline feature pay for itself

- **Three arms, read correctly.** Compare learning on, memory frozen and no
  memory on matched setup and evaluation tasks. On beating off measures a
  memory advantage, not incremental learning; on beating frozen is the
  relevant learning contrast. Report small or single-seed differences as
  observations, not established benefit or regression; use paired uncertainty
  and preregistered acceptance criteria for stronger claims.
- **Seeds and budget.** Preserve raw successes and denominators. A run below
  the training prerequisites is unsupported, not evidence the mechanism is
  missing or broken. Keep promotion gates intact and increase the diagnostic
  budget rather than weakening them to obtain a pass.
- **Real use.** Date and scope telemetry snapshots. Zero credit rows establishes
  no recorded credit in that inspected path at that time; it does not prove
  every learning path is inactive or that the current store still has none.
  Do not access private stores solely to update an audit without permission.
- **Benchmark receipts.** Join per-question retrieved support, answer and judge
  results before attributing misses. High aggregate retrieval with lower answer
  accuracy suggests a synthesis bottleneck, but does not locate every failure.
  Distinguish complete from partial support, stale/conflicting evidence,
  context truncation, reasoning and judge errors. A partial full-context
  baseline supports only its matched subset, not a general superiority claim.

## 5. Shipping and adoption

```bash
git merge-base --is-ancestor <last-tag> HEAD && git rev-list --count <last-tag>..HEAD   # release lag
grep -n '^name\|^version' pyproject.toml
curl -s https://pypi.org/pypi/<name>/json | python3 -c 'import sys,json; i=json.load(sys.stdin)["info"]; print(i["version"], i.get("project_urls"))'
gh api 'repos/O/R/dependabot/alerts?state=open&per_page=50' --jq '.[]|"\(.security_advisory.severity) \(.dependency.package.name)"'
```

Also check:

- Host integrations present in the repo versus actually installed in the
  host. A host plugin carrying the project's name can belong to a same-named
  different project; look at which store file and format it reads.
- What the default provider is when nothing is configured, then measure
  retrieval with those defaults before calling them weak. The provider's name
  does not settle it: a hash embedder behind strong lexical ranking can still
  score well.
- Encryption and sync, by grepping the storage engines.
- Whether install instructions work by name.
- Repository settings and community files:

```bash
gh api repos/O/R/branches/main/protection --jq '.required_status_checks.contexts'  # 404 = unprotected
gh api 'repos/O/R/secret-scanning/alerts?state=open' --jq length                   # the error text says when it is disabled
gh api 'repos/O/R/code-scanning/alerts?state=open' --jq length                     # "no analysis found" = never set up
ls SECURITY* CONTRIBUTING* CHANGELOG* 2>&1
```

## 6. Maintainability

Largest files (`wc -l | sort -rn`), parallel implementations kept in step by
hand, commits that bundle several features with regenerated benchmarks (hard
to review or bisect), and planning/state docs whose last change is old
(`git log -1 --format=%cs -- <file>`).

## 7. Answer shape

This user wants the complete list in the first answer. A digest of the top
five or six findings gets sent back for more detail and more items.

1. Opening lines: the commit checked, what changed since the last answer
   (including any earlier point that is now weaker or fixed), what you ran
   yourself, and the item numbers to do first.
2. The full list, numbered straight through across area headings so items can
   be referred to by number. Each item is a bold label plus one or two
   sentences: the verified figure, then the fix when it is not obvious.
   Several dozen items is the expected size; do not drop a verified finding
   to save space.
3. Mark every figure taken from the repo's docs with its month, and say once
   that those were not re-run. Say what could not be verified and why.
4. A small table only where the same measure is compared across arms or
   commits.
5. What you changed (normally nothing).

Cover every layer the question spans (proof of benefit, answer quality,
evaluation trust, tests and CI, speed and scale, security, shipping,
maintainability); a list limited to the first
layer examined is a narrower answer than was asked for.
