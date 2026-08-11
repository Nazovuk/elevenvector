# ElevenVector Prediction Model Architecture

**Status:** Gate 1/2 bridge — mathematical design draft

## Objective

ElevenVector must estimate calibrated probability distributions for football outcomes rather than produce deterministic picks. V1 outputs must include at minimum:

- `P(Home)`
- `P(Draw)`
- `P(Away)`
- `P(BTTS Yes)` / `P(BTTS No)`
- `P(Over 2.5)` / `P(Under 2.5)`
- expected home goals `lambda_home`
- expected away goals `lambda_away`
- model confidence distinct from probabilities
- FEQ / BAQ and model-stage metadata

The model must remain operational across `A_RICH`, `B_BROAD`, `C_BASIC` and degraded data classes without silently imputing absent high-value evidence.

## Fundamental design choice: layered probabilistic ensemble

ElevenVector should not rely on one monolithic formula. The canonical architecture is a layered ensemble in which structurally different models estimate related quantities and are later calibrated/blended.

Proposed V1 family:

1. **Dynamic strength model** — team attack/defence and overall latent strength.
2. **Goal-intensity model** — estimates home/away scoring intensities.
3. **Dependent score model** — converts intensities into a joint scoreline distribution with draw/low-score correction.
4. **Result-discriminative model** — direct 1X2 model as a structural cross-check.
5. **Player/availability adjustment layer** — modifies latent strengths/intensities from expected personnel.
6. **Context adjustment layer** — schedule, rotation, importance, weather and venue context.
7. **Market-independent calibration layer** — calibrates raw football probabilities from historical out-of-sample forecasts.
8. **Market benchmark layer** — compares calibrated intrinsic probabilities with de-vigged William Hill prices; it does not define the intrinsic football forecast.
9. **Decision layer** — edge, uncertainty, FEQ/BAQ and betting policy; may return `PASS`.

The architecture must preserve each component forecast so disagreement can be measured rather than hidden.

## 1. Dynamic latent team strength

Each team has time-varying latent components rather than a single static rating:

- `A_i(t)` — attacking strength
- `D_i(t)` — defensive strength
- `S_i(t)` — general result strength / Elo-like rating
- optional home/away-specific deviations

These must evolve through time with recency weighting or a state-space update. Old results should decay rather than remain equally influential forever.

### Recency weighting

Candidate weight for a match observed `delta_days` ago:

`w_time = exp(-ln(2) * delta_days / half_life)`

Half-life must be learned or validated by league/data class; it is not frozen globally.

A match six months ago therefore contributes less than a match last week, but is not necessarily discarded.

### Opponent adjustment

Raw last-five form is not a sufficient strength measure. Every performance observation is conditioned on opponent quality.

Conceptually:

`adjusted_performance = observed_performance - expected_performance_given_opponent`

The expected value is generated from the current latent strengths of both teams and competition environment.

A narrow win against an elite opponent may therefore be more informative than a large win against a weak opponent.

### Competition environment

Each competition-season has league-level baselines:

- average home goals
- average away goals
- draw rate
- home-advantage level
- scoring dispersion
- BTTS rate
- temporal scoring trend

Team parameters are estimated relative to these baselines. This avoids treating 1.40 goals/game identically in leagues with materially different scoring environments.

## 2. Baseline goal-intensity model

The primary generative path estimates expected goals for each side.

Canonical log-link structure:

`log(lambda_home) = mu_home + A_home - D_away + H + X_home`

`log(lambda_away) = mu_away + A_away - D_home + X_away`

where:

- `mu_home`, `mu_away` are competition-season scoring baselines;
- `A_*` are current attack-strength deviations;
- `D_*` are defensive-strength deviations, sign-defined consistently;
- `H` is residual home advantage not already encoded in home-specific team components;
- `X_*` contains validated contextual/player adjustments.

Use of a log link guarantees positive intensities.

### Identifiability

Attack and defence parameters require constraints such as zero-sum league centring or equivalent regularisation. Otherwise multiple parameter combinations can describe the same intensities.

### Hierarchical shrinkage

