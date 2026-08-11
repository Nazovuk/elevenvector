# ElevenVector Mathematical System Consolidation & Red-Team Audit

**Status:** Pre-freeze architecture audit

## Purpose

Consolidate the current prediction, player/XI, context, market and decision architecture into one end-to-end mathematical system; identify contradictions, double-counting risks, undefined ownership, implementation traps and cost/operational weaknesses before the permanent design brain is frozen.

This document is not another model layer. It audits the model layers already defined.

## 1. End-to-end system

Canonical flow:

`Provider observations -> canonical evidence -> feature resolution -> data-quality vector -> model routing -> latent team state -> player/XI delta -> context/tactical delta -> goal intensities -> joint score distribution -> market probabilities -> calibration -> model uncertainty/confidence -> William Hill fair probabilities -> edge/EV -> decision gates -> ranking -> Top <= 5 / PASS`

External AI is optional around evidence extraction/explanation and is not inside the deterministic mathematical spine.

## 2. Ownership map

### Canonical Data Contract owns
- entity identity;
- observation provenance;
- missingness states;
- freshness;
- conflicts;
- resolved feature values;
- immutable prediction/quote snapshots.

### Feature Engineering owns
- recency transforms;
- opponent adjustment;
- league normalisation;
- rolling/effective sample features;
- promoted-team priors;
- basic/advanced feature families.

### Prediction Model Architecture owns
- latent attack/defence/result state;
- goal-intensity model;
- score distribution;
- challenger models;
- intrinsic ensemble;
- probability outputs.

### Player/XI/Rotation Engine owns
- player impact;
- availability/start/minutes distributions;
- lineup scenarios;
- personnel baseline;
- `Delta_XI`;
- fatigue through player load where validated.

### Context/Tactical State Engine owns
- objective match state;
- draw utility/risk appetite;
- aggregate state;
- regime/context deviations;
- travel/weather/tactical contextual deltas.

### Training/Calibration Protocol owns
- estimation;
- walk-forward validation;
- hyperparameter selection;
- calibration;
- model promotion;
- ablation/champion-challenger governance.

### Market Intelligence owns
- quote snapshots;
- de-vig;
- WH fair probabilities;
- edge/EV;
- quote freshness/market states;
- CLV diagnostics.

### Decision & Ranking owns
- hard gates;
- WATCH/CANDIDATE/ACTIONABLE/PASS;
- ranking;
- correlation-aware Top selections;
- withdrawal lifecycle.

### Cost-Efficiency Architecture owns
- enrichment funnel;
- request/AI budgeting;
- caching/batching/local-first policy;
- value-of-information gating;
- graceful degradation.

No downstream module may silently redefine an upstream concept.

## 3. Core mathematical state

For each team `i` at prediction time `t` maintain at minimum:

- `A_i(t)` attacking latent state;
- `D_i(t)` defensive latent state;
- `S_i(t)` result/Elo-like latent state;
- uncertainty for each;
- competition baseline environment;
- personnel baseline;
- current feature/data-quality mask.

Fixture-specific states then add:

- `Delta_XI_attack/defence/progression/GK`;
- fatigue-adjusted expected personnel effect;
- tactical/context deviations;
- venue/home/travel/weather effects where validated.

Final goal intensities are generated on log scale:

`log(lambda_home) = base_home + A_H - D_A + personnel_H + context_H + residual_home_effects`

`log(lambda_away) = base_away + A_A - D_H + personnel_A + context_A + residual_away_effects`

Every additive term on log intensity must have one canonical owner and must be learned/regularised rather than hand-assigned.

## 4. Red-team finding: double-counting is the largest modelling risk

Potential duplicate information paths:

- goals and xG;
- xG and shots/SOT/big chances;
- Elo/result strength and goal-model attack/defence;
- player contribution and team recent form;
- fatigue and rotation both using player load;
- match importance and competition priority both affecting lineup and tactical risk;
- travel through fatigue and context;
- home/away team-specific effects plus generic home advantage;
- manager regime in team-state decay plus context adjustment;
- market odds versus public football information already present in intrinsic features.

Canonical defence:

