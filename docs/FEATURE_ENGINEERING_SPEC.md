# ElevenVector Feature Engineering Specification

**Status:** Prediction design — canonical draft

## Purpose

This document defines the actual mathematical inputs of ElevenVector. Terms such as `form`, `strength`, `fatigue`, `player impact`, `rotation` and `motivation` are not accepted as naked heuristics. Every model feature must be reproducible from timestamped evidence, normalized to a documented scale, evaluated out-of-sample, and disabled or degraded explicitly when the required evidence is missing.

The feature layer sits between the Canonical Data Contract and the prediction models. Provider payloads never enter prediction code directly.

## Governing principles

1. **No hand-written probability bonuses.** There is no `+5% home form`, `-7% star striker out`, or `+3% must-win` rule.
2. **Opponent adjustment is mandatory.** Raw results and raw counting stats are not comparable across schedules.
3. **Recency is continuous, not last-five magic.** Last five remains a UI summary, not the core statistical window.
4. **League environment matters.** Goals, shots, home advantage and draw rates are normalized relative to competition-season baselines.
5. **Information families prevent double counting.** Goals, xG, shots and big chances are related evidence and cannot each receive independent arbitrary multipliers.
6. **Player effects are relative to the team state already learned.** Personnel adjustment measures deviation from the lineup composition embedded in recent team strength.
7. **Missing means missing.** No unavailable feature is silently replaced by zero or a league average inside a model that was trained to interpret zero as an observation.
8. **Every transformation is prediction-time safe.** A feature at timestamp `t` may use only information observable at or before `t`.
9. **Parameters are learned using rolling out-of-sample validation.** Half-lives, shrinkage strengths, nonlinear transformations and thresholds are tuned empirically.

## Feature namespaces

V1 feature groups:

- `league_environment.*`
- `team_strength.*`
- `form_residual.*`
- `chance_quality.*`
- `home_away.*`
- `player_strength.*`
- `lineup.*`
- `availability.*`
- `rotation.*`
- `fatigue.*`
- `schedule.*`
- `context.*`
- `manager_regime.*`
- `weather.*`
- `identity_quality.*`

Market odds are not part of the primary intrinsic football feature namespace. They belong to the separate market benchmark layer.

# 1. Competition-season environment

Each competition-season `c` at prediction date `t` has rolling/shrunk baselines estimated only from matches completed before `t`.

Core baselines:

- `lg_home_goals`
- `lg_away_goals`
- `lg_total_goals`
- `lg_draw_rate`
- `lg_btts_rate`
- `lg_over25_rate`
- `lg_home_win_rate`
- `lg_home_advantage_goal_logratio`
- `lg_shots_for` / `lg_sot_for` where available
- `lg_xg_for` where available

Early-season values use hierarchical carry-over from the prior season and cross-season league priors. Current-season evidence gradually dominates as effective sample size increases.

A generic shrinkage form is:

`theta_c,t = alpha_n * theta_current + (1-alpha_n) * theta_prior`

with

`alpha_n = n_eff / (n_eff + kappa)`

where `kappa` is learned by validation and `n_eff` is recency-weighted effective sample size.

This prevents two August matchdays from redefining the scoring environment.

# 2. Time decay and effective sample size

For historical match `m` observed `d_m` days before the prediction timestamp:

`w_time(m) = exp(-ln(2) * d_m / h)`

where `h` is a validated half-life. Separate half-lives may be learned for:

- result strength;
- attack/defence process;
- tactical/process features;
- player participation;
- manager regime.

Effective sample size for weighted observations:

`n_eff = (sum w)^2 / sum(w^2)`

`n_eff` is used to drive shrinkage and uncertainty. Ten highly decayed observations must not be treated as ten fresh observations.

Candidate windows are retained for diagnostics, not as fixed model truth:

- short: approximately 30–45 days;
- medium: approximately 90–150 days;
- long: approximately 9–18 months subject to regime/season weighting.

