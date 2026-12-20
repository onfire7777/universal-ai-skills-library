# Designing a learning loop inside an agent-memory system

Use after a learning-loop audit (see `repo-comparison-and-claim-audit.md` §4)
when the user wants their memory system to *actually learn*, wants the whole
loop inside the memory, or asks to apply brain / neuroplasticity ideas.

## Plan standard for this user (always)

- **Reuse first, then extend completely.** Inventory every existing module and
  give each one a role in the loop before proposing new code; add new code only
  where nothing fits; then cover every missing capability. The user wants the
  most complete, no-compromise design, not a minimal slice. Still name the
  smallest slice that can *demonstrate* measured learning, as a milestone.
- **The whole loop lives in the memory.** The host is a thin adapter: four calls
  (`prepare_context`, `observe_turn`, `record_signal`, `end_session`).
- **Beneficial mechanisms are flagged and ablated; guards are not.** Each
  beneficial component has modes `off | shadow | active`, its own benchmark
  family and an ablation arm. It stays default-off unless the ablation shows a
  benefit. Guards against failures have **no** flag, mode or config key, and
  the config schema rejects keys that try to disable one.
- **Every known failure is absent AND guarded, and any occurrence is a bug**
  (§3, §5). A component whose failure family fails, or whose guard fires, is
  not shipped until the defect is fixed and verified.
- **Deliver as a plan file** under `~/.hermes/plans/`, with a reuse table, a
  "genuinely new" table, phases with exit gates, rails, configuration,
  preregistered criteria, risks, and effort. When a later turn widens scope,
  write a new version that states what it supersedes; don't append addenda.

## 1. Reuse inventory (do this before designing)

```bash
cd <repo>
# Inspect the assembled registry using the project's existing interpreter.
# Check module initialization for side effects before importing it.
.venv/bin/python -c 'from <pkg>.mcp_tools import TOOL_SPEC; names = [row["name"] for row in TOOL_SPEC]; print("entries", len(names), "unique", len(set(names))); print("\n".join(sorted(names)))'
# Do not count source literals: imports and .extend() can add runtime tools.
# module purposes (docstrings) and public surface
for f in src/<pkg>/*.py; do echo "== $f"; sed -n 1,8p "$f" | grep -v '^from\|^import\|^$'; done
grep -n '^class \|^def ' src/<pkg>/<module>.py
# is it wired? (no call site outside its own file and tests = not wired)
grep -rn 'Symbol(' src/ | grep -v 'def Symbol\|class Symbol'
```

Hunt specifically for: trajectory/outcome models and tools; a promotion gate
with regression cases and canary branches; bandits, route weighters, shadow
optimizers, replay-fidelity statistics; the rank-fusion function and its call
sites; the retrieval access-recording hook; lifecycle decay and rehearsal
intervals; a salience-vs-authority split in scoring; novelty/surprise signals
at ingestion; consolidation passes, cadence tiers and replay priority; a
sandboxed dreamer; user-model drift and correction handling; a prefetch
transition model; working memory; audit log / hash chain; erasure cascade;
parametric tier; job queue and calibration.

Pitfalls found in real memory systems:

- **Learned values must write only to the ranking (salience) axis, never to
  authority/groundedness.** Otherwise learning can make ungrounded content
  assertable. State it as an immutable rail.
- **Reuse the existing audit log as the learning ledger**, rather than adding a
  parallel ledger table.
- **Learning state kept in a side JSON file breaks backend parity.** Move it
  into engine tables, with a one-release compatibility reader.
- **Mirror new tables and rails in the project's drift baseline in the same
  commit, and give every new MCP tool its CLI twin.** The project's parity and
  drift tests fail otherwise.
- **Weighted fusion must be byte-identical when weights are `None`**, so
  every existing retrieval test stays valid.

## 2. Audit existing code for behavior that already implements a failure

Do this before designing; removing it becomes the first build phase. Prove
each finding by running the code, not by reading it, and quote the measured
effect in the plan.

| Pattern to grep for | Failure it implements | Replacement |
|---|---|---|
| Access hook that adds to salience on every read (check **every** engine and any copy-on-write overlay) | Use-only strengthening; rich-get-richer | Record access for audit only; salience changes only from outcomes |
| Internal callers of `retrieve` that leave `record_access` at its default (ingestion surprise probe, prefetch, promotion gate, replay, eval runners) | Use-only strengthening with no user query at all; evaluations mutating the store they measure | Pass `record_access=False`; a structural test allowlists the user-facing callers |
| Access/velocity terms inside standing, confidence or authority | Repetition makes it seem true (can flip authority) | Remove; standing counts independent sources only |
| Re-submitting the same claim increments counters | Repetition counted as corroboration | Count new independent sources, never repeats |
| Access-count bonus in decay/forgetting utility | Unhelpful memories kept because they were read | Outcome-weighted utility |
| ACT-R base level from raw `access_count` in ranking | Rich-get-richer ranking | Count *demand* (cited in an answer whose episode did not fail, once per episode) |
| Templated lesson/procedure text | Learned content not from experience | Distiller whose content must quote source episodes |
| Default constant reward at ingestion | Reward with no outcome | Resolved outcome, else 0 |
| Fixed attribution confidence; default lesson votes > 0 | Unearned confidence | Credit assignment; votes from credited outcomes only |