1. information-family grouping;
2. residual/delta formulation;
3. ablation tests;
4. regularisation;
5. explicit ownership map;
6. no manual additive probability bonuses.

## 5. Red-team finding: Elo must not duplicate the generative score model

`S_i(t)` is valuable as compact result/opponent-strength evidence and challenger/prior, but should not simply be inserted alongside attack/defence state as another large unregularised strength term.

Preferred use:
- opponent-adjustment feature;
- sparse-team prior;
- separate direct challenger;
- possible weak covariate only if out-of-sample ablation proves incremental value.

## 6. Red-team finding: advanced metrics need model routing, not synthetic certainty

xG availability varies materially by league and match.

Rules:
- observed xG is never replaced with zero;
- chance-quality proxy is labelled separately from xG;
- rich and basic feature masks are trained separately or masked consistently;
- uncertainty increases when advanced evidence is absent;
- provider feature count is insufficient; critical feature presence matters.

## 7. Red-team finding: data-quality score must not become arbitrary decoration

FEQ/BAQ need explicit formulas before implementation.

Risk: a hand-written `82/100` can create false precision and duplicate model uncertainty.

Required design before freeze:
- dimension definitions;
- evidence/freshness/conflict scoring;
- caps for identity/conflict failures;
- aggregation rule;
- empirical relation to forecast error;
- separation from model confidence.

Until validated, UI quality labels should avoid excessive numeric precision.

## 8. Red-team finding: probability and confidence must remain separate

Do not pull probabilities toward 50% merely because data are poor.

Instead output:
- calibrated probability point estimate;
- model/data confidence;
- interval/dispersion where available;
- FEQ/BAQ.

However, a poorly identified model can also have biased probabilities; calibration by coverage class is therefore required. “Confidence separate” does not exempt low-data models from recalibration.

## 9. Red-team finding: lineup scenario combinatorics can become too expensive

Full enumeration is infeasible.

V1 preferred approach:
- constrained Monte Carlo only for shortlisted/high-uncertainty fixtures;
- analytic expected-XI approximation for cheap screen and stable fixtures;
- confirmed XI collapses scenario complexity;
- cache lineup scenario distribution until material evidence changes.

This preserves model value without turning every daily fixture into a heavy simulation task.

## 10. Red-team finding: player impact will be data-limited in many leagues

RAPM/possession-sequence models are attractive but may be impossible in C_BASIC competitions.

Therefore:
- PI0 participation/role baseline is mandatory;
- PI1 event contribution only where evidence supports;
- PI2/PI3 research candidates, not V1 dependencies;
- replacement uncertainty expands when player evidence is weak;
- no fake universal player rating.

## 11. Red-team finding: historical injury/news backtests are a major leakage trap

Current APIs often expose today's injury state but not what was known historically at a particular timestamp.

Therefore availability/context modules cannot be credited in historical backtests unless timestamped historical evidence can be reconstructed legitimately.

Possible evaluation tiers:
- core structured model: full historical walk-forward;
- availability module: only periods with timestamp-safe evidence;
- live shadow evaluation: accumulate prospective evidence from launch onward.

This distinction must be explicit in claims of model improvement.

## 12. Red-team finding: bookmaker benchmark can contaminate the model

Target William Hill prices must remain outside intrinsic model and intrinsic calibration features.

Market-aware model is separate research branch.

The Decision Engine may use WH edge only after intrinsic probabilities are frozen for that snapshot.

No edge feature feeds back into the probability model at the same prediction stage.

## 13. Red-team finding: de-vig method itself can create apparent edge

Different margin-removal methods change fair probabilities.

Therefore report:
- raw implied probability;
- de-vig method;
- fair probability;
- sensitivity of edge to plausible de-vig methods where material.

A recommendation that exists only under one unstable de-vig method is weak.

## 14. Red-team finding: ranking can overfit more easily than forecasting

Top-5 policy has many tunable thresholds and markets, creating multiple-testing risk.

Initial production should prefer transparent lexicographic policy with a small number of validated gates.

Learned ranker waits for enough frozen prospective decision examples.

Top 5 remains maximum, never quota.

## 15. Red-team finding: same-fixture market opportunities are correlated

