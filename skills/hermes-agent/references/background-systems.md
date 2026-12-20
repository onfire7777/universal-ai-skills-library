# Durable & Background Systems

Five systems run alongside the main conversation loop. Quick reference
here; full developer notes live in `AGENTS.md`, user-facing docs under
`website/docs/user-guide/features/`. Source paths below are relative to
`~/.hermes/hermes-agent/` — read them there rather than guessing internals.

### Delegation (`delegate_task`)

Spawn a subagent with an isolated context + terminal session.

- **Single:** `delegate_task(goal, context)`.
- **Batch:** `delegate_task(tasks=[{goal, ...}, ...])` runs children in
  parallel, capped by `delegation.max_concurrent_children` (default 3).
- **Background:** `delegate_task(background=true)` returns a handle
  immediately and keeps the parent loop going; the child's result
  re-enters the conversation as a new turn when it finishes.
- **Roles:** `leaf` (default; cannot re-delegate) vs `orchestrator`
  (can spawn its own workers, bounded by `delegation.max_spawn_depth`).
- **Not durable.** A backgrounded child is still process-local — if the
  parent process exits, the child is lost. For work that must outlive
  the process, use `cronjob` or
  `terminal(background=True, notify_on_complete=True)`.

Config: `delegation.*` in `config.yaml`.

### Cron (scheduled jobs)

Durable scheduler — `cron/jobs.py` + `cron/scheduler.py`. Drive it via
the `cronjob` tool, the `hermes cron` CLI (`list`, `add`, `edit`,
`pause`, `resume`, `run`, `remove`), or the `/cron` slash command.

- **Schedules:** duration (`"30m"`, `"2h"`), "every" phrase
  (`"every monday 9am"`), 5-field cron (`"0 9 * * *"`), or ISO timestamp.
