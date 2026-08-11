# ElevenVector Data Quality & Model Degradation Policy

**Status:** Gate 1 design — canonical draft

## Objective

Prediction quality depends not only on the model but on the evidence available for a specific fixture at a specific time. ElevenVector therefore separates:

1. **outcome probability** — what the football model estimates;
2. **data quality** — how complete/reliable/fresh the evidence is;
3. **model confidence** — how much epistemic trust should be placed in the probability estimate;
4. **market edge** — how the model differs from a de-vigged William Hill benchmark.

These are different quantities and must never be collapsed into one score.

## Domain quality model

Each evidence domain receives a score `Q_d` in `[0,1]`.

For V1 the domain score is built from four components:

- `C_d` — completeness: how much of the expected domain evidence exists;
- `R_d` — reliability/provenance: authority and known provider quality;
- `F_d` — freshness: whether the observation is sufficiently current for the feature;
- `I_d` — identity/integrity: confidence that observations are attached to the correct canonical entities/fixture and are internally coherent.

Canonical draft formula:

`Q_d = C_d^a * R_d^b * F_d^c * I_d^e`

where exponents are domain-specific and positive.

A weighted geometric form is preferred over a simple arithmetic mean because a severe failure in one essential component should materially penalise the domain rather than be hidden by high scores elsewhere.

No final exponents are frozen yet. They must be calibrated using backtests and operational failure cases.

## Core domains

Initial fixture quality vector:

- `Q_history`
- `Q_team_performance`
- `Q_advanced_metrics`
- `Q_player_performance`
- `Q_lineup`
- `Q_availability`
- `Q_schedule_context`
- `Q_weather`
- `Q_market`
- `Q_identity`

Where relevant, home and away sub-scores are retained before producing fixture-level summaries.

## Completeness is feature-aware

Completeness is not `number_of_fields_present / number_of_fields_possible`.

Each domain defines required and optional feature groups.

Example: advanced metrics

High-value features:
- xG/xGA;
- xA where useful;
- big chances;
- shot quality/location proxies;
- key passes/final-third progression.

If 35 low-value statistics exist but xG/xA and shot-quality evidence are absent, `C_advanced_metrics` must remain materially below 1.0.

This prevents the Norway case (38 statistics but no xG/xA) from being falsely treated as equivalent to a fully rich competition.

## Reliability/provenance score

Draft source priors:

- `A_PRIMARY_AUTHORITY`: highest prior;
- `B_STRUCTURED_PROVIDER`: high but domain/competition-specific;
- `C_REPUTABLE_SECONDARY`: medium-high for contextual facts, lower for model-critical structured numbers unless corroborated;
- `D_LOW_ASSURANCE`: low, normally discovery-only.

Provider reliability is not global. Highlightly may be excellent for one competition/domain and reduced for another. Empirical competition-domain performance must modify the provider prior.

Reliability may increase through independent corroboration but duplicate downstream feeds must not be counted as independent evidence.

## Freshness functions

Freshness is feature-specific and continuous where practical.

Generic exponential-decay candidate:

`F = exp(-lambda * age)`

where `lambda` is chosen per feature domain.

However some features are step-like rather than smoothly decaying:

- completed match result: essentially no decay after reconciliation;
- confirmed lineup: authoritative from publication to kickoff;
- injury availability: can change materially within hours;
- bookmaker odds: can become stale within minutes/hours;
- weather: refresh value rises as kickoff approaches;
- squad registration: usually slow-changing but volatile around transfer windows.

Therefore V1 should use domain-specific freshness functions, not one global TTL.

## Integrity / identity score

`I_d` considers:
- canonical team/player/fixture mapping certainty;
- competition-season identity;
- kickoff-time agreement;
- score/status coherence;
- duplicated/conflicting provider records.

Hard rule: unresolved or ambiguous fixture identity can cap final usable quality even if numerical data appears rich.

## Hard caps