Home, Over and BTTS can all derive from the same score scenario.

Default one primary Top selection per fixture is retained.

Correlation from score simulations is used in diagnostics and any future portfolio/staking layer.

## 16. Red-team finding: H2H is likely overvalued by users and weak causally

H2H remains visible context but model influence must be near-zero unless residual predictive value survives opponent/team-era controls.

Old H2H involving different managers/squads is especially weak.

No hand-written H2H bonus.

## 17. Red-team finding: market value is enrichment, not strength truth

Squad value may be useful as sparse/new-team prior or cross-league translation evidence, but:
- source/date uncertainty is high;
- values are not live performance;
- rich clubs may underperform;
- missing player/registration effects matter.

Any predictive use requires calibration/ablation.

## 18. Red-team finding: match-importance labels are vulnerable to narrative bias

Preferred context variables are objective:
- table points/state;
- matches remaining;
- qualification rules;
- aggregate score;
- advancement/elimination conditions.

AI/news evidence can refine competition priority/rotation expectations but cannot generate unsupported `motivation scores`.

## 19. Red-team finding: weather likely has small marginal value

Weather stays optional/regularised.

Do not spend scarce requests or AI tokens refreshing ordinary conditions for clear PASS fixtures.

Deep weather enrichment is high value only for exceptional conditions or candidates near decision boundary.

## 20. Red-team finding: provider coverage is dynamic

Competition-level coverage class is a prior, not fixed truth.

Every fixture computes actual feature availability.

Provider schema/coverage drift must be monitored; e.g. disappearance of xG triggers data drift and model routing change.

## 21. Red-team finding: early-season state is structurally uncertain

Need explicit season-transition model:
- previous-season carryover;
- promotion/relegation translation;
- transfer/squad continuity;
- manager change;
- few current-season matches -> strong shrinkage.

Early-season confidence should reflect uncertainty even when bookmaker market is active.

## 22. Red-team finding: cup/cross-league matches challenge calibration

Cross-competition matches need:
- comparable latent strength scale;
- competition-strength priors;
- opponent-adjusted evidence;
- lineup priority;
- neutral venue/aggregate context.

Do not assume domestic league calibration transfers perfectly to European/cup matches.

Maintain competition-type evaluation slices.

## 23. Red-team finding: score-model truncation must be monitored

Joint score matrix must extend until omitted probability mass is negligible.

Dynamic grid or sufficiently high fixed maximum with residual-mass assertion is required.

BTTS/O-U/1X2 calculations must sum to coherent values within numerical tolerance.

## 24. Red-team finding: score dependence and direct challengers can conflict

The coherent score matrix is canonical for market derivation, but discriminative challengers can improve 1X2/BTTS calibration.

Ensemble/calibration must preserve probability simplex and avoid creating internally impossible market combinations.

Cross-market coherence diagnostics are mandatory.

## 25. Red-team finding: user-selected mode and automatic mode need different budgets

User-selected fixtures receive priority deep analysis.

Automatic mode uses S0/S1/S2/S3/S4 funnel.

Same mathematical model can serve both, but evidence acquisition policy differs.

Prediction output must record acquisition mode for audit/cost analysis.

## 26. Red-team finding: AI must not become hidden model leakage

AI-generated contextual inference must retain source text timestamp/provenance.

The model cannot consume an AI conclusion based on post-decision information in historical evaluation.

AI narrative generation is downstream and cannot change the prediction unless it produces structured evidence through a versioned extraction schema.

## 27. Red-team finding: free-tier sustainability needs live simulation, not estimates

Before implementation freeze, run representative-day budget simulations using actual quotas and universe sizes.

Measure:
- daily pool size;
- S1 shortlist size;
- S2/S3 deep-analysis calls;
- odds calls;
- near-kickoff refreshes;
- user-selected analyses;
- quota reserve;
- cache hit rate.

The free-tier claim is accepted only after empirical operational simulation.

## 28. Proposed V1 CORE versus research extensions