The chosen decay parameters are selected through walk-forward validation.

# 3. Opponent-adjusted residual form

Raw form is replaced by residual performance relative to expectation.

For a team metric `y` in historical match `m`:

`r_m = y_m - E[y_m | opponent_strength, venue, league_environment, red_card_state, available_context]`

Then recent residual form:

`FormResidual_y(t) = sum_m w_m * r_m / sum_m w_m`

This can be calculated separately for:

- result / points-like strength;
- goals scored and conceded;
- xG for and against;
- shots / SOT;
- big chances;
- progression proxies.

A 1.5 xG performance is therefore positive or negative depending on what was expected against that opponent and venue.

Opponent strength used in the expectation must itself be a lagged prediction-time estimate to avoid target leakage.

# 4. Dynamic result strength / Elo family

Maintain an Elo-like state as an independent compact strength signal and benchmark.

Expected home result score:

`E_home = 1 / (1 + 10^(-(R_home - R_away + H_c)/s))`

where `H_c` is competition home advantage and `s` is a calibrated scale.

Update:

`R_i,new = R_i,old + K_eff * M_margin * W_context * (S_actual - E_expected)`

Design constraints:

- `M_margin` is saturating; 7–0 cannot be seven times as informative as 1–0;
- red-card-distorted portions can reduce update strength if reliable event timing exists;
- cross-competition updates use opponent strength and competition-strength uncertainty;
- inactivity increases uncertainty, not necessarily a deterministic downgrade;
- `K_eff` may depend on uncertainty/effective sample size rather than be globally fixed.

Elo is not the sole team-strength representation.

# 5. Attack and defence latent process features

For each team maintain dynamic attack and defence states relative to competition baseline:

- `attack_state`
- `defence_state`

Historical evidence is decomposed into information tiers.

## 5.1 Universal process evidence

Available in basic leagues:

- goals for/against;
- shots on/off target if present;
- opponent strength;
- venue;
- match state distortion such as red cards when reconstructable.

## 5.2 Broad process evidence

Where available:

- big chances;
- key passes;
- final-third entries;
- successful crosses;
- passing/progression indicators;
- defensive actions.

## 5.3 Advanced process evidence

Where available and provider methodology is stable:

- xG / xGA;
- xA;
- xGOT / post-shot quality;
- goalkeeper prevention proxies.

Each tier is a module. A richer tier may replace or compress correlated lower-level evidence rather than simply stack on top of it.

# 6. Goals versus chance-process residuals

Goals contain finishing and goalkeeper noise. When xG is available, separate process from conversion.

For attack:

`finish_residual = Goals - xG`

For defence/goalkeeping:

`concede_residual = GoalsAgainst - xGA`

These residuals are not assumed to persist fully. Persistent finishing/shot-stopping skill is estimated with strong shrinkage toward zero, because short-run conversion is noisy.

Candidate stabilized structure:

`persistent_finish = shrink(EWMA(finish_residual), 0, n_eff, player/squad evidence)`

The goal-intensity model may therefore use both underlying chance creation and a small, regularized persistent conversion component if it improves future log loss.

# 7. Shot-quality proxy when xG is unavailable

For `B_BROAD` / `C_BASIC` competitions, ElevenVector must not fabricate xG. Instead train an explicitly separate proxy model using only features that exist in those competitions.

Candidate inputs:

- shots on target;
- shots off target;
- blocked shots;
- big chances where available;
- shots inside/outside area where available;
- corners/set-piece proxies;
- opponent defensive strength;
- venue.

Output is named `chance_quality_proxy`, never `xG`.

The proxy is trained in rich competitions by masking xG and predicting future scoring/chance outcomes from the reduced feature set, then validated for transferability. Its uncertainty is larger and feeds FEQ/model confidence.

# 8. Home/away effects

Decompose home advantage:

`HomeEffect_team = HomeEffect_league + delta_team_home`