Some missing evidence creates hard caps rather than soft penalties.

Draft examples:

- unresolved fixture identity: overall confidence cannot exceed `LOW`;
- no reliable current availability evidence for either team: availability module cannot activate at full weight;
- no projected/confirmed lineup evidence: lineup-dependent player-impact adjustment stays off or uses only a documented probabilistic expected-XI module;
- no current market quote: no market-edge recommendation may be produced;
- `WH_ASSUMED`: match remains analysable but market-specific recommendation must not claim William Hill availability.

Hard caps are versioned policy, not hidden heuristics.

## Feature masks and module activation

The model is modular. Each module declares:

- required features;
- optional features;
- minimum domain-quality threshold;
- fallback behaviour;
- whether missing inputs disable the module or trigger a reduced specification.

Example conceptual modules:

### Baseline strength module
Requires:
- official results/history;
- competition identity;
- home/away context.

Can operate at relatively low data depth.

### Advanced chance-quality module
Requires sufficient xG/shot-quality evidence.

If absent:
- module is disabled;
- xG is not filled with zero;
- the baseline model continues using non-xG evidence;
- uncertainty increases.

### Player impact module
Requires:
- player participation/performance history;
- credible current availability/lineup evidence.

If player box-score history is absent, the system may use a reduced participation/goal-contribution specification only if explicitly defined and validated.

### Rotation module
Requires:
- adjacent schedule;
- minutes/load evidence where possible;
- projected XI and/or official/context evidence.

No rotation penalty may be created solely from fixture congestion without player/team evidence.

### Market benchmark module
Requires fresh odds.

It does not determine football probability. It supplies:
- market fair probability;
- market disagreement;
- calibration/edge context.

## Probability is not confidence

Suppose the football model returns:

`P(Home) = 0.64`

Two fixtures may share this estimate while having very different confidence.

Fixture A:
- rich team/player evidence;
- confirmed availability;
- fresh market;
- strong identity.

Fixture B:
- basic results only;
- missing xG/player box;
- uncertain injuries;
- no market confirmation.

Both may remain near `64%`; Fixture B receives wider epistemic uncertainty and lower confidence.

ElevenVector must not automatically shrink all low-confidence probabilities toward 50% merely to communicate uncertainty. Probability calibration and uncertainty estimation are separate statistical problems.

## Prediction uncertainty representation

V1 should preserve at least:
- point probability `p`;
- confidence class;
- data-quality vector;
- model disagreement/dispersion if an ensemble is used.

Preferred future extension:
- probability interval or credible/confidence interval derived from bootstrap/ensemble uncertainty.

Example UI-safe output:

```text
Home win: 64%
Model confidence: Medium
Data quality: 68/100
Key gaps: current availability, xG coverage
```

The exact numerical `68/100` is display summarisation of the vector, not the value fed directly into the football model.

## Overall data-quality summary

A single `DQ_overall` may be used for ranking/display/monitoring, but cannot replace the vector.

Draft structure:

`DQ_overall = sum(w_d * Q_d)`

subject to hard caps and with weights summing to 1.

Weights reflect operational importance, not statistical feature coefficients.

Initial design principle:
- identity, team-performance and availability/lineup quality should receive substantial importance;
- weather should normally carry modest quality weight because weather itself is often a modest football effect;
- market quality matters heavily for betting-actionability but should not dominate intrinsic football-data quality.

A separate `DQ_betting` summary may therefore be preferable to forcing football evidence and market evidence into one scalar.

## Recommended two-summary design

### Football Evidence Quality (`FEQ`)
Derived from:
- identity;
- history;
- team performance;
- advanced metrics;
- player performance;
- lineup;
- availability;
- schedule/context;
- weather.

### Betting Actionability Quality (`BAQ`)
Derived from:
- bookmaker confirmation;
- market availability;
- odds freshness;
- complete market sides/outcomes;
- market mapping integrity.

