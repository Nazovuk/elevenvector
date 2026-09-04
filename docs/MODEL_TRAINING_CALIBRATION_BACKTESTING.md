# ElevenVector Model Training, Calibration & Backtesting Protocol

M13.30 finite-scope B3 implementation: see
[finite competition support and matched research v2](M13_30_FINITE_B3_SCOPE.md).
New scope decisions use only each fold's training partition. The 1,832-row M6
evidence authority remains immutable; fit eligibility is a separate versioned
policy. Statistical confidence and promotion remain independent gates.

**Status:** Gate 1/2 bridge — canonical research design draft

## Objective

ElevenVector is not allowed to promote a model because it sounds sophisticated or performs well on one historical sample. Every model, feature family, calibration method and betting rule must earn promotion through leakage-safe rolling out-of-sample evidence.

The research objective is not maximum in-sample accuracy. It is stable, calibrated probability estimation under real pre-match information constraints, with honest uncertainty and reproducible comparisons against simple baselines and bookmaker benchmarks.

## 1. Three separate optimisation problems

The system separates:

1. **football probability estimation** — estimate the true outcome distribution as well as possible;
2. **probability calibration** — ensure stated probabilities correspond to empirical frequencies;
3. **betting decision policy** — determine whether the calibrated probability and available William Hill price create a sufficiently robust opportunity.

These must not be trained as one opaque objective.

A model can be a strong football forecaster and a poor betting strategy. A profitable historical strategy can also be statistically fragile or overfit.

## 2. Research model families

At minimum, every production candidate is compared with the following baselines/challengers.

### B0 — league prior

Competition-season home/draw/away base rates, adjusted only for home status where applicable.

Purpose: absolute floor. Any sophisticated model that cannot beat this consistently has failed.

### B1 — Elo/result-strength baseline

Dynamic Elo-like team strength with league home advantage and calibrated mapping to 1X2 probabilities.

Purpose: strong simple benchmark requiring relatively little data.

### B2 — independent Poisson

Attack/defence strengths mapped to independent home/away goal intensities.

Purpose: transparent generative baseline for 1X2, BTTS and totals.

### B3 — Dixon–Coles

Time-weighted attack/defence model with low-score dependence correction.

Purpose: classical football-specific benchmark.

### C1 — dynamic/dependent score model

Candidate dynamic bivariate Poisson or related dependent count model with time-varying latent strengths.

### C2 — direct discriminative result model

Regularised multinomial logistic regression initially; gradient boosting becomes eligible after sufficient historical sample exists.

### C3 — player/context augmented score model

Generative model with validated XI, availability, fatigue, rotation and context modules.

### E1 — intrinsic ensemble

Leakage-safe blend of qualified intrinsic football models. Target bookmaker odds are excluded.

### E2 — experimental market-aware ensemble

May use consensus market information for pure forecasting research. It is never used to claim independent William Hill edge and is evaluated separately from E1.

## 3. Estimation hierarchy

Complexity is introduced only when justified by data.

Preferred progression:

1. penalised maximum likelihood / empirical Bayes for transparent baseline models;
2. hierarchical partial pooling for league/team/player sparse samples;
3. state-space/Bayesian dynamic models when they materially improve rolling forecasts;
4. flexible ML only after feature history and sample size support it.

A Bayesian model is not automatically superior because it is Bayesian. A tree model is not automatically superior because it is nonlinear. Promotion is empirical.

## 4. Dynamic team-strength estimation

For each prediction timestamp `t`, latent team state is estimated using only matches completed before `t`.

Candidate recency likelihood weight:

`w_m = exp(-ln(2) * age_days_m / h)`

where half-life `h` is a hyperparameter selected inside historical training windows, not on the final test period.

Attack/defence parameters are league-centred and regularised.

Early season/new team uncertainty is handled through hierarchical priors and carry-over rules defined in Feature Engineering Specification.

No future match, future lineup, future transfer outcome or later corrected statistic may enter the state used at timestamp `t`.

## 5. Dixon–Coles estimation

Dixon–Coles benchmark should estimate:

- team attack parameters;
- team defence parameters;
- home advantage;
- league scoring baseline;
- low-score dependence parameter `rho`;
- recency decay parameter or candidate half-life.

Use constrained/regularised likelihood with identifiability constraints.

The low-score adjustment is applied only where mathematically valid; fitted parameters must be checked so all joint probabilities remain non-negative.

Dixon–Coles is a benchmark, not a guaranteed production winner.

## 6. Dynamic dependent score model

Candidate model family should permit:

- time-varying attack and defence states;
- home/away goal dependence;
- league-level partial pooling;
- optional covariates from XI/context modules;
- posterior/predictive uncertainty where computationally practical.

State evolution candidates include random walk, local-level state space or autoregressive persistence.

The state-noise variance controls how rapidly a team's estimated strength can change. It must be learned/validated rather than chosen because a particular trajectory looks plausible.

## 7. Direct discriminative model

Initial direct 1X2 challenger: regularised multinomial logistic regression.

Why start here:
- interpretable;
- strong bias/variance control;
- robust benchmark for correlated engineered features;
- easier calibration diagnosis than high-capacity ML.

Gradient-boosted trees become a challenger only when:
- enough historical fixtures exist;
- feature availability is stable;
- walk-forward validation supports nonlinear gain;
- calibration can be controlled.

No random forest/neural network/transformer is included merely for sophistication.

## 8. Training data snapshots

A training row is not simply a fixture plus final database values.

Every historical prediction example must reconstruct the information set available at the chosen prediction stage:

- `EARLY`
- `PRE_XI`
- `CONFIRMED_XI`
- `FINAL_PRE_KICKOFF`

Historical features must respect `observed_at <= prediction_timestamp`.

If a provider does not supply historical observation timestamps for an information type, that feature cannot be treated as known historically unless a defensible reconstruction rule exists.

This is essential for injuries, expected lineups, odds, weather and late news.

## 9. Walk-forward evaluation

Random train/test splits are prohibited for final model evaluation.

Canonical procedure:

1. choose historical training origin;
2. fit models using only information available through cutoff `T`;
3. predict a future evaluation block `(T, T+k]`;
4. freeze predictions;
5. reveal results;
6. advance cutoff;
7. refit/update according to production-like schedule;
8. repeat.

Evaluation blocks may be matchday, week or another operationally appropriate interval.

This simulates actual deployment and captures regime drift.

## 10. Nested hyperparameter selection

Hyperparameters must not be selected using the final out-of-sample evaluation period.

Examples:
- recency half-life;
- regularisation strength;
- state transition variance;
- number of rolling windows;
- gradient-boosting depth/learning rate;
- calibration method;
- ensemble constraints.

Use inner rolling validation within each research/training period or a stable earlier development period. Final holdout remains untouched until candidate specification is frozen.

## 11. Competition hierarchy and pooling

One global model may underfit league structure; fully separate league models may overfit smaller competitions.

Preferred hierarchy:

- global/shared structural parameters where sensible;
- region/coverage-class priors where empirically useful;
- competition-specific baselines/home advantage;
- team-specific latent states;
- player-specific effects with strong shrinkage.

Pooling level is itself validated.

Coverage classes (`A_RICH`, `B_BROAD`, `C_BASIC`, `D_DEGRADED`) may define different eligible feature sets and model specifications, but not arbitrary performance bonuses.

## 12. Missing-data model routing

At prediction time determine model specification from available evidence, not league reputation alone.

Example routes:

- `MODEL_RICH`: advanced chance quality + player/context modules eligible;
- `MODEL_BROAD`: broad stats/player evidence, advanced xG module absent/reduced;
- `MODEL_BASIC`: results + opponent-adjusted form + home/away + basic stats + schedule/context;
- `MODEL_DEGRADED`: validated low-information baseline only.

Training must reproduce these masks. A basic-data fixture cannot be evaluated using a rich model trained on features unavailable operationally.

## 13. Calibration

Calibration is trained only on out-of-fold predictions from the underlying model.

Candidate methods:

### Binary markets (BTTS, O/U 2.5)
- logistic/Platt calibration;
- isotonic regression when sample size is sufficient;
- beta calibration candidate.