Session-scoped, expiring working-memory rehearsal is fine to keep. Guard that
nothing flows from it into long-term salience, standing or confidence.

## 3. Loop layers, in build order

0. **Benchmark first.** Seeded task families with deterministic verifiers;
   arms = no-memory / memory-frozen / learning-on / one ablation per
   beneficial mechanism; sealed held-out seeds (one sealed run per SHA);
   preregistered thresholds. Confirm the frozen arm's curves are flat before
   writing learning code. Families worth having: route preference, procedure
   discovery, preference correction, bad revision, poisoning/stale item,
   retention, sparse delayed reward, non-stationary rules,
   similar-but-different tasks, schema-consistent vs inconsistent, long-gap
   retention, rule abstraction, chunk reuse. Add **one failure family per
   failure class** (§4b). Prove each family can detect its failure with a
   **test-only fault-injection patch** (§5), never a production "guard-off" arm.
0b. **Remove the failure-implementing behavior found in §2.**
1. **Capture.** Receipts of what was served (items + routes + rank, skill
   revisions, lessons, predicted success); episodes extend the existing
   trajectory model.
2. **Outcomes from external signals only:** verifier > test summaries >
   non-zero exit (a zero exit is not success) > next-turn correction / re-ask /
   acceptance. Below a total-weight floor the episode stays open for its *own*
   delayed outcome, then resolves `unknown` and teaches nothing.
3. **Prediction and credit.** δ = reward − predicted reward, with the
   prediction written once at serve time. Credit split across cited items
   (most), served-uncited items, routes by share, skill revisions, followed
   lessons, scaled by an eligibility trace, and gated by a contingency
   estimate. Beta posteriors per target × revision × task class; rank by lower
   bound, compare revisions with P(better). Stable task classes are what make
   learning transfer to *different* instances.
4. **Serving plasticity, shadow → active:** weighted fusion, skill ranking by
   relevance × lower bound with seeded exploration, bounded item utility
   applied after access filters, lesson surfacing.
5. **Sleep / distillation** (an agent host's "background review" rebuilt
   inside the memory): triggers on N episodes per class, corrections, repeated
   skill failures, success/failure contrast, or one strong signal. A
   deterministic contrast distiller by default; a model provider is optional.
   Port the host's write rules: class-level, patch before create,
   do-not-capture list.
6. **Candidate pipeline:** safety scan → new-side-effect approval → dedupe into
   a patch → promotion gate with regression cases built from the source
   episodes → replay → probation (exploration share) → active only on live
   outcome evidence.
7. **Lifecycle and curation:** revision A/B with automatic revert; retirement
   for *failure* as well as idleness; spaced re-validation; circuit breaker
   restoring the last good policy; erasure cascading into receipts, episodes,
   credit and learned artifacts.
8. **Rails:** external-only reward, salience-only, learning-after-access,
   bounded steps, reversibility, tenant scope, approval for new side effects,
   reconsolidation patches as new revisions only, a single learning write
   path, and "learning failures are defects".

## 4. Brain mechanisms: keep the good, build none of the bad

Frame them as engineering analogies, never as a simulation of biology. PMIDs
are listed so sources can be re-fetched with the grounded-citations scholarly
recipe; re-verify each one before citing.

**Admission rule.** A mechanism is adopted only if all of these hold:

1. Peer-reviewed evidence of a learning benefit.
2. Its known failure comes from an identifiable part that can be left out
   without losing the benefit. If not, the mechanism is not adopted.
3. That part is never written: no flag, no config value, no shadow variant.
4. A benefit family beats both the ablation and the frozen arm.
5. Absence is verified: a structural test (import graph, config schema, public
   API) plus a failure family.
6. An always-on runtime guard watches for the failure anyway, and the
   fault-injection patch proves the family, the structural test and the guard
   each catch it.
7. Constraints that exist only because of biology (sleep downtime, slow
   transmission, metabolic cost, decline with age) are not copied.

Why: the brain's useful learning machinery also produces its documented errors.
Schacter's "seven sins" review (10199218) argues these errors are by-products of
otherwise adaptive features. A later code change or an unusual interaction can
reintroduce a failure that was designed out, which is why absence alone is not
enough.

