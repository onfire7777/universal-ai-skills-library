# Testing numerical confidence and calibration gates

Use for probability-based admission, abstention, ranking and learned calibration.
The objective is a correct decision contract, not a lower benchmark error obtained
by moving arbitrary constants.

## 1. Reproduce the boundary before changing the formula

1. Identify the public decision entry points and their consumers. Test the
   admission decision and prediction set, not only the helper's threshold.
2. Construct a minimal synthetic case with an analytically known answer.
3. Run the focused test and verify the failure is the numerical defect.
4. Fix one behavior, rerun it, then run the surrounding decision/engine tests.
5. Keep measured runtime benefit separate from utility-function correctness;
   fixing a calibrator with no serving caller does not prove better answers.
6. Turn independent-review reproductions into failing regressions before
   repairing them, then repeat specification review. Passing the initial suite
   does not cover a newly discovered edge case.

## 2. Fail-closed input matrix

- Test missing calibration against a confidence of exactly `1.0`, not just
  `0.99`; returning threshold `1.0` still admits the boundary under a strict
  less-than comparison.
- Test `NaN`, positive/negative infinity, booleans, missing values and malformed
  numbers before clipping. NaN comparisons can bypass rejection, Python bools
  are integers, and min/max clipping can disguise invalid evidence as certainty.
- Test invalid calibration samples and target coverage separately from invalid
  query confidence. A valid query must not make a corrupt calibration usable.
- Test malformed collection shapes as well as malformed elements: scalar,
  boolean, mapping, null and string inputs where a score sequence is expected.
  Fail-closed serving must neither iterate dictionary keys as observations nor
  crash while attempting to iterate a scalar.
- Validate prediction-set limits at every public decision entry point. Reject
  booleans, strings, null, NaN and infinity rather than relying on comparisons
  or on validation performed by a different helper.
- Test empty, negative and oversized prediction-set counts. An invalid count
  must not be interpreted as a small, well-supported set.
- Define ingress versus serving behavior explicitly: reject malformed training
  data with a clear error; fail closed on unsupported serving decisions.
- Preserve documented compatibility for finite out-of-range values unless a
  deliberate API change is required; do not silently change every caller's
  numerical contract while fixing nonfinite inputs.
- Compare clipped confidences directly against the confidence threshold rather
  than comparing `1 - confidence`: subtraction can collapse distinct values and
  admit unsupported labels. Test zero against a tiny positive threshold and
  `nextafter(threshold, 0)` against ordinary thresholds in both label sets and
  per-example hit counts.

## 3. Isotonic regression invariants

1. **Aggregate tied scores before PAV.** Equal input scores with one success
   and one failure must receive the same empirical value (`0.5`), regardless
   of row order. Sorting by `(score, outcome)` is not tie aggregation.
2. **Use sample counts as weights.** A group of repeated scores must carry its
   full observation count when adjacent violating blocks are pooled.
3. **Preserve the pooled interval.** For scores `[0.1, 0.3, 0.7, 0.9]` and
   outcomes `[False, True, False, True]`, predictions at both `0.3` and `0.7`
   must be `0.5`. Replacing that flat block with one midpoint and interpolating
   toward neighboring blocks changes the fitted training values.
4. Check nondecreasing output, bounds, permutation invariance and serialization
   round trips. Validate persisted knot shapes and ordering before serving.
5. Test distinct, near-equal score coordinates adjoining a pooled block. An
   epsilon-based averaging shortcut can change exact fitted endpoint values
   even when ordinary-spaced monotonicity and round-trip tests pass. Strictly
   ordered knots permit interpolation without treating small positive gaps as
   ties.
6. Return stored probabilities at exact knots rather than recomputing them by
   interpolation. Test equality and immediate `nextafter` neighbors: rounding at
   an interior knot can exceed the next prediction by one ULP.
7. Validate raw knot values before converting accepted real numbers to built-in
   floats, then validate ordering again after conversion. Test actual
   `json.dumps`/`json.loads` round trips for Fraction and optional NumPy scalars;
   also reject distinct real coordinates that collapse to one float.
8. Canonicalize validated knot arrays to owned immutable tuples and freeze the
   model. Test mutation of caller-owned lists and attempted attribute replacement
   so construction-time validation cannot be invalidated before prediction.
9. Use justified floating-point tolerances; do not relax a decision threshold
   to hide a mathematical error.

## 4. Evidence for adoption

Keep fitting data separate from evaluation. Use independently verified outcomes,
record model scope and provenance, and never auto-fit serving confidence from
held-out benchmark answers. A passing synthetic invariant test proves that
invariant only; broad calibration and answer-quality gains require separate
measurements.
