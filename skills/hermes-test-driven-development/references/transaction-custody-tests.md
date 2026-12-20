# Transaction locks, erased audit custody, and chaos controls

Use these recipes for storage regressions involving concurrency, privacy erasure,
or randomized fixture invariants.

## Lock-order regressions

- Capture advisory-lock acquisition at transaction entry in a small unit test;
  assert guard ordering before the body rather than total SQL statement counts.
  Label capture cursors as unit coverage, not live integration.
- Reproduce contention with two real database sessions and query
  `pg_blocking_pids` before advancing the first writer. A sleep alone cannot
  establish which lock is held or prove a deadlock is fixed.
- Cover both pooled and fresh leases. Acquire all required advisory guards in
  the established order before row or schema locks; a later append must not
  request an advisory guard held by a writer waiting on the transaction's row.
- When table locks become tenant advisory locks, verify the normative contract
  and writer call paths before adapting a raw-SQL contention fixture. Exercise
  a real runtime mutation, observe the exact advisory blocker, preserve timeout
  and same-connection recovery assertions, and test unrelated-tenant progress.
  Do not treat fixture repair as proof that arbitrary SQL is serialized.
- Test both writer-first and publication-first interleavings. Pause an ordinary
  append after tenant/branch setup commits, then enter the publication guard
  before resuming its insertion: a setup-only advisory lock can make the usual
  guard-first test pass while leaving the actual insert transaction unprotected.
  Report a reproduced production gap separately from a corrected fixture.
- Use only an explicitly authorized disposable database. For local PostgreSQL,
  prefer a scratch-owned cluster with a private Unix socket and no TCP listener.
  Keep schema upgrades and role changes away from existing personal databases.

## Erased audit projections

- Separate the stored event envelope from its source-derived diff. Erasure may
  remove an arbitrary-text target stored inside JSON when the SQL target column
  accepts only UUIDs; inspect the row before concluding the audit disappeared.
- Recover only missing identity on an existing redacted event from an explicitly
  permitted durable receipt keyed by tenant and canonical event id. Never rebuild
  removed action/provenance payloads or create audit rows for receipt-only events.
- Exercise current, legacy, duplicate, wrong-tenant, wrong-event, absent, and
  conflicting receipts. Collapse identical legacy/current receipts and fail
  closed on conflicting identities.
- Verify recurring occurrences retain distinct event ids after both tombstone
  and hard-delete erasure, with unchanged erased diffs and no source payload.
- Read stored audit rows after export to prove the projection is read-only.

## Chaos fixture controls

- Seed independent live canaries before the noisy workload, outside its symbolic
  evidence-index space. Otherwise legitimate random forget operations can erase
  the positive control and falsely report isolation failures.
- Reserve a subject outside the randomized assertion namespace for a constructed
  contest invariant. Stronger or newer generated assertions may legitimately
  supersede an overlapping control.
- Preserve all noisy operations and existing isolation/invariant assertions;
  correct only the invalid fixture and rerun every fixed seed plus surrounding
  differential tests. Do not modify production erasure/supersession semantics to
  satisfy a control the workload is explicitly allowed to destroy.

## Baseline attribution

- When wider tests fail, rerun the exact failing case against baseline source in
  a separate interpreter before claiming a regression. Loading a `git show`
  module in that interpreter avoids replacing shared working-tree edits.
- Report baseline failures, skipped prerequisites, and PostgreSQL version
  differences separately from the target regression's red/green evidence.