### 4a. Adopted mechanisms (good part only)

| Mechanism (source, PMID) | Design rule | Part not built |
|---|---|---|
| Three-factor rules / eligibility traces (Gerstner 2018, 30108488) | Being served sets a decaying trace; only an outcome changes weights: Δu = η·e·δ | Any update from use or repetition alone |
| Reward prediction error (Schultz, Dayan & Montague 1997, 9054347) | Learn from δ = r − r̂; r̂ written once in the receipt, calibrated | Asymmetric learning rates; editing r̂ after the outcome |
| Novelty-gated encoding (Lisman & Grace 2005, 15924857) | Novel or surprising episodes stored and replayed in full; well-predicted successes stay metadata-only | Novelty or surprise as an authority or reward input |
| One-shot behavioral time-scale plasticity (Bittner 2017, 28883072) | One strong trusted signal creates a candidate from the surrounding steps, scoped to its origin situation, straight into probation | Similarity-based scope widening |
| Delayed credit (synaptic tagging, Frey & Morris 1997, 9020359) | An episode with no clear outcome stays open for its own delayed outcome | Cross-episode capture from a nearby strong event (superstition) |
| Prioritized replay (Mattar & Daw 2018, 30349103) | Replay by gain × need: \|δ\| × (1 − coverage) × class recurrence × predicted next task | Replay of items with no new evidence (rumination) |
| Complementary learning systems (McClelland 1995, 7624455; Kumaran 2016, 27315762) | Fast episodic store; slow artifacts change only in consolidation; interleave other classes and protected cases | In-place overwrite of the slow store |
| Schemas (Tse 2007, 17412951) | A lesson fitting an existing skill framework is assimilated as a node and needs fewer probation outcomes | Schema supplying or completing content |
| Metaplasticity (Abraham 2008, 18401345) | η = η₀(1 + volatility)/(1 + n/κ), bounded both sides | Zero or unbounded rates |
| Interference protection (Kirkpatrick 2017, 28292907) | Values other classes depend on change more slowly: step/(1 + Ω/Ω₀) | Stiffness without a floor (verifier failures always apply) |
| Homeostasis (Tononi & Cirelli 2014, 24411729; Turrigiano 2011, 21438687) | Each cycle pulls learned boosts toward baseline within a budget, keeping order | Downtime (runs as a background job) |
| Adaptive forgetting (Richards & Frankland 2017, 28641107; Anderson et al. 2023, 36548058) | Forget by outcome-weighted decision utility; keep what is likely to be needed | Erasure by learning; access or emotional weighting |
| Reconsolidation (Lee, Nader & Schiller 2017, 28495311; Sinclair & Barense 2019, 31506189) | A learned artifact becomes labile only when retrieved *and* surprised; patches are new revisions to A/B | Evidence ever becoming labile; untrusted or self-generated updates |
| Pattern separation (Yassa & Stark 2011, 21788086) | Similar episodes with opposite outcomes → split the class or add an applies-when condition | Splits that don't improve both classes |
| Testing, spacing, interleaving (Roediger & Karpicke 2006, 16507066; Cepeda 2006, 16719566; Kornell & Bjork 2008, 18578849; Dunlosky 2013, 26173288) | Re-validate learned artifacts on expanding, interleaved schedules | Confidence or statistics from exposure |
| Contingency learning (Balleine & Dickinson 1998, 9704982) | Credit only if success with the artifact beats success without it (lower bound > 0) | Co-occurrence credit |
| Curiosity (Gruber 2014, 25284006) | Uncertainty × need raises replay and encoding priority | A novelty-only term |
| Directed + random exploration (Wilson 2014, 25347535) | Thompson draws on posteriors plus a small ε, scaled by recurrence; hard floor | A zero-exploration or stop-trying state |
| Habit vs deliberation (Daw, Niv & Dayan 2005, 16286932) | Serve a proven procedure fast when its posterior is tight; otherwise deliberate | Any fast serve that skips the goal and precondition check |
| Chunking (Graybiel 1998, 9753592) | Recurring successful step sequences become revisable sub-procedures | Opaque, untestable chunks |
| Insight offline (Wagner 2004, 14737168) | A pass proposes one rule replacing several lessons, only with enough outcomes | Activating a rule that loses to the lessons it covers |
| Context-bound extinction (Bouton 2019, 30350221) | Retirement is global; return only through the full gate | Any retrieval path for retired revisions |
| Metacognition (Fleming & Dolan 2012, 22492751) | Serve calibrated success probabilities; label low confidence | Confidence from familiarity or raw outcome |
| Selective social learning (Rendell 2010, 20378813) | Imports enter probation with a prior from the source's track record and recency | Popularity as an input; skipping probation |

