---
name: deep-research
description: "Multi-source deep research, historical claim verification, evidence maps, source criticism and contradiction detection. Use for any question requiring thorough investigation, competitive analysis, technology evaluation, or fact-finding across multiple sources. Triggers on: 'research this', 'deep dive into', 'investigate', 'what does the evidence say', 'compare options', 'find out about', 'analyze the landscape'."
---

# Deep Research

## Thinking Protocol

Before starting, answer silently:
1. What is the **actual question**? (Restate precisely — don't drift)
2. What would constitute a **strong vs weak** answer?
3. What are my **known unknowns**?

## Execution

### Phase 1: Decompose
Break into 3-7 precise sub-questions. For each, state what evidence type would answer it.

### Phase 2: Multi-Source Search
Per sub-question, search minimum 3 independent sources. Prefer:
- Primary over secondary sources
- For changeable facts, prefer current evidence. For historical events, seek contemporary records and date later recollections separately.
- Peer-reviewed/official over blog posts
- Contradicting sources are MORE valuable — seek them out

### Phase 3: Evidence Grading
For a disputed claim, put evidence for the claim and evidence against it in separate columns. Cite the passage on which each entry depends and explain what it establishes. Count corroborating accounts independently only when their authors had independent access. Leave a column empty if the search found nothing for that side.

Every claim gets a confidence tier:
- **HIGH** — Multiple independent sources agree, empirical evidence
- **MEDIUM** — Single credible source, or sources with caveats
- **LOW** — Anecdotal, single blog post, or inference
- **CONTESTED** — Sources directly contradict (present both sides)

### Build a historical evidence map for a disputed claim

Write one testable proposition with its actor, event, date range and scope. Separate adoption of a decision, its publication, and its implementation if the records treat them as different events. Open the records and use the [historical evidence map](templates/historical-evidence-map.md) to log a passage, page or dated entry for each observation. Identify the original author and date even when reading a modern edition.

Group evidence for the claim, evidence against it, and material that supplies context. For each source, state exactly which part of the claim it supports or contradicts. Preserve conflicting accounts side by side. Mark an edited transcript, translation, reprint or article citing the same document with its source family, so repetitions don't become independent corroboration.

### Grade historical source quality and identify gaps

Classify primary sources by their relation to the event: a contemporary entry, an object, and a participant's later recollection warrant different weights. For a secondary source, follow its references to the underlying records and identify what interpretation the author adds. Rate each item's importance to this precise claim using access to the event, proximity in time, provenance, independence, and limitations. A fine edition of a memoir still transmits a recollection.

For a missing record, name the period, collection or witness you checked, the open question, and the next record that could settle it. An absence can count against a claim only when the surviving record series should have included the event. Conclude with the best-supported reading, a confidence level with reasons, and what new evidence would change it.

### Phase 4: Synthesize

```
## [Topic]: Key Findings

### [Sub-question 1]
[Finding] — Confidence: [tier]
Evidence: [citations]

### Contradictions & Open Questions
[Where sources disagree, what remains unknown]

### Implications
[What this means for the user's actual goal]
```

## Rules
🚨 Never present inference as fact. If reasoning beyond evidence, say so.
🚨 If confirming expectations, stop and search for disconfirming evidence.
🚨 State what you DON'T know with the same confidence you state what you do.