### V1 CORE — must exist
- canonical evidence/provenance/missingness;
- durable history cache;
- approved universe + William Hill discovery;
- dynamic result/attack/defence baseline;
- independent Poisson + Dixon–Coles benchmark;
- opponent/recency/home-away features;
- coverage-class model routing;
- coherent 1X2/BTTS/O-U probabilities;
- calibration framework;
- basic player availability/XI delta where evidence exists;
- schedule/rest/rotation-risk basics;
- William Hill de-vig/edge/EV;
- FEQ/BAQ coarse validated states;
- PASS/actionability gates;
- S1/S2 cost funnel;
- immutable prediction snapshots;
- walk-forward evaluation.

### V1.1 / research candidates
- dynamic bivariate Poisson if it beats DC materially;
- sophisticated RAPM/possession player model;
- full lineup Monte Carlo on all candidates;
- hierarchical Bayesian full state-space model;
- learned ranking utility;
- advanced weather/tactical matchup interactions;
- rigorous probability intervals via refit/posterior simulation;
- market-aware forecasting branch;
- portfolio/staking optimisation.

This division prevents mathematical ambition from delaying a strong, testable core.

## 29. V1 mathematical minimum viable champion set

Initial research should produce at least:

- `M0`: league prior;
- `M1`: Elo/direct baseline;
- `M2`: independent Poisson;
- `M3`: Dixon–Coles;
- `M4`: regularised direct multinomial challenger;
- `M5`: feature-rich DC/goal model with eligible player/context deltas;
- `E1`: constrained intrinsic ensemble of qualified models.

Only after these are benchmarked should more complex families be added.

## 30. Cost-aware champion rule

If two candidates are statistically/practically equivalent, choose the cheaper/simpler one.

Formally define an equivalence region `epsilon` for primary score improvement.

If:

`performance_gain(complex) < epsilon`

and complexity/cost is materially larger, retain simpler champion.

This is a canonical project principle.

## 31. Critical unresolved design items before permanent freeze

The architecture is strong but not yet fully implementation-ready. Remaining items:

1. exact V1 feature dictionary and units;
2. feature freshness TTL table;
3. FEQ/BAQ formulas/caps;
4. conflict-resolution algorithm;
5. entity-matching tolerances/review workflow;
6. exact baseline goal-model equations/sign conventions;
7. score-model truncation tolerance;
8. hyperparameter search ranges;
9. calibration selection protocol details;
10. V1 player-impact reduced specification;
11. exact rotation/start-probability feature schema;
12. context objective-state schema;
13. de-vig benchmark set and selection rule;
14. actionability policy development protocol;
15. provider request-budget simulation;
16. data retention/licensing policy;
17. versioning naming convention;
18. prospective live shadow-evaluation protocol.

No production coding should begin before these are either frozen or explicitly deferred to a versioned research phase.

## 32. Permanent brain structure proposal

When design is frozen, create a small canonical hierarchy rather than forcing future agents to infer truth from many drafts:

- `ELEVENVECTOR_PRODUCT_RULES.md`
- `ELEVENVECTOR_DATA_CONTRACT.md`
- `ELEVENVECTOR_MODEL_SPEC.md`
- `ELEVENVECTOR_DECISION_SPEC.md`
- `ELEVENVECTOR_COST_OPERATIONS.md`
- `ELEVENVECTOR_EVALUATION_GATES.md`

Current detailed research documents remain supporting rationale, but canonical rules override them.

## 33. Final audit position

The architecture has a credible path to a high-quality football prediction and personal betting decision system because it combines:
- coherent probabilistic score modelling;
- independent structural challengers;
- explicit calibration;
- fixture-specific player/rotation/context deltas;
- data-quality-aware degradation;
- independent bookmaker benchmarking;
- disciplined PASS/ranking policy;
- leakage-safe evaluation;
- cost-aware selective enrichment.

The dominant risks are not lack of sophistication. They are:
- data leakage;
- double counting;
- overfitting context/player modules;
- provider freshness/coverage inconsistency;
- overfitting the betting decision layer;
- spending scarce requests/tokens on low-value evidence;
- premature complexity before baselines are proven.

The next design phase should resolve the 18 explicit freeze items above, starting with the exact V1 feature dictionary, freshness table and FEQ/BAQ formulas.