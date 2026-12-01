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

Applies when: Turn a historical story into a question about what actually happened, then map the original records and later accounts supporting or disputing it.
Inputs: The claim as stated, the proposed date or period, and the available accounts.
Output: A testable proposition and a dated evidence map linking each observation to its source family.

1. Write the historical question as one testable proposition with its actor, event, date range and scope. Distinguish adoption of a decision, its publication, and its implementation. A vote may authorize a new fare. To establish when passengers actually paid it, look for a dated ticket or tariff. Carry the distinction into the evidence table.
2. Open the records and use the [historical evidence map](templates/historical-evidence-map.md) to log a passage, page or dated entry for each observation. Identify the original author and date even when reading a modern edition.
3. Group evidence for the claim, evidence against it, and material that supplies context. State which event each source supports or contradicts. Preserve conflicting accounts side by side. Mark an edited transcript, translation, reprint or article citing the same document with its source family, so repetitions don't become independent corroboration.

### Grade historical source quality and identify gaps

Applies when: Weigh competing historical records to establish how much a disputed claim can be supported and where the evidence runs out.
Inputs: A testable proposition, cited primary and secondary accounts, their dates and relationships.
Output: A qualified judgment with reasons for each source’s weight, the questions the records cannot settle, and the next evidence to seek.

1. Classify primary sources by their relation to the event. A contemporary entry, an object, and a participant's later recollection warrant different weights. For a secondary source, follow its references to the underlying records and identify what interpretation the author adds.
2. Compare competing accounts against the same proposition in the [historical evidence map](templates/historical-evidence-map.md). Weigh each by access to the event, proximity in time, provenance, independence, and limitations. Say what each witness could have observed. A fine edition of a memoir still transmits a recollection.
3. State the strongest conclusion these records can establish and any unresolved contradiction. For a missing record, identify the collection and period searched, the open question, and the next record that could settle it. An absence can count against a claim only when the surviving series should have included the event. Give a confidence level with reasons and explain what new evidence would change it.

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
