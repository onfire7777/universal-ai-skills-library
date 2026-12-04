# Using several skills on one task

For a simple request, preflight identifies a candidate and the agent can read its full skill. For a task with multiple deliverables, constraints, tools or independent checks, use the workflow planner. The planner searches canonical skill sections for every requirement. Each proposed contribution names a skill, its role, the source files and lines, and a revision. Gaps identify work that still needs attention.

Existing `skill-router skills compose --pipeline` and MCP `compose` with `pipeline:true` expose the requirement plan under `workflow` for multi-part requests. Their original `steps`, `edges` and inline token budget remain available. In CLI pipeline mode `--skills a,b`, or MCP `skills:["a","b"]`, requests those named passes in order. Pass the nested `workflow` object to stage loading and review.

## Identify the requirements

A natural prompt works directly from the CLI. When a particular command is required, name it explicitly, for example “run `git worktree list`.” The planner checks eligible source sections for the requested operation and named flags. Related setup advice can leave an operation unresolved. Use the reported gap to decide whether the task needs another source.

```sh
skill-router skills workflow plan -- 'Refresh the SaaS dashboard so it matches our existing brand and makes common tasks easier for keyboard users' > plan.json
```

For precise coverage, the host agent identifies deliverables and constraints, specifies their dependencies, and supplies them as a JSON request. Separate IDs preserve independent review passes, including repeated reviews by the same explicitly named skill.

```json
{
  "prompt": "Refresh the dashboard using our existing brand, and check keyboard navigation.",
  "requirements": [
    {"id":"brand","kind":"prerequisite","text":"Extract existing brand rules from the project","skills":["brand"]},
    {"id":"dashboard","kind":"deliverable","text":"Improve common dashboard tasks using the approved brand rules","dependsOn":["brand"]},
    {"id":"keyboard","kind":"verification","text":"Test keyboard navigation, visible focus and focus order","skills":["accessibility-testing"],"dependsOn":["dashboard"]}
  ]
}
```

Run `skill-router skills workflow plan --request request.json > plan.json`, or send the same object to the MCP tool `workflow_plan`. Use the optional `available` array for tools and runtimes whose availability the host has established. An empty array records a known empty inventory. When a dependency produces a gap, verify the prerequisite, include the confirmed value in a revised request and plan again. Hosts can request kinds `deliverable`, `constraint`, `prerequisite` and `verification`.

A publisher can declare mandatory support files and exact operations in the existing `requires` frontmatter. The router also recognizes documented native calls, routed CLI and managed MCP calls in selected sections. The following example describes a document reader.

```yaml
requires:
  helpers: [host/read.mjs]
  operations: [mcp:docs/read_document]
```

Search results and selected plan elements include an optional `procedure` field for input, action, output, prerequisite and verification roles explicitly labeled by the author. Each entry points to inclusive source lines in the element’s file revision and includes a short excerpt. Unlabeled sections retain their existing full text and source addresses.

Search hits and selected sections expose authored procedure roles in `procedure` when the source labels an input, action, output, prerequisite or verification. The locations and excerpts share the parent section's digest. `procedureLines`, when present on a contribution, identifies the specific lines to apply within a source that also documents broader operations.

Natural-language plans retain source spans and constraints on each requirement. A clarification-only request for absent inputs produces an input gap. Explicit independent deliverables have distinct stages. Verification stages expose `checkActions` with the contributing file and line for shared checklist items. An exact publisher name stays attached to its eligibility decision, including a native handoff when required.

For operational work, pass the session's tool inventory in `runtime`. Each record identifies a `kind` (CLI, managed MCP or native host), the exact `name`, its `provider` where applicable, the advertised `inputSchema`, and operation-specific `account` evidence. Use the lowercase wire values shown below. Omit the inventory when it is unknown. An empty array reports a verified empty inventory. For example, a host with a verified local FFmpeg can send the following request.

```json
{
  "prompt": "Measure the integrated loudness in this WAV. Do not transcribe it.",
  "runtime": [{"kind": "cli", "name": "ffmpeg", "account": "none"}]
}
```

Inspect each contribution's `toolReadiness.state`. An advice-only contribution returns `instructions`. An operational contribution can be `ready`, `unconfirmed` or `unavailable`. Each named binding includes its source and the available operation schema. Host visibility and account access are separate. For managed services, use `provider_tools` for the actual operation schema and the existing scoped account check for authorization. The planner never calls a provider to perform the user's operation.

Use `requirements[].inputs` to identify an observed file digest or immutable artifact revision. A replan can retain a review record when the same requirement, sources, bindings and consumed inputs still identify the same action. Include revisions for files that can change at the same path. Keep explicitly independent passes separate.