This prevents a data-rich football prediction with no current William Hill price from being mislabelled as a poor football model, and prevents a fresh market quote from hiding poor football evidence.

## Confidence calculation

Confidence should ultimately depend on at least:

1. `FEQ`;
2. model historical calibration for that competition/data class;
3. prediction-stage maturity (`EARLY`, `PRE_XI`, `CONFIRMED_XI`, `FINAL_PRE_KICKOFF`);
4. ensemble/model dispersion;
5. source conflicts;
6. distribution shift / unseen competition conditions;
7. sample-size sufficiency for team/player features.

Conceptual form:

`Confidence = g(FEQ, calibration, stage, dispersion, conflict, sample_size)`

This function must be empirically calibrated; it must not be a cosmetic conversion of `FEQ` alone.

## Coverage-class priors

Competition empirical coverage class provides a prior for expected domain quality, but runtime evidence wins.

- `A_RICH`
- `B_BROAD`
- `C_BASIC`
- `D_DEGRADED`
- `U_UNKNOWN`

Examples from Gate 1 first samples:
- `A_RICH`: Germany 2. Bundesliga and several tested top flights;
- `B_BROAD`: France Ligue 2, Norway Eliteserien;
- `C_BASIC`: Bulgaria First League, South Korea K League 1.

A competition class must never hard-code a permanent score. Providers change coverage; individual fixtures differ.

## Graceful degradation examples

### Rich match
Evidence:
- xG/xA and broad team stats;
- player box history;
- fresh injuries;
- projected/confirmed XI;
- fresh William Hill markets.

Enabled modules:
- baseline;
- advanced chance quality;
- player impact;
- availability;
- lineup/rotation;
- context/weather;
- market benchmark.

### Broad match
Evidence:
- broad stats/player box;
- no xG/xA;
- reasonable availability.

Behaviour:
- advanced xG module disabled;
- other performance modules remain;
- confidence reduced versus empirically comparable rich matches.

### Basic match
Evidence:
- results;
- lineup/basic stats;
- no player box/xG;
- incomplete availability.

Behaviour:
- baseline strength + form/home-away + schedule/context remain;
- player/advanced modules reduced or disabled;
- stronger uncertainty penalty;
- recommendation threshold should become stricter once betting policy is designed.

### Degraded match
Evidence:
- fixtures/results/history and possibly market only.

Behaviour:
- prediction may still be produced if the validated degraded model supports that competition;
- confidence low;
- no claim that the same model depth was used as an A-grade fixture;
- system may return `PASS / INSUFFICIENT EDGE-CONFIDENCE` rather than force a bet.

## No-bet / pass principle

ElevenVector is a decision engine, not a pick generator. A fixture may have a most-likely outcome without being a valid recommendation.

Later betting policy will combine:
- calibrated probability;
- market price;
- expected value;
- confidence;
- FEQ/BAQ;
- edge uncertainty;
- minimum sample/coverage rules.

The system must be allowed to return `PASS`.

## Backtesting requirements

Backtests must stratify results by:
- competition;
- coverage class;
- FEQ bands;
- prediction stage;
- market type;
- odds range/favourite status;
- availability/lineup state;
- model version.

A global accuracy number is insufficient and potentially misleading.

Key calibration metrics should include:
- log loss;
- Brier score;
- calibration curves / expected calibration error;
- ranked probability score for 1X2 where appropriate;
- ROI/yield only as a betting-policy metric, not as the sole model-quality metric.

## Gate 1 decisions still required

Before quality/degradation design freezes:
- exact feature importance groups used for completeness scoring;
- freshness curves/TTLs;
- domain quality exponents;
- FEQ display weights;
- BAQ formula;
- hard confidence caps;
- minimum module activation thresholds;
- confidence function and classes;
- how ensemble uncertainty is estimated;
- competition-specific calibration hierarchy for small samples.

These parameters should be informed by empirical backtests rather than selected for visual neatness.