Small-sample clubs, promoted teams and early-season estimates must shrink toward competition priors rather than overreact to a few matches.

Conceptually:

`theta_team_posterior = shrink(theta_team_raw, theta_league_prior, effective_sample_size)`

The exact estimator may be empirical Bayes, Bayesian hierarchical estimation or penalised likelihood; implementation choice remains open until benchmarked.

## 3. What enters team attack and defence strength

Strength cannot equal goals scored/conceded alone.

### Universal baseline features

Available even in relatively data-poor leagues:

- goals for/against
- match outcome
- opponent strength
- home/away status
- red-card state where reconstructable
- recency
- competition type/importance

### Broad-performance features

When available:

- shots / shots on target
- big chances
- possession only as contextual evidence, not intrinsic superiority
- key passes / final-third progression
- set-piece creation/concession
- defensive actions

### Advanced chance-quality features

When sufficient quality exists:

- xG for/against
- xA / shot-creation quality
- expected-goals-on-target or goalkeeper prevention measures where provider methodology is accepted

Advanced features form a separate module. Their absence does not create zeros and does not invalidate the baseline strength estimator.

## 4. Performance decomposition and double-counting control

The same underlying football event may appear in several features. ElevenVector must prevent naive double counting.

Examples:

- goals and xG are correlated;
- shots on target are embedded in xG evidence;
- possession and final-third entries overlap;
- player goals contribute to team goals;
- market odds reflect many publicly visible injuries and strength signals.

Design rule: features are organised into information families. Within each family, dimensionality reduction, regularisation or explicitly selected representative features should be used. Module outputs are blended, not every raw metric independently assigned a hand-written multiplier.

No formula such as `+5% for form +4% for xG +3% for shots +2% for possession` is permitted.

## 5. Dependent scoreline distribution

Independent Poisson goals are a useful baseline but football scores are not perfectly independent and low-score draws require special handling.

V1 should benchmark at least:

### Model P0 — Independent Poisson

`H ~ Poisson(lambda_home)`

`A ~ Poisson(lambda_away)`

`P(H=h, A=a) = Pois(h;lambda_home) * Pois(a;lambda_away)`

Useful as transparent baseline and unit-test reference.

### Model P1 — Dixon–Coles adjusted Poisson

Apply the standard low-score dependence correction to `0-0`, `0-1`, `1-0`, `1-1`, with a dependence parameter estimated from historical data.

This should be the default classical benchmark because football-specific low-scoring dependence is directly addressed while retaining interpretability.

### Model P2 — Dynamic bivariate Poisson

Benchmark a bivariate/dependent Poisson family whose goal intensities evolve over time. This can capture score dependence more generally than independent Poisson and provides a natural dynamic-state framework.

### Selection rule

No score model is declared winner by elegance. Selection must be based on rolling out-of-sample log loss, ranked probability score, goal-distribution calibration and market-specific calibration across the coverage classes.

## 6. Deriving markets from the score matrix

Given joint score probabilities `P(h,a)` over a sufficiently wide score grid:

`P(Home) = sum_{h>a} P(h,a)`

`P(Draw) = sum_{h=a} P(h,a)`

`P(Away) = sum_{h<a} P(h,a)`

`P(BTTS Yes) = sum_{h>=1,a>=1} P(h,a)`

`P(Over 2.5) = sum_{h+a>=3} P(h,a)`

The score grid must extend sufficiently far that truncated residual mass is negligible and monitored.

Using one coherent joint distribution ensures 1X2, BTTS and totals are probabilistically consistent rather than produced by unrelated heuristics.

## 7. Direct result model as a structural challenger

A separate discriminative model should estimate 1X2 probabilities directly from pre-match features. Candidate families:

- multinomial logistic regression with regularisation;
- gradient-boosted trees after sufficient dataset maturity;
- ordinal/cumulative alternatives only if validated for football outcome structure.

Purpose:

- detect systematic weaknesses in the score model;
- capture nonlinear interactions the generative model misses;
- supply ensemble diversity.

The discriminative model must not replace the generative score model because ElevenVector also requires coherent BTTS/totals/score probabilities.

