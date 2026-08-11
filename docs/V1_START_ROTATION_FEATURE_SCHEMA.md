# ElevenVector V1 Start Probability & Rotation Feature Schema

**Status:** Pre-freeze trainable specification

## Objective

Define the exact V1 inputs and outputs used to estimate starter probability, expected minutes and rotation risk without relying on expensive proprietary feeds or narrative heuristics.

## 1. Prediction targets

For player `j` and fixture `f`:

- `P_available_jf`;
- `P_start_jf`;
- `P_bench_appearance_jf`;
- `E_minutes_if_start_jf`;
- `E_minutes_if_bench_jf`;
- `E_minutes_jf`.

Team outputs:
- expected number of starter changes versus baseline;
- expected XI attack/defence/GK deltas;
- lineup uncertainty;
- rotation-risk state.

## 2. Hard deterministic availability inputs

These override statistical start propensity when reliable:
- confirmed suspension applicable to fixture;
- confirmed injury/out;
- ineligible/unregistered;
- confirmed transfer/departure;
- confirmed XI starter;
- confirmed bench.

Conflicted applicability never becomes deterministic zero/one.

## 3. Core player history features

Computed locally:
- starts last 1/3/5 matches;
- minutes last 1/3/5 matches;
- recency-weighted start rate;
- recency-weighted minute share;
- consecutive starts;
- days since last appearance;
- prior-match starter flag;
- prior-match minutes;
- role/position;
- team role depth rank inferred from recent lineups.

## 4. Workload features

Locally derived:
- minutes last 3 days;
- minutes last 7 days;
- minutes last 14 days;
- minutes last 21 days;
- starts last 7/14 days;
- extra-time minutes last 14 days if known;
- decayed workload with selected half-life;
- rest days since last appearance;
- team rest days;
- opponent rest days;
- rest asymmetry.

## 5. Adjacent fixture features

- days since team previous match;
- days until team next match;
- previous competition type;
- next competition type;
- knockout/European/cup flag;
- aggregate state if applicable;
- target fixture competition priority features;
- next-fixture objective importance where deterministically derivable.

No fixed 'Europe in 3 days = rotate' rule.

## 6. Manager/team rotation history

Locally derived where history exists:
- mean starter changes between adjacent matches;
- starter-change distribution;
- rotation after <=3-day rest;
- rotation before/after cup/European fixtures;
- weighted XI-strength change historical distribution;
- manager tenure sample size;
- manager regime identifier.

Sparse manager samples shrink to team/competition prior.

## 7. Formation/role features

- recent formation distribution;
- most recent formation;
- player's compatible roles;
- competing available players in role;
- role vacancy due to confirmed absence;
- formation-specific historical start rate.

V1 may use coarse role groups if formation evidence is noisy.

## 8. Availability/news structured inputs

Eligible when timestamp-safe:
- injury state;
- suspension state;
- training-return flag;
- manager confirmed/probable availability statement;
- projected-XI structured consensus if source quality is validated.

AI-extracted evidence must carry source timestamp/provenance and cost preflight when metered.

## 9. Transfer/registration inputs

- current squad membership;
- registration/eligibility;
- joined-days-ago;
- departure flag;
- loan-return flag.

New signing status affects uncertainty and prior start probability, not automatic quality boost.

## 10. Model form

Initial V1 candidate: regularised logistic model for `P_start`, with role/team/competition priors or hierarchical intercepts where practical.

Conceptually:

`logit(P_start) = alpha_role + beta'x`

conditional on availability evidence.

Calibrate output using leakage-safe out-of-fold predictions.

## 11. Availability/start composition

Where availability is probabilistic:

`P_start_final = P_available * P(start | available, features)`

If confirmed XI locks state, statistical start probability is replaced by deterministic evidence for that snapshot.

## 12. Expected minutes model

Separate models/lookup regressions for:
- minutes conditional on starting;
- minutes conditional on bench appearance;
- probability of bench appearance.

Candidate V1 predictors:
- role;
- recent conditional minutes;
- substitution tendency;
- workload/rest;
- return-from-injury state;
- match context where timestamp-safe.

Expected minutes are constrained at lineup scenario/team level to avoid impossible total on-pitch minutes.

## 13. Cheap-screen approximation

S1 automatic screening does not require full lineup Monte Carlo.

Use analytic expected personnel approximation from:
- recent baseline XI;
- high-confidence absences;
- recent start propensity;
- simple workload/adjacent fixture signals.

Only shortlist/high-uncertainty candidates advance to constrained scenario sampling.

## 14. Deep scenario trigger

V1 constrained lineup scenarios are eligible when at least one holds:
- actionability near threshold;
- multiple key start probabilities uncertain;
- expected rotation materially changes XI strength;
- manager/team has high historical rotation variance;
- adjacent fixture pressure is exceptional;
- user explicitly requests deep analysis.

This is also a cost gate.

## 15. Rotation metrics

Internal team metrics:

`ExpectedStarterChanges = sum_j |P_start_fixture_j - baseline_start_share_j| / 2` approximately, with final implementation respecting role/lineup constraints.

Also preserve:
- `DeltaXI_attack`;
- `DeltaXI_defence`;
- `DeltaXI_GK`;
- expected minutes delta;
- start-probability entropy;
- scenario concentration;
- evidence quality.

Rotation label is derived downstream from validated thresholds.

## 16. Lineup uncertainty

Player-level Bernoulli entropy diagnostic:

`H_j = -p_j log p_j - (1-p_j) log(1-p_j)`

Team approximation may aggregate normalized player entropy before deep scenarios exist. Scenario entropy replaces/augments this in deep mode.

High uncertainty primarily reduces confidence; it does not automatically penalise team strength.

## 17. Confirmed-XI update

On confirmed lineup:
- starter states lock;
- expected starting XI becomes actual XI;
- bench uncertainty remains only for expected substitution minutes if needed;
- `DeltaXI` recalculates;
- new immutable prediction snapshot generated;
- prior PRE_XI snapshot retained.

## 18. Historical training integrity

A historical start feature must have existed before that fixture. Do not use final injury databases or later lineup knowledge to reconstruct PRE_XI rows unless timestamp-safe evidence exists.

Core recent-start/minute/workload features can be reconstructed from earlier completed lineups and are V1-safe.

## 19. Evaluation

Primary start model metrics:
- log loss;
- Brier;
- calibration;
- top-11 lineup precision/recall as secondary diagnostics;
- expected-minutes MAE/calibration;
- downstream goal-model ablation gain.

A start model with good classification accuracy but poor probability calibration is insufficient for scenario weighting.

## 20. Cost rule

All historical features and inference are local. External calls only refresh missing current availability/lineup evidence for shortlisted/user-selected fixtures. Paid/AI calls require preflight and value-of-information justification.
