# ElevenVector Prospective Live Shadow Evaluation Protocol

**Status:** Pre-freeze canonical design

## Objective

Accumulate leakage-safe prospective evidence for modules that cannot be honestly reconstructed from historical APIs, especially availability, expected XI, news/context, odds snapshots and near-kickoff changes.

## 1. Shadow mode

Before recommendations are trusted, ElevenVector runs live predictions without requiring real betting action.

At each prediction stage store immutable:
- evidence snapshot;
- raw/calibrated probabilities;
- FEQ/BAQ/confidence;
- William Hill quote/fair probability where available;
- candidate/actionability state under frozen policy;
- cost/requests;
- model/policy versions.

Results are joined only after the match finishes.

## 2. Required stages

Where operationally available:
- `EARLY`;
- `PRE_XI`;
- `CONFIRMED_XI`;
- `FINAL_PRE_KICKOFF`.

Do not overwrite earlier predictions. Stage-to-stage movement is itself evaluation evidence.

## 3. Prospective-only modules

Until timestamp-safe history exists, claims about incremental value from these modules rely on shadow/live evidence:
- current injury/news interpretation;
- projected lineup;
- manager statements;
- optional AI context extraction;
- near-kickoff market movement;
- confirmed-XI delta.

Historical backtests may evaluate them only for periods with legitimate contemporaneous snapshots.

## 4. Frozen policy

A shadow evaluation cohort must use frozen model/calibration/decision versions. If a version changes, start a new cohort; do not blend results without stratification.

## 5. Metrics

Track by stage, market, competition and data class:
- log loss;
- Brier/RPS;
- calibration;
- prediction movement;
- model disagreement;
- FEQ relation to error;
- actionability rate;
- PASS rate;
- CLV where quotes captured;
- realised ROI/yield only as downstream diagnostic;
- cost/request metrics.

## 6. Module attribution

For modules such as XI/rotation, retain paired predictions when possible:
- champion without module/new evidence;
- champion with module/new evidence.

Evaluate whether confirmed/new evidence improves proper scoring out of sample rather than judging a few memorable matches.

## 7. Cost attribution

Every optional enrichment records whether it changed:
- feature state;
- probability materially;
- ranking;
- actionability/PASS decision.

This supports EVI and future cost pruning.

## 8. Minimum evidence before promotion

No universal fixed match count is hard-coded. Promotion requires enough effective samples for stable calibration and uncertainty estimates across relevant slices. Small samples remain `INSUFFICIENT_EVIDENCE` regardless of headline ROI.

## 9. No retrospective cherry-picking

All eligible fixtures/predictions in the cohort remain in evaluation. Do not remove losses because news was confusing or retain only matches where the module looked useful.

## 10. Failure/anomaly tagging

Prediction records may be tagged after the fact for root-cause analysis (identity error, provider outage, stale quote, etc.), but primary cohort metrics remain available both inclusive and under pre-specified valid-data exclusion rules.

## 11. Champion promotion

A shadow challenger may replace champion only after:
- data integrity passes;
- probability metrics improve or remain equivalent with meaningful cost/robustness gain;
- calibration is acceptable;
- subgroup regressions are understood;
- operational cost fits policy;
- evaluation report is frozen.

## 12. User-facing honesty

Before adequate prospective validation, UI language must not imply proven bookmaker-beating performance. Display predictions/experimental confidence as model outputs, not guaranteed betting advantage.