If an unrequested connector is unavailable and another applicable source can do the work, the plan records the connector as a blocked optional contribution. Its reason remains visible in review. A named pass, a required source detail or a command that depends on the unavailable provider stays outstanding.

### Specify what the source must cover

Keep the original request in `prompt`. Extract the details that would change the workflow, such as a keyboard test on an Android phone, a native Word template, or a request to preserve duplicate payment records. Define each detail under `facets`. An `anyOf` array gives alternative source phrases for **one** detail. Give independent details separate IDs. Use the same facets in `workflow_search` to inspect individual sections.

For example, a requirement to edit and check an existing Word report can describe the file format, permitted editing approach and two separate acceptance criteria.

```json
{
  "id": "word",
  "kind": "deliverable",
  "text": "Edit the existing Word template and verify its exception table and retained styles",
  "facets": [
    {"id":"format","kind":"format","anyOf":["DOCX","Word document"],"carry":true},
    {"id":"edit-template","kind":"action","anyOf":["edit an existing document","word/document.xml"]}
  ],
  "checks": [
    {"id":"rows","text":"Reopen the file and compare every exception row with the expected amounts","evidenceKind":"test"},
    {"id":"styles","text":"Compare the template styles before and after editing","evidenceKind":"test"}
  ]
}
```

Facet kinds are `object`, `action`, `platform`, `format`, `check` and `exclude`. An `exclude` facet rules out sections that mention a conflicting alternative. For constraints that apply to later stages, use `carry:true` and connect those stages with `dependsOn`. Inspect each stage’s `facetCoverage`: matches cite a contribution, the indexed section, source line and matching phrase. If a required facet lacks a match, inspect the source or refine the requirement before applying it.

An acceptance check specifies what the agent will demonstrate in the project. Give each distinct outcome a check ID and an `evidenceKind` of `test`, `artifact` or `decision`. A source facet of kind `check` can find a verification technique. The corresponding acceptance check still requires an observation from performing the work.

## Refine a requirement

When a contribution misses the project context or an important check is uncovered, search specific sections for that requirement. Keep the original task in `prompt` and the narrower intent in `query`.

```json
{"prompt":"Improve dashboard keyboard navigation","query":"focus order and visible indicators","limit":5}
```

Pass this object to MCP `workflow_search` or CLI `skill-router skills workflow search --request search.json`. Narrow by `skill` if necessary or retrieve the next page with `offset`. Inspect the returned title, path, section, applicability and prerequisites. Pin the applicable sections in that requirement’s `elements` array using the returned `skill`, `file`, `startLine`, `endLine` and `digest`. Then call `workflow_plan` again. Refresh the search when the source digest changes. For an exact set of named skills or pinned sections, set the requirement’s `selection` to `explicit`. Without this setting the planner can also suggest complementary elements.

## Read and apply each stage

Send the unedited plan object and a stage ID to MCP `workflow_load`. The CLI accepts the same JSON. For example, with jq installed:

```sh
jq '{plan: ., stage: "keyboard"}' plan.json | skill-router skills workflow load > keyboard-load.json
```

In manifest mode, inspect the entrypoint digest, asset sizes and required helpers before opening large sources. Full delivery remains available. When the session has already retained a full load, include `previousLoads` with its contribution ID and receipt. The loader rechecks the receipt against the current plan before marking repeated bytes as reused. Keep the earlier content available when applying that stage. A manifest has no full-load receipt.

Read each contribution's full `body` and its relevant `assets`. Text assets carry their source text when available. Open a path-only asset locally if the selected step calls for it. Use each skill's referenced workflow, installed native CLI, or script as appropriate. Keep the receipt returned by the load alongside each contribution's ID. A shared action can use one observation for multiple elements when the action genuinely addressed all of them. Requested independent checks each need their own observation.

When a stage is large, ask `workflow_load` for `"mode":"manifest"`. Its `assets` list includes the full entrypoint and each relevant file, with its checked absolute path, byte count and SHA-256. Manifest responses contain no load receipts. Blocked contributions and their reasons remain visible alongside any contributions ready to read. When the only blocker is a missing session operation, the stage still allows inspection of its eligible source and existing required helpers. A missing required file prevents a complete load.


Load one contribution at a time by adding `"contribution":"<id from the plan>"` to the stage request. If the MCP client truncates full output, save the complete CLI response in the task workspace. For example:

```sh
jq --arg id "$contribution_id" '{plan: ., stage: "keyboard", contribution:$id}' plan.json |
  skill-router skills workflow load > contribution-load.json
jq -j '.contributions[0].body' contribution-load.json > contribution-skill.md
```

Read the complete entrypoint and relevant assets in manageable ranges. Compare sizes and digests when opening files by path. Retain the full response receipt after reading the inputs. If only metadata or a truncated preview is available, record the outstanding read as a gap.