`delta_team_home` is heavily shrunk toward zero:

`delta_hat = alpha_n * delta_raw`

with `alpha_n` determined by effective home/away sample size.

Features include:

- league home advantage;
- team-specific home residual;
- team-specific away residual;
- neutral venue;
- travel asymmetry;
- altitude/surface only where reliably known and empirically useful.

No team is labelled a strong home team from a handful of games.

# 9. Cross-season state transfer

At a new season, strength is not reset and not carried at 100%.

Conceptual transition:

`theta_new0 = rho * theta_previous_final + (1-rho) * theta_structural_prior + squad_change_adjustment`

`rho` is learned and may differ across leagues with high/low roster turnover.

Squad continuity evidence may modify prior uncertainty more than point estimate until player-impact estimation is sufficiently reliable.

# 10. Promoted/relegated team priors

Promoted clubs require cross-division translation.

Do not initialize the champion of a lower league as an average top-flight team.

Estimate historical promotion translation by league pair:

`Delta_promotion = top_flight_performance - translated_lower_division_strength`

Use hierarchical partial pooling where specific league-pair history is sparse.

Initial promoted-team state is a distribution:

`theta_promoted ~ Normal(mu_translation, sigma_translation^2 + sigma_team^2)`

Uncertainty is intentionally wider and contracts as top-flight evidence arrives.

Cup/interleague matches may provide additional cross-division information but are opponent/lineup/context adjusted.

# 11. Player participation baseline

For player `j`, estimate expected participation conditional on availability and normal role.

Core quantities:

- `start_rate_ewm`
- `minutes_rate_ewm`
- `minutes_share_team`
- `recent_start_streak`
- role/position;
- substitution pattern;
- manager-regime-specific selection rate.

Normal baseline start probability:

`P0_start(j) = f(recent starts, minutes, role, manager regime, squad competition)`

This is distinct from fixture-specific start probability.

# 12. Player impact estimation

Player impact uses multiple estimators where data permits and is always regularized.

## 12.1 Top-down adjusted plus-minus style signal

When event/substitution timing permits, divide matches into lineup-stable segments. Estimate player contribution while controlling for teammates, opponents, home advantage and red-card state.

Regularized regression concept:

`y_segment = beta_home + sum_j x_j beta_j + opponent/team controls + epsilon`

with ridge / hierarchical shrinkage.

Possible targets:

- goal difference per 90;
- xG difference per 90 in rich data;
- chance-quality proxy difference in broad data.

## 12.2 Bottom-up role contribution

Where player box data exists:

Attack roles:
- non-penalty xG/xA;
- shot volume/quality;
- key passes/progression;
- goal contribution residual with shrinkage.

Defensive roles:
- defensive actions adjusted for possession/context;
- aerial/duel evidence;
- team process impact when on pitch where estimable.

Goalkeepers:
- xGOT/expected-goals-prevented where available;
- save evidence adjusted for shot volume/quality;
- otherwise heavy shrinkage.

## 12.3 Composite player posterior

The model combines top-down and bottom-up estimates according to their uncertainty, not fixed narrative weights.

`PI_j = precision_weighted(top_down_j, bottom_up_j, role_prior_j)`

Each player estimate retains posterior/estimation uncertainty. Sparse players shrink strongly to role/league priors.

Research support for regularized adjusted plus-minus and hierarchical player effects justifies benchmarking these families; ElevenVector does not assume any one implementation wins before out-of-sample tests.

# 13. Fixture-specific expected XI strength

Define normal lineup contribution already embedded in current team state:

`XI_baseline = sum_j P0_start(j) * P0_minutes_share(j) * PI_j`

For target fixture `f`:

`XI_fixture = sum_j P_start(j|f) * P_minutes_share(j|start,f) * PI_j`

Personnel delta:

`Delta_XI = XI_fixture - XI_baseline`

Split by role into attack and defence components:

