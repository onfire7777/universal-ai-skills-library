---
name: codebase-inspection
description: "Inspect codebases: LOC, comparison, claim/health audits."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [LOC, Code Analysis, pygount, Codebase, Metrics, Repository]
    related_skills: [github]
prerequisites:
  commands: [pygount]
---

# Codebase Inspection

Analyze repositories: size/composition with `pygount`, and — for "is X a copy of
mine / which is better / does feature Y actually work" questions — a
repo-vs-repo comparison and claim audit (see the section at the end).

## When to Use

- User asks for LOC (lines of code) count
- User wants a language breakdown of a repo
- User asks about codebase size or composition
- User wants code-vs-comment ratios
- General "how big is this repo" questions
- User asks how similar two projects are, whether one copied the other, which
  is better, or whether a repo's claimed features/scores are real
- After such an audit, user wants a plan to make the system actually do what
  it claims (for example, learn from outcomes)
- User asks what else is missing from their project or how to improve it

## Prerequisites

```bash
pip install --break-system-packages pygount 2>/dev/null || pip install pygount
```

## 1. Basic Summary (Most Common)

Get a full language breakdown with file counts, code lines, and comment lines:

```bash
cd /path/to/repo
pygount --format=summary \
  --folders-to-skip=".git,node_modules,venv,.venv,__pycache__,.cache,dist,build,.next,.tox,.eggs,*.egg-info" \
  .
```

**IMPORTANT:** Always use `--folders-to-skip` to exclude dependency/build directories, otherwise pygount will crawl them and take a very long time or hang.

## 2. Common Folder Exclusions

Adjust based on the project type:

```bash
# Python projects
--folders-to-skip=".git,venv,.venv,__pycache__,.cache,dist,build,.tox,.eggs,.mypy_cache"

# JavaScript/TypeScript projects
--folders-to-skip=".git,node_modules,dist,build,.next,.cache,.turbo,coverage"

# General catch-all
--folders-to-skip=".git,node_modules,venv,.venv,__pycache__,.cache,dist,build,.next,.tox,vendor,third_party"
```

## 3. Filter by Specific Language

```bash
# Only count Python files
pygount --suffix=py --format=summary .

# Only count Python and YAML
pygount --suffix=py,yaml,yml --format=summary .
```

## 4. Detailed File-by-File Output

```bash
# Default format shows per-file breakdown
pygount --folders-to-skip=".git,node_modules,venv" .

# Sort by code lines (pipe through sort)
pygount --folders-to-skip=".git,node_modules,venv" . | sort -t$'\t' -k1 -nr | head -20
```

## 5. Output Formats

```bash
# Summary table (default recommendation)
pygount --format=summary .

# JSON output for programmatic use
pygount --format=json .

# Pipe-friendly: Language, file count, code, docs, empty, string
pygount --format=summary . 2>/dev/null
```

## 6. Interpreting Results

The summary table columns:
- **Language** — detected programming language
- **Files** — number of files of that language
- **Code** — lines of actual code (executable/declarative)
- **Comment** — lines that are comments or documentation
- **%** — percentage of total

Special pseudo-languages:
- `__empty__` — empty files
- `__binary__` — binary files (images, compiled, etc.)
- `__generated__` — auto-generated files (detected heuristically)
- `__duplicate__` — files with identical content
- `__unknown__` — unrecognized file types

## Pitfalls

1. **Always exclude .git, node_modules, venv** — without `--folders-to-skip`, pygount will crawl everything and may take minutes or hang on large dependency trees.
2. **Markdown shows 0 code lines** — pygount classifies all Markdown content as comments, not code. This is expected behavior.
3. **JSON files show low code counts** — pygount may count JSON lines conservatively. For accurate JSON line counts, use `wc -l` directly.
4. **Large monorepos** — for very large repos, consider using `--suffix` to target specific languages rather than scanning everything.

## Comparing Two Repos / Auditing Claims

Full recipe (commands, wiring grep, benchmark-integrity checks):
`references/repo-comparison-and-claim-audit.md`. For "what else is missing /
how do we improve it" on the user's own repo, follow
`references/project-health-audit.md`. Always-on rules:

1. **Resolve "my project" from the user profile/memory first.** Same-named
   projects are common; comparing the wrong repo wastes the whole answer. If
   the profile names the user's repo, use it; otherwise `gh repo list <user>`
   and filter by topic before asking.
