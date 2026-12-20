# Temporal provenance regression loop

Use this loop for memory/retrieval code that emits exact dates or premise contradictions.

- Reproduce the wrong final context or mismatch before changing ranking; an extraction unit test alone can miss metadata discarded by the compiler.
- Vary evidence order while preserving speaker, subject, and timestamp. Retrieval order is not authority, and a different title can describe a promotion, historical role, or concurrent job.
- Test query-time admission before every retrieval channel. Filtering only one channel lets future sessions return through lexical/dense fusion or a preloaded index mapping.
- Separate deictic expressions (ago, in two days) from event-relative expressions (later, before that). Require an unambiguous local antecedent for event-relative dates; never fall back to the session date.
- Test missing, multiple, negated, and named antecedents, plus chained references. Reject partial numeric-token parses and preserve explicit years.
- Retain source offsets and duplicate occurrences. Deduplicating by phrase and date destroys distinct source locations.
- If compatibility requires returning ambiguous date candidates, mark them explicitly and prove that every downstream event-index/ranking consumer excludes them.
- Test bounded selection with long unrelated user turns as well as long assistant replies. Preserve whole attributed matching turns when the all-user fallback cannot fit, and verify both session-count and estimated-token caps in code.
- State which budget is bounded: an extended-tier character estimate is not a global tokenizer-exact prompt cap.

Use novel synthetic evidence and deterministic local providers. Keep the original surrounding tests green; do not inspect held-out benchmark answers to shape rules.