- **Per-job knobs:** `skills`, `model`/`provider` override, `script`
  (pre-run data collection; `no_agent=True` makes the script the whole
  job), `context_from` (chain job A's output into job B), `workdir`
  (run in a specific dir with its `AGENTS.md` / `CLAUDE.md` loaded),
  multi-platform delivery.
- **Invariants:** 3-minute hard interrupt per run, `.tick.lock` file
  prevents duplicate ticks across processes, cron sessions pass
  `skip_memory=True` by default, and cron deliveries are framed with a
  header/footer instead of being mirrored into the target gateway
  session (keeps role alternation intact).

User docs: https://hermes-agent.nousresearch.com/docs/user-guide/features/cron

### Curator (skill lifecycle)

Background maintenance for agent-created skills. Tracks usage, marks
idle skills stale, archives stale ones, keeps a pre-run tar.gz backup
so nothing is lost.

- **CLI:** `hermes curator <verb>` — `status`, `usage`, `run`, `pause`,
  `resume`, `pin`, `unpin`, `archive`, `restore`, `list-archived`, `prune`,
  `backup`, `rollback`.
- **Slash:** `/curator <subcommand>` mirrors the CLI.
- **Scope:** only touches skills with `created_by: "agent"` provenance.
  Bundled + hub-installed skills are off-limits. **Never deletes** —
  max destructive action is archive. Pinned skills are exempt from
  every auto-transition and every LLM review pass.
- **Cost:** the deterministic inactivity/prune sweep runs for free. The
  aux-model "consolidate overlapping skills into umbrellas" pass is
  **off by default** — opt in with `curator.consolidate: true` or
  `hermes curator run --consolidate`. Routine background curation costs
  zero tokens.
- **Telemetry:** sidecar at `~/.hermes/skills/.usage.json` holds
  per-skill `use_count`, `view_count`, `patch_count`,
  `last_activity_at`, `state`, `pinned`.

Config: `curator.*` (`enabled`, `interval_hours`, `min_idle_hours`,
`stale_after_days`, `archive_after_days`, `backup.*`).
User docs: https://hermes-agent.nousresearch.com/docs/user-guide/features/curator

### Background review (skill/memory self-improvement)

How Hermes turns sessions into skills. Read this before designing anything
that "integrates Hermes learning" into an external memory system.

- **Triggers** (`agent/turn_iteration_prep.py`, `agent/turn_finalizer.py`):
  tool-calling iterations since the last `skill_manage` call; at turn end,
  ≥ `skills.creation_nudge_interval` (default 10) schedules a skill review.
  Memory review fires every `memory.nudge_interval` user turns (default 10).
  Skipped for cron/`skip_background_review`, interrupted or vetoed turns.
- **Fork** (`agent/background_review.py`): after the reply is delivered, a
  forked agent replays the transcript (full snapshot on the same model for
  cache parity; digest when routed via `auxiliary.background_review.*`) with
  the skill/memory/combined review prompt. Dispatch-side tool whitelist: the
  skills toolset, memory only if the memory trigger fired, plus read-only
  `read_file`/`search_files`; approvals auto-deny. Writes carry the
  `background_review` origin ContextVar (`tools/skill_provenance.py`).
- **Prompt policy:** signals = user corrections/frustration, a non-trivial
  technique, a loaded skill proven wrong; action order = patch loaded skill →
  existing umbrella → support file → new class-level skill; explicit
  do-not-capture list (env failures, negative tool claims, transient errors,
  one-off narratives, unresolved failures).
- **Guards** (`tools/skill_manager_guards.py`): read-before-write, user locks,
  pinned/delete guards; every mutation appended to
  `.curator_ledger.jsonl` with content-addressed blobs and single-edit
  rollback (`tools/skill_ledger.py`).
- **Telemetry** (`tools/skill_usage.py`): `.usage.json` counts uses, views,
  patches, plus `patch_generation` / `reuse_after_patch` (was the skill used
  again after its last patch). Bumps emit the `on_skill_lifecycle` plugin hook.
- **The gap to remember:** the loop measures *usage*, never *success*. No
  before/after comparison per patch, and the curator archives for inactivity
  (defaults: stale after 14 days unused, archived after 30), not failure — so
  outcome verification is what an external memory system can add. When
  porting this loop into another system, map: nudge counters → outcome-driven
  reflection triggers; review fork → background distill job; read-before-write
  → base-revision compare-and-swap; `.usage.json` → per-revision success
  posteriors; ledger rollback → automatic revert when a revision loses an A/B.
- **Integration points (no core edits):** `MemoryProvider` hooks in
  `agent/memory_provider.py` (`prefetch`, `sync_turn`, `on_session_end`,
  `on_pre_compress`, `on_delegation`, `on_memory_write`); plugin hooks
  `on_skill_lifecycle`, `post_tool_call`, `on_session_end`
  (`hermes_cli/plugins.py` `VALID_HOOKS`); and
  `auxiliary.background_review.extra_tools` to admit a provider tool (e.g.
  skill success stats) into the review fork.

### Kanban (multi-agent work queue)

Durable SQLite board for multi-profile / multi-worker collaboration.
Users drive it via `hermes kanban <verb>`; dispatcher-spawned workers
see a focused `kanban_*` toolset gated by `HERMES_KANBAN_TASK`, and
orchestrator profiles can opt into the broader `kanban` toolset. Normal
sessions still have zero `kanban_*` schema footprint unless configured.

- **CLI verbs (common):** `init`, `create`, `list` (alias `ls`),
  `show`, `assign`, `link`, `unlink`, `comment`, `complete`, `block`,
  `unblock`, `archive`, `tail`. Less common: `watch`, `stats`, `runs`,
  `log`, `dispatch`, `daemon`, `gc`.
- **Worker/orchestrator toolset:** `kanban_show`, `kanban_complete`,
  `kanban_block`, `kanban_heartbeat`, `kanban_comment`, `kanban_create`,
  `kanban_link`; profiles that explicitly enable the `kanban` toolset
  outside a dispatcher-spawned task also get `kanban_list` and
  `kanban_unblock` for board routing.
- **Dispatcher** runs inside the gateway by default
  (`kanban.dispatch_in_gateway: true`) — reclaims stale claims,
  promotes ready tasks, atomically claims, spawns assigned profiles.
  Auto-blocks a task after `failure_limit` consecutive spawn failures
  (default 2; configurable via `kanban.failure_limit` or per-task
  `max_retries`).
- **Isolation:** board is the hard boundary (workers get
  `HERMES_KANBAN_BOARD` pinned in env); tenant is a soft namespace
  within a board for workspace-path + memory-key isolation.

Project-linked tasks (worktree + branch by default under a Project's primary folder, when it has one):
`references/projects-and-folders.md`.
User docs: https://hermes-agent.nousresearch.com/docs/user-guide/features/kanban