The loader checks the plan and requested bundle against the current checkout. If the checkout or requirements change, generate a fresh plan before continuing.

## Reconcile observed evidence

Maintain an array of records as work progresses. Use status `applied`, `verified`, `skipped`, or `blocked`. Applied and verified records include the contribution ID, the receipt from its load response, and the exact elements addressed as `file#Lstart-Lend`. A record for a single-element contribution can omit `elements`. Include bundle-relative paths in `readFiles` for path-only assets that were consulted. Record the action's actual outcome as evidence:

| Evidence kind | Reference | Observation |
| --- | --- | --- |
| `decision` | Project rule or recorded design decision | The specific choice the agent made and where it applied |
| `artifact` | Path and location of the change | What the agent produced or inspected |
| `test` | Test command, run or output file | What happened and the outcome `passed` or `failed` |

When a requirement declares acceptance checks, include their IDs in each observation’s `checks` list. An observation can address several related checks when its reference and result genuinely cover all of them. A failed test or a missing check keeps that criterion open. For example:

```json
{"kind":"test","checks":["rows"],"reference":"verify-report rows reconciliation.docx","observation":"Reopened the Word file and matched all three exception rows, including currency deltas.","outcome":"passed"}
```

Inspect `stages[].checks` in the review result for each criterion’s status and evidence. In this example the style comparison remains open until its observed result is recorded.

Skipped and blocked records require a reason. Verification requires an observed passing check. A planned check or a load receipt alone leaves the verification outstanding. The router evaluates the evidence supplied by the host. The host performs the task and runs the checks.

```sh
jq --slurpfile records records.json '{plan: ., records: $records[0]}' plan.json | skill-router skills workflow review
```

The same request object works with MCP `workflow_review`. Keep records for unchanged contribution IDs when revising a plan. Review reports obsolete records and outstanding work. Task-local plan and record files allow an agent to resume long workflows.

## Index coverage

Run `skill-router skills workflow index` to see indexed bundle, file and element counts and how many bundles were rebuilt or reused. Add `--inventory` for a complete map from skill name to each relative file path and its SHA-256. The index uses the configured canonical checkout and keeps its derived cache locally.

## Enable the Codex adapter

From the configured checkout run `skill-router sync codex`. When the Codex CLI is available, sync also registers `universal-ai-skills` with that executable and checkout. An existing registration retains its launch command and custom settings. Use `--mcp=false` for CLI-only installation. This installs the compact router skill, updates the router section of the active Codex home’s `AGENTS.md`, and registers its user-prompt hook alongside existing hooks such as Mnemosyne. Codex owns hook trust. On a fresh profile use Codex's hook review controls to enable the new registration. The global instructions provide a fallback when a trusted hook is unavailable.

To configure MCP separately, use the native Codex CLI from the library checkout:

```sh
codex mcp add --env "SKILL_ROUTER_REPO_DIR=$PWD" universal-ai-skills -- "$(command -v skill-router)" serve
codex mcp get universal-ai-skills
```

After configuration changes, open a fresh Codex session. For an eligible multi-part prompt the trusted submit hook starts a local worker that calls the router’s MCP `workflow_plan` tool with the original prompt. The worker uses the configured catalog and previously cached registry skills. The hook hands Codex a private, turn-specific receipt. This lets planning run under the existing host hook timeout while Mnemosyne runs its own prompt hook.

Use `skill-router skills workflow await --receipt <path>` to wait for the result and verify its digest. The command prints the full plan for `workflow_load`. The plan includes the original prompt and is saved under the local hook state directory. Later eligible submissions prune receipts older than 24 hours and cap the recent history at 128 completed jobs. Save a task-local copy if a workflow must resume later. If planning fails, use the configured MCP or CLI planner directly. Refine the plan when the prompt requires additional checks, source facets or host tool bindings. For a single task, the hook continues to use preflight.

## How multi-stage coverage is tested

The release suite gives the router ordinary requests with several deliverables. It verifies the returned sections against the actual bundle files and checks which stages depend on earlier work. For example, a slide-specific speaker-note revision must consume an editable deck, and a visual check must consume the revised presentation. A video mastering request requires the measured loudness to come from the assembled and normalized track. The same check runs for editorial, research, data, software and administrative workflows. [Coverage fixtures and scoring](../tests/workflow-eval/breadth/README.md)

The utilization regression runs through either public transport. With the router built and FFmpeg on the path, run `python3 tests/workflow-eval/utilization.py --surface cli` and repeat with `--surface mcp`. It verifies input-only loudness against a generated WAV, receipt reuse, input revision invalidation, caption timing selection and a clarification-only request.