### 1X2
- multinomial/vector scaling candidate;
- classwise calibration only if probability simplex coherence is preserved;
- hierarchical calibration by competition/coverage class for sparse leagues.

Selection criteria prioritise out-of-sample log loss, Brier/RPS and calibration diagnostics, not visual smoothness.

Over-flexible calibration on small samples is prohibited.

## 14. Calibration diagnostics

For each market and relevant subgroup report:

- reliability/calibration curve;
- observed frequency by probability bin;
- Expected Calibration Error (ECE) as descriptive metric;
- maximum calibration error where useful;
- Brier decomposition where practical;
- sample count per bin.

Do not trust a calibration curve with tiny bins.

A model saying 70% must be evaluated across enough historical predictions near that range to determine whether ~70% actually occurs.

## 15. Proper scoring rules

Primary model-quality metrics:

### Log loss

Strongly penalises confident wrong probabilities and is the primary probability-distribution objective candidate.

### Brier score

Useful for binary markets and decomposition/calibration interpretation.

### Ranked Probability Score (RPS)

Used for ordered 1X2 outcome distribution diagnostics where appropriate.

### Goal-distribution scores

For score models additionally evaluate:
- goal-count log likelihood/log score;
- calibration of total goals;
- calibration of home/away goal distributions;
- scoreline residuals.

Accuracy/hit rate is secondary and never sufficient for promotion.

## 16. Statistical uncertainty in model comparison

Tiny metric improvements are not automatically meaningful.

Model comparisons should use paired out-of-sample predictions and uncertainty estimation such as:

- block bootstrap by matchday/week to respect temporal dependence;
- paired bootstrap confidence intervals for metric differences;
- Diebold–Mariano-style forecast comparison where assumptions are appropriate;
- Bayesian posterior comparison as an optional research method.

Promotion requires evidence of practically meaningful and reasonably stable improvement, not merely `logloss 0.9981 vs 0.9984` on one sample.

## 17. Ensemble construction

No hand-written ensemble percentages.

Candidate stacking objective:

Choose non-negative weights `alpha_k`, with `sum(alpha_k)=1`, minimising rolling out-of-fold log loss of the blended probabilities.

`p_ensemble = sum_k alpha_k * p_k`

Alternative log-odds/log-pool blending may be benchmarked where theoretically useful.

Weights may be hierarchical by:
- market;
- coverage class;
- possibly competition family after sufficient sample.

But increasing segmentation requires stronger shrinkage to avoid overfit.

## 18. Ensemble disagreement

Store component forecasts.

For outcome `y`, disagreement candidate:

`Disp_y = sqrt(sum_k alpha_k * (p_{k,y} - p_{ensemble,y})^2)`

Aggregate dispersion contributes to epistemic confidence but is not itself the probability interval.

High disagreement is a warning that structurally different models interpret the match differently.

## 19. Probability uncertainty intervals

Preferred research route:

1. bootstrap/refit or posterior draws for parameter uncertainty;
2. lineup/availability scenario sampling;
3. model-family uncertainty through ensemble draws;
4. combine into predictive probability samples.

For each market store:
- point probability;
- lower/upper uncertainty interval;
- interval method/version.

V1 may launch with confidence classes before fully rigorous intervals if computational/data limitations require it, but the architecture must support intervals.

## 20. Market benchmark methodology

William Hill odds are external benchmark evidence, not labels for intrinsic model training.

For each quote snapshot:

`q_i = 1 / odds_i`

Simple proportional de-vig baseline:

`p_i_WH = q_i / sum(q)`

Also benchmark more sophisticated vig-removal methods if they materially affect edge estimates, particularly for 1X2 favourite/longshot bias.

Store both raw odds and de-vig method/version.

## 21. Opening/current/closing market distinction

Do not mix quote stages.

Research fields should distinguish:
- earliest captured price;
- price at ElevenVector prediction timestamp;
- final captured pre-kickoff/closing proxy.

Intrinsic prediction quality is evaluated independently of closing odds.