- `Delta_XI_attack`
- `Delta_XI_defence`
- optional goalkeeper delta.

These deltas modify latent attack/defence or goal intensity. They are not direct probability-point adjustments.

# 14. Availability probabilities

Canonical availability evidence is converted into participation probability using an empirically calibrated model, not permanent hand-written mappings.

Candidate inputs:

- canonical availability state;
- injury reason/type;
- days since injury;
- expected return;
- training/manager evidence;
- historical return-to-start pattern;
- normal starter status;
- fixture proximity;
- confirmed squad/XI evidence.

Outputs:

- `P_available`
- `P_start_given_available`
- `P_minutes_distribution`

Confirmed out forces availability to zero. Confirmed XI forces start state to observed.

# 15. Rotation probability

Rotation is modeled player-by-player and team-level rather than as a generic penalty.

Player fixture start model inputs:

- baseline start probability;
- minutes over 3/7/14/21 days;
- previous match start/minutes;
- days since previous fixture;
- days until next fixture;
- competition/stage priority;
- aggregate score in two-leg tie;
- manager historical rotation behavior;
- travel;
- availability;
- explicit official evidence.

Team outputs:

`expected_changes = sum_j |P_start(j|f) - P0_start(j)| / normalization`

`rotation_strength_delta = Delta_XI`

`rotation_entropy` measures uncertainty in projected selection.

A team can have many changes but little strength loss if replacements are strong; this distinction is essential.

# 16. Player-load and fatigue features

Raw fixture count is not fatigue.

For player `j`:

`Load_j(t;h) = sum_m minutes_jm * exp(-ln(2) * days_since_m / h_load)`

Maintain multiple validated horizons/decays.

Additional player-load evidence:

- starts in last 7/14/21 days;
- extra-time minutes;
- travel/time-zone burden where known;
- consecutive high-minute appearances;
- return from injury.

Team fatigue is projected-XI weighted:

`TeamLoad = sum_j P_start(j|f) * Load_j`

Primary matchup feature is often asymmetry:

`RestLoadAdvantage = standardized(TeamLoad_away - TeamLoad_home)`

Effects are allowed to be nonlinear. Regularized splines/trees may discover thresholds; no fixed `three days rest = -x%` rule.

# 17. Schedule congestion

Fixture-level schedule features:

- `days_since_last_match`
- `days_until_next_match`
- `matches_last_7d`
- `matches_last_14d`
- `extra_time_last_14d`
- `travel_distance_recent` where reliable
- `rest_asymmetry`

These are context inputs to rotation and fatigue modules. They should not independently duplicate the same effect after player-load variables already explain it; model regularization/ablation tests determine residual value.

# 18. Next-fixture pressure

For rotation-sensitive cases, define a structured next-fixture importance estimate rather than simple opponent name recognition.

Inputs may include:

- competition level/stage;
- knockout status;
- aggregate state;
- opponent strength;
- days until next match;
- historical manager selection shifts before similar fixtures.

`NextFixturePressure` affects projected selection probabilities, not team football strength directly.

# 19. Match-importance and utility features

Motivation is represented through competition state and utility, not subjective prose.

Candidate state variables:

- league points gap to title/relegation/qualification thresholds;
- matches remaining;
- elimination/qualification state;
- first/second leg;
- aggregate score;
- away-goal rules only where applicable;
- group-table advancement scenarios;
- dead-rubber probability;
- draw utility asymmetry.

Potential model features:

- `must_win_home`
- `must_win_away`
- `draw_utility_home`
- `draw_utility_away`
- `protect_lead_home/away`
- `elimination_risk`

These enter tempo/goal-correlation/context models and projected rotation. They do not directly award win probability.

# 20. Manager regime change

At manager change timestamp `t0`:

- preserve structural squad/player strength;
- reduce weight on pre-change tactical/process residuals;
- increase state uncertainty;
- build manager-specific selection/formation priors as evidence arrives.

