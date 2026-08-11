# ElevenVector V1 Actionability Policy Development

**Status:** Pre-freeze canonical design

## Objective

Define how WATCH/CANDIDATE/ACTIONABLE/PASS thresholds are developed without overfitting daily Top selections.

## 1. Separation from forecasting

Forecast models are frozen before decision-policy research. The policy consumes immutable out-of-sample probabilities, uncertainty, FEQ/BAQ and quote snapshots.

## 2. Candidate inputs

Eligible policy inputs:
- calibrated intrinsic probability;
- point edge;
- conservative edge if intervals exist;
- offered-price EV;
- conservative EV;
- FEQ;
- BAQ;
- model confidence/disagreement;
- quote freshness;
- lineup/context uncertainty;
- market type;
- odds band;
- de-vig sensitivity;
- same-fixture correlation metadata.

## 3. Hard blockers first

Examples:
- unresolved identity;
- stale/ambiguous market;
- invalid probability simplex;
- FEQ/BAQ below hard minimum;
- severe evidence conflict;
- unsupported model route.

Blocked selections are PASS regardless of nominal edge.

## 4. Transparent initial policy

V1 starts with a small lexicographic rule set rather than an opaque learned ranker.

Development may search a limited grid of:
- minimum FEQ/BAQ bands;
- minimum point/conservative edge;
- minimum EV;
- maximum model disagreement;
- freshness band;
- market-specific conditions.

The search space is predefined and versioned.

## 5. Optimisation objective

Do not optimise pure historical ROI.

Primary decision-policy acceptance considers:
- probability calibration of selected subset;
- CLV distribution;
- selection stability;
- realised ROI/yield with uncertainty;
- max drawdown diagnostics;
- sample count;
- recommendation rate;
- robustness across time/league/market slices.

## 6. Development/evaluation split

Thresholds are selected on development walk-forward outputs and frozen before final policy evaluation.

Post-hoc profitable slices are hypotheses, not production rules.

## 7. PASS discipline

Top selections are maximum 5, not quota. Policy never lowers thresholds to fill the list.

Track PASS rate and recommendation rate. Extremely high recommendation rate is a warning.

## 8. Market-specific policies

1X2, BTTS and O/U may use different thresholds because calibration and error profiles differ.

## 9. Longshot/favourite handling

Any stricter longshot or favourite rules require out-of-sample evidence. No permanent odds-band penalty is assumed without validation.

## 10. De-vig sensitivity

Selections highly sensitive to qualified de-vig method are downgraded or blocked according to frozen policy.

## 11. Lineup-stage policy

A PRE_XI selection can be WATCH/CANDIDATE. ACTIONABLE may require confirmed XI for specific high-uncertainty cases if historical validation supports this.

## 12. Policy promotion

A policy version becomes champion only if it improves decision usefulness without materially degrading calibration, robustness or cost efficiency.

## 13. Cost-aware rule

Policy development must include external enrichment cost. A threshold scheme that requires deep analysis of most fixtures to find the same actionable set as a cheaper scheme loses unless incremental value is material.

## 14. Audit fields

Every decision stores policy version, blockers, threshold values, ranking reason and evidence snapshot IDs.