## 8. Elo-like result strength

Maintain a dynamic result-strength rating `S_i(t)` independent from attack/defence parameters.

Update concept:

`S_i(t+1) = S_i(t) + K_eff * (actual - expected)`

but V1 should improve classical Elo by considering:

- competition strength / cross-league uncertainty
- home advantage
- margin of victory with saturation
- recency / inactivity
- promoted/new-team priors
- red-card-distorted matches where evidence exists

Elo is used as:

1. a compact opponent-strength signal;
2. a challenger model;
3. an initialisation/prior aid for sparse teams;
4. not an unquestioned source of final probabilities.

## 9. Recent form without last-five superstition

User-visible last five remains useful context, but the model should use rolling weighted history.

Candidate windows:

- short: ~5 matches / recent weeks
- medium: ~10–15 matches
- long: current season + carry-over prior

Rather than assigning fixed weights manually, derive features such as exponentially weighted residual performance after opponent adjustment.

The model should detect regime changes — manager change, major transfer turnover, promotion — and reduce reliance on stale history where justified.

## 10. Home/away strength

Home advantage has two levels:

1. competition-wide home advantage;
2. team-specific home/away deviation.

Team-specific deviations must be shrunk strongly when sample size is small. A club with three home matches must not receive an extreme home-strength coefficient.

Neutral venue forces home advantage toward zero and disables inappropriate home-specific contextual effects.

## 11. Player impact architecture

Player impact should adjust expected team strength, not be added as arbitrary probability points.

For each player `j`, estimate role-specific offensive/defensive contribution `PI_j` with uncertainty.

Candidate evidence:

- minutes and starts
- position/role
- goals/assists
- xG/xA where available
- key passing/shooting contribution
- defensive actions
- goalkeeper shot-stopping evidence
- team performance with participation, regularised heavily to control confounding

Expected lineup contribution:

`XI_strength = sum_j P(start_j) * PI_j + bench/rotation depth terms`

Confirmed XI replaces projected start probabilities with observed starters.

Fixture adjustment is relative to the team's normal expected lineup, not absolute squad value:

`Delta_XI = XI_strength_fixture - XI_strength_baseline`

Then `Delta_XI` modifies attack/defence latent terms or goal intensities according to player role.

This avoids double counting a star player's historical impact already embedded in team strength. Only the difference between expected personnel for this fixture and the personnel composition underlying recent team strength is adjusted.

## 12. Availability state as probability, not binary fiction

Before confirmed lineups, player participation can be uncertain.

Example mapping is learned/calibrated, not hard-coded forever:

- available: high start/availability probability conditioned on normal role
- questionable: probability distribution
- doubtful: lower distribution
- confirmed out: zero

Projected forecast marginalises over lineup uncertainty:

`P(outcome) = sum_lineups P(outcome | lineup) * P(lineup)`

Exact enumeration is infeasible for large squads; Monte Carlo lineup sampling or analytic expected-strength approximation can be used.

Confirmed-XI stage removes much of this uncertainty and should generally increase model confidence.

## 13. Rotation model

Rotation risk is a latent probability of deviation from the normal strongest/expected XI.

Candidate inputs:

- days since previous match
- days until next match
- minutes accumulated by likely starters over 7/14/21 days
- travel
- competition priority
- first/second-leg state
- manager historical rotation tendency
- explicit press-conference/team evidence
- prior lineup changes in analogous schedule situations

Output should include:

- expected number of starter changes
- expected weighted XI-strength loss/gain
- uncertainty

Rotation should influence prediction only through expected personnel/role changes and perhaps tactical uncertainty; there is no generic `busy schedule = -5%` penalty.

## 14. Fatigue and fixture congestion

Fatigue must distinguish team schedule density from actual player load.

Preferred player-load feature:

`load_j = sum recent_minutes_j * decay(days_since_minutes)`

Team load aggregates likely starters rather than all registered players equally.

Context terms may interact with:

- travel distance/time zones
- extra time in prior knockout matches
- rest asymmetry versus opponent
- age/profile only if empirically useful