Candidate regime weight for old tactical observations:

`w_regime = gamma_pre_change < 1`

where `gamma` is learned rather than hard-coded.

No universal new-manager-bounce feature is accepted unless it improves genuine out-of-sample calibration.

# 21. Formation and tactical continuity

Where lineups/formations are reliable:

- formation frequency;
- formation change indicator;
- starter continuity;
- back-line continuity;
- goalkeeper continuity;
- attacking-unit continuity.

Continuity metric example:

`XI_continuity = weighted overlap(current/projected XI, recent baseline XI)`

Weights may reflect player importance/role rather than count all starters equally.

Tactical features are secondary until cross-provider consistency is proven.

# 22. Transfer-window and squad continuity

Squad-change features:

- weighted minutes lost from departures;
- weighted minutes/impact gained from arrivals;
- returning loans;
- number of high-impact changes;
- registration recency;
- team continuity ratio.

Preferred core measure:

`continuity = retained_expected_minutes_or_impact / prior_baseline_expected_minutes_or_impact`

Market value is not a substitute for this variable.

# 23. Red-card distorted historical matches

Red cards can corrupt simple process metrics.

If event timing exists, calculate:

- minutes at equal strength;
- minutes up/down one player;
- pre-card score/process;
- post-card process.

Preferred approach: estimate team process from game-state segments or downweight observations with long manpower imbalance.

A 60-minute ten-man defensive collapse must not receive full normal defensive-strength weight.

# 24. Game-state distortion

When historical event detail is rich, process stats should account for score effects.

Teams leading by two goals often concede possession/shots intentionally. Candidate corrections include:

- state-specific minutes (level / leading / trailing);
- score-state-adjusted shot/xG rates;
- late-game garbage-time weighting.

This is an advanced feature module; basic leagues continue without it.

# 25. Weather features

Raw weather is standardized and interacted only where football logic plus validation supports it.

Features:

- temperature deviation from moderate baseline;
- heat stress;
- wind/gust;
- precipitation rate/probability;
- humidity;
- severe-weather flag.

Potential interactions:

- heat × projected player load;
- wind × crossing/long-ball reliance when style evidence exists;
- precipitation × pitch/surface evidence.

Regularization should drive ordinary-weather effects toward zero if unhelpful.

# 26. Feature normalization

Continuous match/process variables should generally be normalized within competition-season or comparable league environment.

Robust candidate:

`z = (x - median_league) / robust_scale`

or conventional standardized residuals when distributional assumptions are adequate.

For count features exposed to different minutes/game states, use per-90 or possession-adjusted rates where appropriate.

Never globally standardize a metric whose meaning materially differs by provider methodology without provider calibration.

# 27. Feature interactions

Interactions are allowed only where statistically and football-structurally plausible. Candidates include:

- attack strength × opponent defence;
- fatigue × rotation probability;
- heat × player load;
- protecting aggregate lead × draw utility;
- home advantage × travel burden;
- player absence × replacement quality;
- promoted-team uncertainty × early-season sample size.

Gradient boosting can discover nonlinearities, but interpretable generative models should use a limited validated set.

# 28. Feature selection and redundancy control

Within each information family, use:

- regularization;
- ablation tests;
- permutation/conditional importance for challenger models;
- variance/correlation diagnostics;
- stability across rolling folds and leagues.

A feature remains in production only if it improves out-of-sample probabilistic performance or materially improves calibration/robustness in a defined data class.

Statistical significance alone is insufficient.

# 29. Data-class feature masks

## MODEL_RICH
May use:
- latent goals/result strength;
- xG/xA/chance quality;
- broad process stats;
- player impact;
- projected/confirmed XI;
- availability;
- rotation/load;
- context/weather.

## MODEL_BROAD
Uses:
- latent goals/result strength;
- broad process stats;
- chance-quality proxy where validated;
- player box/player impact if available;
- lineup/availability/rotation;
- context/weather.