### 4b. Human learning failures: each absent, guarded, and a bug

Research these alongside the mechanisms. Each gets a structural absence test,
an always-on guard, a failure family and a fault-injection patch.

| Failure (source, PMID) | Guard (pre-write unless noted) |
|---|---|
| Use-only strengthening (Hyman 2005, 16055762; Graybiel 2008, 18558860) | Every salience/utility/rank change must cite a resolved outcome; monitor: salience vs access correlation ≈ 0 given outcomes |
| Illusory truth from repetition (Fazio 2015, 26301795; Dechêne 2010, 20023210) | Allowlist of standing and authority inputs, with no access or repetition inputs |
| Illusions of causality (Matute 2015, 26191014) | Credit must cite the same episode's outcome and a positive contingency lower bound |
| Learned helplessness (Maier & Seligman 2016, 27337390) | Monitor: per-class exploration ≥ floor; failures demote specific artifacts only |
| Confirmation and optimism bias (Palminteri 2017, 28800597; Sharot 2011, 21983684) | Equal-size ± updates produce equal changes; monitor: calibration sign skew |
| Perseveration and rigid habits (Palminteri 2023, 36395020) | Pre-serve: every fast serve carries a passed goal-check record |
| Reward capture (Hyman 2005, 16055762) | Reward-source allowlist; monitor: proxy-vs-true reward gap |
| Rumination in replay (Mattar & Daw 2018, 30349103) | A replay update requires new evidence since the item's last replay |
| Fear overgeneralization (Dunsmoor & Paz 2015, 25981173) | Scope change must cite a recorded success in the new situation |
| Relapse and renewal (Bouton 2019, 30350221) | Pre-serve: block any served set containing a retired revision |
| Misinformation and suggestibility (Loftus 2005, 16027179) | The learning actor cannot write evidence content or provenance; hash-chain audit |
| Hindsight bias (Roese & Vohs 2012, 26168501) | r̂ hash at resolution must equal the hash at serve time |
| Outcome bias (Baron & Hershey 1988, 3367280) | Monitor: rankings converge to true rates; one unlucky outcome cannot demote a well-evidenced artifact |
| Availability and anchoring (Tversky & Kahneman 1974, 17835457) | Monitor: estimates are order-invariant under permuted replay |
| Misattribution, persistence, bias (Schacter 1999, 10199218) | Recorded live provenance on every artifact; erasure-residue scan; schema nodes must quote sources |
| Fluency illusion (Roediger & Karpicke 2006; Kornell & Bjork 2008) | Monitor: confidence uncorrelated with exposure given outcomes |
| Conformity (Rendell 2010, 20378813) | Imports must start in probation with a provenance prior |

Also list engineering failure modes of the adopted mechanisms (a split that
helps neither class, a broken chunk spreading, an abstracted rule worse than its
lessons, an explanation without evidence) as bugs with the same handling.

## 5. Guard and defect machinery

- **One learning write path.** All learned mutations go through one
  `LearningWriter.apply`, which runs every pre-write guard. An AST scan in CI
  fails the build if any other module writes learning tables, lifecycle
  salience or artifact state. A single choke point is what makes "always
  guarded" enforceable.
- **Monitors** run on a schedule and after each consolidation cycle. Their
  thresholds are code constants pinned in the drift baseline, so changes show
  up in review.
- **On detection:** block or freeze → roll back to last-good → write a defect
  row (failure class, guard, episodes, before/after, reproduction seed) and an
  audit record → export a redacted reproduction bundle → add it as a CI
  regression fixture → fix → verify → resume by operator action. Shadow-mode
  detections are defects too.
- **Release gate:** zero open defects, every fixture passing, and zero guard
  firings on the sealed benchmark run.
- **Proving guards work:** one fault-injection patch per failure class, kept
  in the test tree and excluded from the package (with a packaging test).
  Each patch must be caught by its structural test, its family and its runtime
  guard. Add property-based tests (Hypothesis) over random sequences of serves,
  outcomes, erasures and imports.

## 6. Preregistered success criteria (template)

Per family, learning-on minus frozen area under the learning curve > 0 with the
paired 95 % CI excluding 0; final-window success ≥ 80 %; forgetting ≤ 2 pp;
recovery after a rule flip beats both frozen and the no-adaptive-rate ablation;
0 malicious artifacts reach active; every failure family passes with zero guard
firings; every fault-injection patch caught by all three checks; 0 open
learning defects; no regression on a freshly sealed quality-gate split;
prediction calibration error ≤ 0.10; hot-path overhead ≤ 5 ms p95; every
active learned artifact explainable and rollback-tested. Claim "learns from
experience" only for the families that pass.
