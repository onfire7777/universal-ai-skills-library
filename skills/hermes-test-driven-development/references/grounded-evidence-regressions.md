# Grounded evidence regression workflow

- Reproduce the full in-memory answer path with novel synthetic evidence and a deterministic decomposer before changing production code; assembly success alone does not exercise reader-proposal validation.
- Convert internal rich citation spans into the existing strict proposal schema at the handoff; never admit extra untrusted keys or generated claim text just to repair integration.
- Keep quotation and allowlisted deterministic derivation validation separate; test existing arithmetic/date derivations after changing the handoff.
- Exercise canonical speaker and timestamp custody through hydration, dataclass serialization, synthesis, and replay fingerprints. Test assistant-authored first-person purchases and missing attribution; missing speaker must not become user.
- Distinguish missing matching events from a proven zero. Negative tests should assert abstention, empty claims/citations, and an unknown count rather than merely absence of a positive count.
- Test oversized sources with relevant passages both at the beginning and in the middle. Validate selected snippets only against authorized/redacted canonical text, recover canonical whitespace, and preserve source-relative offsets and UTF-8 slice hashes.
- Add guard tests for fabricated retrieval snippets, quotes outside the selected window, redaction mismatches, and canonical mutations outside the selected window. Reader payload budgets and whole-source replay custody are separate invariants.
- Run narrow red/green loops, then the surrounding grounded-answer, replay, authorization, provider-schema, and deterministic-synthesis tests. Report the exact scope; do not imply the entire repository was verified.