No fabricated xG.

## MODEL_BASIC
Uses:
- results/goals;
- Elo/opponent strength;
- home/away;
- limited shots/basic stats;
- participation/lineup evidence if present;
- schedule/context;
- reduced player model.

## MODEL_DEGRADED
Uses only a separately validated reduced specification. If that specification lacks historical calibration for the competition class, output may be `NO_PREDICTION` rather than pretend equivalence.

# 30. Feature-stage snapshots

The same fixture can have multiple legitimate feature vectors:

- `EARLY`: days before match;
- `PRE_XI`: closer to kickoff, projected personnel;
- `CONFIRMED_XI`: official starting lineups;
- `FINAL_PRE_KICKOFF`: final odds/context/weather snapshot.

Every feature vector is immutable once used in a prediction snapshot.

# 31. Feature registry requirements

Every production feature must have registry metadata:

- canonical feature key;
- description;
- mathematical definition;
- units;
- source domains;
- applicable data classes;
- minimum quality requirements;
- freshness rule;
- missingness behavior;
- normalization method;
- dependencies;
- prediction stages;
- leakage notes;
- feature version;
- first/last model versions using it.

No ad-hoc feature may be introduced directly in model code.

# 32. Validation protocol for every candidate feature family

A feature or module must be evaluated using walk-forward folds and compared against the current baseline.

Primary criteria:

- 1X2 log loss;
- ranked probability score;
- Brier score for binary markets;
- calibration error/curve stability;
- goal-distribution likelihood where applicable;
- stability by competition and coverage class.

Secondary betting criteria:

- edge calibration versus market;
- closing-line value if available;
- ROI/yield only after probability calibration is satisfactory.

Required ablations:

- baseline only;
- baseline + candidate family;
- full model minus candidate family.

A module that helps one league but harms others may be gated by competition/data class rather than forced globally.

# 33. Research-backed player modelling candidates

ElevenVector should benchmark at least:

1. regularized adjusted plus-minus using lineup-stable segments;
2. possession-sequence RAPM where event depth permits;
3. hierarchical player/position priors for sparse players;
4. bottom-up xG/xA/action-value contribution in rich leagues;
5. a reduced participation + goal-contribution model for basic leagues.

Player modelling must output uncertainty. Highly uncertain player estimates receive correspondingly small fixture adjustments.

# 34. What ElevenVector explicitly rejects

The following are prohibited as production modelling rules unless later learned empirically as part of a statistical model:

- last five W/D/L points as the primary form metric;
- H2H as a major standalone causal predictor;
- squad market value directly converted into win probability;
- possession treated as team quality by itself;
- arbitrary home advantage percentage;
- arbitrary injury/rotation percentage penalties;
- arbitrary `must-win` bonuses;
- treating missing xG as zero;
- using target William Hill odds inside the intrinsic feature vector used to claim William Hill edge;
- random train/test splitting across time;
- feature normalization using future-season information.

# 35. Open parameters to learn, not guess

The following remain intentionally unfrozen until backtesting infrastructure exists:

- half-lives by feature family;
- league carry-over coefficient `rho`;
- hierarchical shrinkage strengths;
- promotion translation priors;
- Elo scale/K dynamics;
- persistent finishing/goalkeeping shrinkage;
- player RAPM regularization;
- rotation model coefficients;
- player-load decay;
- manager-regime decay;
- nonlinear fatigue/weather effects;
- minimum effective sample sizes;
- feature-mask activation thresholds.

The specification freezes the **structure and rules**, not fake precision in coefficients that have not yet been learned.

## Next design step

The next canonical document should define **Model Estimation, Training, Calibration & Backtesting Protocol**: exact walk-forward folds, hierarchical parameter fitting, challenger models, score-model fitting, calibration selection, ensemble stacking, uncertainty estimation, benchmark suite and promotion criteria from research to production.