Coefficients must be learned from historical out-of-sample data and regularised. Effects may be nonlinear.

## 15. Match importance and incentive

Importance is not a universal positive multiplier for the stronger team.

Canonical contexts include:

- title race
- relegation
- qualification/playoffs
- knockout leg and aggregate state
- cup priority
- dead-rubber likelihood
- must-win asymmetry

These may affect pace, draw utility, risk-taking and rotation. Therefore context should enter separate goal/tempo/draw features rather than simply adding probability to the supposedly more motivated side.

Example: a second-leg favourite protecting a two-goal lead may have higher progression probability but lower match-win probability and lower expected tempo.

## 16. Weather and venue

Weather is a modest conditional module, not a narrative override.

Candidate interactions:

- extreme heat × tempo/fatigue
- strong wind × crossing/long-ball/set-piece patterns
- heavy precipitation × surface/shot quality

Only empirically demonstrated effects survive model selection. Ordinary weather should have near-zero influence after regularisation.

Venue factors:

- altitude
- travel
- neutral venue
- artificial surface where reliable
- attendance/home advantage where reliable

No feature is included merely because it sounds plausible.

## 17. Manager change and regime shifts

Manager changes can invalidate old tactical data, but arbitrary 'new manager bounce' bonuses are prohibited.

Candidate treatment:

- regime-change flag
- reduce effective weight of pre-change tactical/performance observations
- model post-change residual performance as new evidence accumulates
- retain longer-term squad/player strength priors

This separates team talent from tactical regime.

## 18. Cross-competition and cup matches

Last official matches should include all competitions but observations need competition/context weights.

A cup match against a semi-professional opponent must not be equivalent to a league match against a peer.

Cross-competition adjustment uses:

- opponent latent strength
- competition importance
- lineup strength actually fielded
- home/away/neutral context

Domestic cup results can therefore update team/player evidence without contaminating league strength naively.

## 19. Market odds: benchmark, not football truth

Intrinsic football probabilities must be generated independently of current William Hill odds for the primary model.

Reason:

If bookmaker probability is used as an input and then the same bookmaker is used to calculate edge, the model can become circular and obscure whether ElevenVector has independent information.

Canonical design:

### Intrinsic forecast

`p_intrinsic = football_model(features_without_target_bookmaker_odds)`

### Market benchmark

`p_WH_fair = de_vig(WilliamHill_odds)`

### Edge

`edge = p_intrinsic_calibrated - p_WH_fair`

A separate experimental **market-aware ensemble** may later use consensus-market priors for pure predictive accuracy, but it must be evaluated separately and never masquerade as independent edge generation.

## 20. Calibration layer

Raw model probabilities are not trusted merely because the ranking is good.

Every model/version must undergo rolling out-of-sample calibration.

Candidate methods:

- logistic/Platt-style calibration for binary markets;
- isotonic regression where sample size supports it;
- multinomial calibration for 1X2;
- hierarchical calibration by competition/data class when individual league samples are too small.

Calibration selection itself must be trained only on historical folds.

The calibrated probability is the probability exposed to edge calculations.

## 21. Hierarchical calibration for small leagues

Small leagues may not provide enough historical forecasts for stable league-specific calibration.

Use partial pooling:

`league_calibration = shrink(local_calibration, coverage_class/regional/global_calibration, sample_size)`

Possible hierarchy:

1. competition
2. comparable competition/coverage class
3. region
4. global football prior

This avoids both overfitting tiny samples and pretending every league behaves identically.

## 22. Ensemble architecture

Proposed V1 candidate components:

- `M_DC`: dynamic Dixon–Coles score model
- `M_BP`: dynamic bivariate Poisson challenger
- `M_ELO`: Elo/result-strength model
- `M_DISC`: discriminative 1X2 model
- optional `M_ADV`: rich-data advanced chance-quality model

The final ensemble must be learned from rolling out-of-sample predictions.

For 1X2:

`p_ensemble = combine(p_DC, p_BP, p_ELO, p_DISC, p_ADV_masked)`

Combination candidates:

- constrained nonnegative log-loss-optimised weights
- Bayesian model averaging
- stacking with regularisation

Weights may vary by coverage class if justified, because `M_ADV` should have less/no weight when xG/player data is absent.

No component is assigned permanent weight by subjective preference.

## 23. Ensemble disagreement

Let component probabilities for an outcome be `p_m`.

Model dispersion can be measured by weighted variance or Jensen–Shannon divergence across full probability vectors.

High disagreement does not directly change the point probability arbitrarily; it contributes to lower model confidence and may raise recommendation thresholds.

This is one of the core epistemic-uncertainty signals.

## 24. Prediction stages

ElevenVector produces distinct snapshots:

### EARLY
Days before kickoff.

Uses:
- long/short-term team strength
- preliminary availability
- schedule/context
- projected lineups with high uncertainty

### PRE_XI
Closer to kickoff after press/team news.

Improved availability and rotation estimates.

### CONFIRMED_XI
Official starting lineups known.

Player and role adjustments become substantially more certain.

### FINAL_PRE_KICKOFF
Latest allowed evidence/odds/weather snapshot before kickoff.

These snapshots must not overwrite one another; backtesting evaluates exactly what was knowable at each stage.

## 25. Probability uncertainty

Point estimates alone are insufficient.

Preferred V1 uncertainty sources:

- bootstrap/resampling of historical data
- parameter uncertainty where model exposes it
- projected-lineup Monte Carlo
- ensemble disagreement
- data-quality degradation

Output may initially expose a confidence class while retaining internal distribution/interval estimates.

A future numerical interval could report, for example, that estimated home-win probability is 0.62 with an epistemic interval derived from model/data uncertainty. The interval method must be calibrated for empirical coverage before being user-facing.

## 26. Model confidence architecture

Confidence is not `max(P(Home),P(Draw),P(Away))`.

Conceptual inputs:

- FEQ
- historical calibration quality for relevant competition/class
- effective sample size
- stage maturity
- ensemble dispersion
- lineup uncertainty
- unresolved source conflicts
- distribution-shift flags

Conceptual latent confidence score:

`C* = g(FEQ, calibration_quality, sample_size, stage, dispersion, lineup_uncertainty, conflicts, shift)`

Map `C*` to explicit classes only after backtesting:

- LOW
- MEDIUM
- HIGH
- optionally VERY_HIGH if justified

No aesthetically chosen thresholds should be frozen before empirical evaluation.

## 27. Recommendation / PASS architecture

Prediction and betting recommendation are separate.

For market outcome `k`:

- calibrated probability `p_k`
- William Hill decimal odds `o_k`
- market fair probability `m_k`
- raw expected value `EV_k = p_k * o_k - 1`
- edge `e_k = p_k - m_k`

But the actionable edge must account for uncertainty.

Candidate conservative metric:

`edge_conservative = lower_confidence_bound(p_k) - m_k`

or an empirically calibrated equivalent using forecast-error distributions.

A recommendation requires all of:

- market confirmed/fresh enough
- BAQ threshold
- FEQ/confidence threshold
- positive edge after uncertainty allowance
- minimum historical calibration support for the market/data class
- no hard integrity/conflict caps

Otherwise output is `PASS`.

The threshold must be optimised on historical out-of-sample performance with strong overfitting controls; ROI alone is insufficient.

## 28. Top Picks ranking

`Top Picks` must not rank simply by win probability.

A 78% favourite at price 1.20 may be a worse decision than a calibrated 56% outcome at price 2.05.

Candidate ranking objective is a versioned Actionability Score based on:

- conservative expected edge
- confidence
- FEQ
- BAQ
- calibration support
- odds liquidity/freshness proxy where available

This score is for ranking valid candidates after hard PASS gates. It must not rescue a match that failed minimum actionability.

## 29. Market-specific modelling

### 1X2
Primary source: joint score distribution plus direct-result ensemble.

### BTTS
Primary source: joint score distribution. A separate binary challenger may later be trained if it materially improves calibration.

### O/U 2.5
Primary source: joint score distribution. Separate totals challenger can be benchmarked.