2. **Pin both repositories and record the SHAs.** Inspect the user's existing
   checkout read-only; clone a comparison repository into scratch only when
   no suitable local copy exists. Every claim is "as of <sha>"; on "check
   again", diff old→new SHA first (`gh api repos/O/R/compare/<old>...main`)
   instead of starting over.
   **Findings expire.** Re-pin HEAD, branches and CI before ANY later answer
   about the repo, not only when asked to re-check — other agents commit,
   history gets rewritten, and a list carried over from earlier turns or a
   compaction summary describes a repo that no longer exists. When it has
   moved, say in the first line that the earlier findings are out of date.
3. **Answer resemblance in three layers, separately:** branding/package name,
   feature overlap, code/implementation. High feature overlap with zero shared
   files is a real and common outcome — say exactly which layer overlaps.
4. **Exact-file hash match rules out a straight copy, not adapted borrowing.**
   State that limit explicitly; never call something "not copied" from blob
   hashes alone.
5. **Separate designed vs wired vs measured.** A feature that is defined and
   unit-tested but never called from the runtime is not a working feature —
   grep for call sites outside the defining file and its tests before crediting
   it. Apply the same standard to both repos, including the user's own.
6. **Separate reproduced scores from recorded claims.** Reproduce cheap,
   authorized development diagnostics; do not spend a sealed split, call a
   paid provider, or touch private stores merely to audit a headline. Cite an
   unrerun score as the repository's recorded result, including configuration
   and limitations. Check whether held-out data was re-scored during tuning
   and whether report prose matches its numbers.
7. **Verdicts are per goal** (ease of adoption, trustworthiness, actually
   learning, answer quality). Give one sentence per goal; say "unproven" when
   no head-to-head evaluation exists. Be candid about the user's own project —
   overclaiming commit titles or saturated gates get flagged, not echoed.
8. **Read terse follow-ups as widening, not narrowing.** "i mean the code
   also", "be holistic", "for actually getting AI to learn" mean: re-answer
   the whole comparison through that new lens (code level, every feature area,
   the learning loop), not a one-line addendum. Answering a narrower question
   than asked is this user's most common correction.
9. **When the audit finds a broken loop, the next ask is a fix plan.** Follow
   `references/learning-loop-design.md` and the writing-plans skill. When the
   ask then becomes "code it in", do the workspace pre-flight in
   subagent-driven-development first (the user's real checkout on a new
   branch, never a fresh clone). This user's plan standard:
   - **Reuse first:** inventory every existing module and give each a role
     before proposing new code.
   - **Then extend completely:** they want the most complete, no-compromise
     design, not a minimal slice. Still name the smallest slice that
     demonstrates results.
   - **Inside their system:** the whole mechanism lives in their project, with
     the host reduced to a thin adapter.
   - **New lenses get mapped:** when they add one (brain science, another
     system's internals), research it with cited sources and map each idea to
     a design rule and then to concrete code in their repo. Each *beneficial*
     mechanism sits behind a flag with its own ablation; guards never get a
     flag.
   - **Take the good, remove the bad. Every failure is absent AND guarded.**
     When the lens is a natural system (the brain), adopt only mechanisms with
     evidence of benefit.
     - Build each in a form where the part that produces its known failure is
       never written: no flag, no shadow variant, no experiment arm.
     - Also watch for every known failure with an always-on guard that has no
       off switch.
     - Treat any detection as a release-blocking bug: contain, record,
       reproduce as a fixture, fix.
     - Before designing, audit the user's existing code for behavior that
       already implements a failure, and remove it as the first phase.
     - Research the failure literature too, not just the successes
       (`references/learning-loop-design.md` §3).
10. **Health audits are read-only, complete and sourced.** Give the whole
    list in the first answer: every verified finding, numbered straight
    through and grouped by area, with the few to do first named at the top.
    Several dozen items is the expected size; a top-six digest gets sent
    back for more detail. Attach the figure you verified to each item, keep
    "I ran it" separate from "the repo's own docs say", and label doc
    figures with their month. Re-measure the cheap ones before listing them
    as current gaps, because recorded weaknesses get fixed. Classify each
    failing test before calling it a bug: a test that fails at its own
    sanity assertion proves nothing, which is a different finding from a
    violated property. "Feature on beats feature off" is not proof that
    learning helps; only "on beats frozen" is. Say what you changed
    (normally nothing).
11. **Count runtime-composed APIs, not just literal declarations.** Registries
    can append or generate entries after their initial definition. Where import
    is side-effect-safe, enumerate the final exported manifest and check unique
    identifiers. A source regex can undercount tools and incorrectly label an
    implemented endpoint missing.
