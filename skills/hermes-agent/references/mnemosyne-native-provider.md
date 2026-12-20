# Installing onfire7777/Mnemosyne as native Hermes memory

Use this workflow for the user's repository, https://github.com/onfire7777/Mnemosyne, not mnemosyne-oss/mnemosyne. The PyPI distribution name `mnemosyne-memory` belongs to the other project: never install it from PyPI to satisfy this repository's runtime.

## Discovery and scope

- Read current upstream `integrations/hermes/{__init__.py,plugin.yaml}`, `src/mnemosyne/hosts/hermes.py`, `pyproject.toml`, and `docs/learning-host-integration.md`; verify against current Hermes memory-provider and package-management docs.
- Resolve the active `$HERMES_HOME`; configure only the requested profile. Preserve built-in memories and any separate Codex installation/store.
- Inspect the local checkout status before using it. Extract an exact remote commit with `git archive` rather than copying a dirty working tree. Record the full SHA and source hashes.
- A plugin named `mnemosyne-dashboard` can target a different Mnemosyne project. Its presence does not prove this native provider is installed or compatible.

## PM-safe native packaging

- Current Hermes user-provider discovery scans `$HERMES_HOME/plugins/<name>/__init__.py` directly. Do not assume the bundled `plugins/memory/<name>/` layout applies to user plugins; inspect the live loader.
- Do not pip-inject into Hermes's selected environment: PM replaces managed environments. Direct-URL requirements are excluded from PM's normal plugin dependency union, so a Git requirement in `python_dependencies` is not a reliable workaround.
- Package the exact upstream `src/mnemosyne/` tree alongside the native adapter at the user plugin root. Supply a production-only `pyproject.toml` with setuptools package discovery under `src`, the original runtime dependencies, and an identifiable local version suffix. Exclude repository dev groups and optional services unless requested. This makes the source a real PM workspace member instead of an index dependency. Keep the upstream runtime and adapter unchanged.
- Read the live `hermes_cli.memory_setup.prepare_memory_provider_dependencies` helper before using it. Candidate preparation is supported, but a subsequent launcher boot can prune a candidate that has not yet been selected. Complete provider selection with `hermes config set memory.provider mnemosyne`, then launch a fresh Hermes command and verify again.
- Use the installed launcher's `--print-runtime-command` bootstrap when running diagnostic Python. Plain system Python is not Hermes's PM-managed runtime. Never hardcode a generated environment path.
- Normal Hermes upgrades preserve profile plugin directories; Mnemosyne upgrades require an explicit new source snapshot/repackage and tests. Do not imply the snapshot automatically tracks upstream.

## Verification and activation

- Require `hermes memory status` to show installed, available, and active, and `hermes plugins doctor mnemosyne --ci` to pass.
- Verify the installed package's source hashes, not just staged plugin files.
- Exercise actual `MemoryManager` prefetch, background sync, flush, session closure and reopening against scratch SQLite stores. Verify cross-session recall, profile isolation, non-primary/bot write guards and user identity checks. Never seed synthetic fixtures into the live memory store.
- Initialize the selected provider with the actual profile home to check storage readiness without capturing a fake turn. Native storage is profile-local under `$HERMES_HOME/mnemosyne` unless upstream changes it.
- Preserve and hash-check existing built-in memories. Keep rollback instructions (`hermes memory off`) and installation provenance outside the plugin tree so diagnostics do not churn PM's package fingerprint.
- Review upstream adapter boundaries before promising features. An empty tool schema means automatic lifecycle integration, not explicit recall tools; inherited no-op memory-write/pre-compression hooks do not provide mirroring/checkpoints. If the adapter binds one user at initialization and rejects changed authors only after the turn, it is unsuitable for shared multi-author recall isolation.
- Preserve upstream runtime dependency constraints rather than adding arbitrary ceilings that could conflict with later Hermes security pins.
- A running gateway may retain the old Python dependency generation. A new chat is not necessarily enough; arrange a safe gateway/app restart or explicitly tell the user one is still required. Do not restart another profile or interrupt active work without authorization.