The coherent score model remains important because it links all three markets and prevents contradictory base forecasts.

## 30. Backtesting protocol

Random train/test splitting is forbidden for time-series forecasting.

Use rolling-origin / walk-forward evaluation:

1. train only on information available before cutoff `t`;
2. predict future fixtures;
3. advance cutoff;
4. optionally refit/update;
5. aggregate truly out-of-sample forecasts.

All feature generation must be timestamp-safe.

Evaluation strata:

- league
- region
- coverage class
- FEQ band
- prediction stage
- favourite/underdog odds range
- market type
- season phase
- home/away
- lineup certainty

## 31. Core evaluation metrics

### Probability quality

- log loss
- Brier score
- Ranked Probability Score for 1X2
- calibration curves
- calibration intercept/slope
- Expected Calibration Error only as supplemental summary

### Distribution quality

- scoreline log likelihood
- goal-count calibration
- draw calibration
- BTTS calibration
- totals calibration

### Decision quality

- ROI/yield
- closing-line value where obtainable
- number of bets / selection rate
- maximum drawdown
- risk-adjusted return
- performance by edge/confidence band

No model is promoted solely because a small backtest happened to be profitable.

## 32. Baselines ElevenVector must beat

Before complexity is justified, every advanced model must outperform or add calibrated value beyond simple baselines:

- league home/draw/away base rates
- simple Elo
- independent Poisson using rolling goals
- Dixon–Coles with basic attack/defence
- de-vigged bookmaker probabilities as a predictive benchmark where available

If a complicated model cannot beat simpler baselines out of sample, it does not ship merely because it is sophisticated.

## 33. Leakage controls

Forbidden leakage examples:

- using final lineups in an EARLY prediction backtest
- using an injury return date learned later
- using final closing odds when evaluating a forecast generated the prior morning unless specifically labelled as closing-line benchmark
- using completed-season aggregate player stats to predict matches earlier in that season without reconstructing the pre-match cumulative state
- recalculating historical Elo/form with future matches included

Every feature needs an `as_of` state.

## 34. Versioned model registry

Every prediction snapshot records:

- data-contract version
- feature-engineering version
- latent-strength version
- score-model version
- player-adjustment version
- calibration version
- ensemble version
- confidence-policy version
- betting-policy version

This allows historical forecasts to be reproduced and prevents silent model drift.

## 35. Initial mathematical hypothesis to test

ElevenVector's leading V1 hypothesis is:

**A dynamic, hierarchically regularised Dixon–Coles/bivariate-Poisson goal model, seeded and cross-checked by Elo-like strength, enriched by opponent-adjusted performance and incremental player/availability/context adjustments, then calibrated and stacked with a direct 1X2 challenger, will provide a robust interpretable core across heterogeneous leagues.**

This is a hypothesis, not a conclusion.

It wins only if walk-forward validation demonstrates better probability calibration and/or decision value than simpler models.

## 36. Explicit non-goals

V1 will not:

- use a language model to invent probabilities;
- assign subjective hand-written percentage bonuses to injuries/form/weather;
- use market value as a proxy for match probability without calibration;
- use raw last-five win percentage as the core model;
- assume independent goals without testing dependence corrections;
- assume xG is universally available;
- force identical model specification across all coverage classes;
- force a betting selection from every match;
- optimise solely for historical ROI.

## 37. Next design work

Before implementation, freeze and test:

1. exact V1 feature dictionary and transformations;
2. latent-strength state update specification;
3. score-model candidates and parameter estimation methods;
4. promoted/new-team priors and cross-season carry-over;
5. opponent-adjusted rolling-performance formula;
6. player-impact estimator and double-counting control;
7. expected-lineup / rotation Monte Carlo design;
8. calibration hierarchy;
9. ensemble stacking protocol;
10. uncertainty/confidence estimator;
11. PASS/actionability gates;
12. backtesting dataset and walk-forward protocol;
13. benchmark acceptance criteria.

No model coefficients or thresholds are to be selected because they 'feel right'. Parameters must be estimated, calibrated or explicitly treated as priors and validated out of sample.