Betting research additionally evaluates Closing Line Value (CLV), because beating the eventual market price is informative even when short-run match outcomes are noisy.

CLV is diagnostic, not proof of profitability.

## 22. Edge uncertainty

Raw edge:

`edge = p_EV - p_WH_fair`

But actionable edge must account for probability uncertainty.

Conservative edge candidate:

For backing an outcome:

`edge_conservative = p_EV_lower - p_WH_fair`

where `p_EV_lower` is a calibrated lower uncertainty bound appropriate to the policy.

Until intervals are robust, use stricter confidence/FEQ thresholds rather than pretending point estimates are exact.

## 23. Betting policy is downstream

Model training must not optimise directly for historical ROI as its primary objective because:
- ROI is noisy;
- available odds vary;
- selection rules create multiple-testing risk;
- a few long-price wins can dominate small samples.

First optimise calibrated probability quality. Then design a betting policy using frozen model outputs.

Betting-policy research may consider:
- minimum calibrated edge;
- minimum conservative edge;
- FEQ/BAQ thresholds;
- confidence class;
- odds bands;
- market type;
- fractional Kelly or fixed-risk sizing later.

V1 may remain recommendation-only with no staking advice if desired.

## 24. PASS is a first-class prediction decision

Every fixture can receive probabilities; not every fixture deserves a recommendation.

Possible pass reasons:
- insufficient edge;
- insufficient FEQ;
- insufficient BAQ;
- high model disagreement;
- unresolved availability/rotation risk;
- stale market;
- unsupported/degraded model class;
- uncertainty interval crosses market fair probability materially.

PASS rates are monitored. A model that recommends almost everything is suspicious.

## 25. Promotion gates

A research candidate can become production-eligible only if it passes all relevant gates.

### Gate A — data integrity
- no known leakage;
- reproducible feature snapshots;
- identity integrity acceptable;
- missingness handled according to canonical contract.

### Gate B — probability quality
- beats required simple baseline(s) on rolling out-of-sample proper scoring rules;
- calibration acceptable;
- no catastrophic subgroup failure hidden by global average.

### Gate C — robustness
- improvement persists across multiple time blocks;
- sensible performance across coverage classes;
- no dependence on one league or short streak;
- parameter/feature behaviour stable enough for deployment.

### Gate D — operational realism
- prediction can be produced with actual free-tier/current provider evidence;
- latency/request cost acceptable;
- feature freshness matches research assumptions.

### Gate E — betting usefulness (for recommendation module)
- market benchmark comparison is leakage-free;
- edge survives conservative uncertainty policy;
- CLV/ROI diagnostics are not obviously adverse;
- enough selections exist for meaningful evaluation.

Failure of Gate E does not necessarily invalidate the football model; it invalidates the betting recommendation policy.

## 26. Champion/challenger governance

Production has one versioned champion per eligible model/data class.

Challengers run on the same frozen historical/live snapshots.

Promotion requires documented comparison; no silent replacement.

Store:
- model version;
- feature version;
- training cutoff;
- calibration version;
- hyperparameters;
- training-data fingerprint;
- code commit;
- evaluation report.

Rollback must be possible.

## 27. Drift monitoring

After deployment monitor:

- rolling log loss/Brier/RPS;
- calibration drift;
- league scoring-rate changes;
- home-advantage drift;
- provider feature-coverage drift;
- missingness changes;
- ensemble disagreement;
- market-edge distribution;
- recommendation rate;
- CLV and realised ROI as downstream diagnostics.

A provider suddenly removing xG is a data drift event, not a football-form event.

## 28. Ablation testing

Every major feature/module must justify itself.

For each candidate module compare champion versus champion-minus-module on identical walk-forward folds.

Required ablations include:
- xG/chance quality;
- player impact;
- availability;
- rotation/fatigue;
- schedule context;
- weather;
- manager regime;
- home/away team-specific effects;
- H2H if ever proposed.

A feature that does not improve proper scoring/calibration/robustness is removed even if it sounds football-intelligent.

## 29. Interaction testing

Some effects are conditional rather than additive.

Examples to test:
- fatigue × expected starter load;
- weather × tactical
