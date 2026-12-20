# Learning-attribution regression tests

- Separate whole-task reward from an individual artifact's verified result. Exercise target pass/task fail, target fail/task pass, and unrelated pass/no target outcome through the real capture, resolve, and consolidation interfaces.
- Bind retention evidence to the exact served revision or an explicit request/check pair. A request annotation without its own external verdict must not borrow a neighboring checker.
- Require execution evidence before using corrective or expected steps to attribute an outcome. Suggested steps are counterfactual instructions, not an execution trace; test both false credit and false blame.
- Keep embedded routines ungraded until a checker is associated with their actual calls, tested steps, or explicit target identity. Do not treat proximity to a successful task check as association.
- Assert that unknown target outcomes remain pending and unconsumed. Repeat resolve/consolidate calls to verify that replay cannot advance spacing twice.
- Version derived outcome semantics when fixing persisted attribution, and test source-derived migration plus idempotence. Preserve original tool events, receipts, predictions, task failures, source restrictions, and writer guards.
- Update stale fixtures to provide the new evidence contract rather than weakening guards. Separate preexisting invalid mutations, version-number assertions, and genuinely broken behavior in test reports.
- Build confidence-snapshot migration fixtures from retained evidence rather than forced statistics resets. Removing target verification can leave task trials and posterior confidence intact; use legacy diagnostic-only successes when the regression requires trials to retract to unknown, and assert the locked snapshot survives quarantine until release.
- Run bounded development diagnostics with matched pretraining for learning and frozen arms. Save raw observations and code fingerprints, count attribution errors programmatically, and report task success separately from attribution correctness.
- Report saturated retention ties as ties. A decrease in erroneous attribution is a correctness improvement, not proof that online learning beats frozen memory; disclose changed setup actions and concurrent source edits.
