# ElevenVector Match Context & Tactical State Engine

**Status:** Gate 1/2 bridge — mathematical design draft

## Objective

This engine represents fixture-specific incentives, tactical risk state and environmental context that are not captured fully by long-run team strength or expected XI.

It must answer:

1. what does each team need from this fixture?
2. how valuable is a draw versus a win/loss for each side?
3. does knockout aggregate state alter risk appetite?
4. is the fixture likely to be played at normal tempo, protected tempo or elevated risk?
5. are regime changes, travel, venue or weather likely to alter normal scoring behaviour?
6. how should these effects modify goal intensities, score dependence and uncertainty without arbitrary narrative bonuses?

The engine must never use vague labels such as `must-win +5%` or `derby +3%`.

## 1. Context acts on process, not directly on outcome probability

Canonical rule:

Context does not add percentage points directly to `P(Home)`, `P(Draw)` or `P(Away)`.

Instead it modifies interpretable process parameters such as:

- attacking intensity;
- defensive risk tolerance;
- tempo;
- draw utility;
- score dependence;
- lineup/rotation probabilities;
- uncertainty.

Example conceptual structure:

`log(lambda_home*) = log(lambda_home_base) + C_home`

`log(lambda_away*) = log(lambda_away_base) + C_away`

where context terms are themselves decomposed and regularised.

The joint score model then generates 1X2, BTTS and totals consistently.

## 2. Match-state vector

Each fixture receives a context vector with explicit provenance and uncertainty.

Candidate dimensions:

- competition type;
- stage/round;
- first leg / second leg;
- aggregate score;
- away-goal rule if applicable;
- group qualification state;
- title/relegation/playoff stakes;
- mathematical must-win or draw-suffices state;
- dead-rubber likelihood;
- fixture-priority asymmetry;
- rest/travel context;
- manager regime state;
- venue/altitude/surface;
- weather;
- rivalry/derby only if reliably defined.

Each feature is observational/derived evidence, not commentary.

## 3. Utility of match outcomes

Different fixtures assign different sporting utility to win/draw/loss.

Define latent utility for team `i`:

`U_i(W), U_i(D), U_i(L)`

These are not arbitrary fan-value scores. They are derived where possible from competition state.

Examples:
- second-leg team leading aggregate may have unusually high utility for a draw;
- final group match where one point guarantees qualification may increase draw utility;
- relegation side requiring a win in the final round may have low draw utility;
- early-season league match generally uses near-normal league utility structure.

The engine may use outcome-utility differentials as tactical covariates:

`RiskNeed_i = U_i(W) - U_i(D)`

`LossAversion_i = U_i(D) - U_i(L)`

Exact functional forms are learned/validated.

## 4. Mathematical competition-state reconstruction

Where standings and rules permit, derive objective scenario states rather than relying on text labels.

For a league/group fixture, calculate before kickoff:
- points;
- remaining fixtures;
- mathematically reachable ranges;
- qualification/relegation/title thresholds where determinable;
- whether win/draw/loss changes status materially.

For knockout ties:
- current aggregate;
- leg number;
- extra-time/penalty possibility;
- applicable tie-breaking rules.

A human/AI evidence layer may enrich context, but objective competition mathematics has priority when available.

## 5. Draw utility and draw propensity

A draw is not equally valuable in every match.

Candidate effect:

`rho_draw* = rho_base + g(DrawUtility_home, DrawUtility_away, stage, time_context)`

or equivalent modification inside the dependent score model.

The exact model may act through low-score dependence, common tempo or tactical-risk parameters.

Important rule: context may alter draw probability without falsely changing the teams' underlying talent ratings.

## 6. Knockout aggregate-state model

Second legs require explicit treatment.

For each side derive:
- aggregate goal margin;
- qualification state at kickoff;
- whether draw in the match is sufficient;
- whether losing by one goal is sufficient;
- extra-time state if aggregate ties;
- venue order.

Potential effects:
- aggregate leader may reduce attacking risk;
- trailing side may increase attacking intensity;
- large aggregate deficits may increase volatility;
- protected lead can reduce match-win probability of the stronger side despite high qualification probability.

Do not confuse `P(win match)` with `P(qualify)`.

ElevenVector V1 betting output remains match-market focused, but internal context must understand this distinction.

## 7. Must-win state

`Must win` is used only when objectively meaningful.

Possible categories:
- `TRUE_MATHEMATICAL_MUST_WIN`;
- `PRACTICAL_HIGH_NEED`;
- `NORMAL`;
- `DRAW_SUFFICIENT`;
- `LOW_STAKES/DEAD_RUBBER`.

`PRACTICAL_HIGH_NEED` requires evidence and is more uncertain than mathematical state.

There is no direct must-win win-probability bonus.

Research question: high need may increase both scoring chance and concession risk, affecting BTTS/O-U more than net win probability.

## 8. Dead-rubber probability

A fixture may have reduced competitive incentive for one or both sides.

Do not classify solely from league position.

Evidence can include:
- mathematical inability to change meaningful objective;
- already-qualified/eliminated state;
- explicit rotation evidence;
- competition scheduling;
- manager statements.

Dead-rubber state primarily affects lineup/rotation and tactical-intensity uncertainty.

## 9. Competition priority

Competition priority is team- and time-specific.

Candidate latent priority score uses:
- stage of competition;
- realistic title/qualification probability;
- adjacent fixture stakes;
- historical lineup-strength choices under similar conditions;
- manager/team statements;
- aggregate state.

Priority enters expected-XI scenario probabilities first. A secondary tactical-intensity effect is eligible only if validated.

Do not define universal rules such as `European competition > domestic league`.

## 10. Tactical risk appetite

Define latent pre-match risk parameter `R_i` for each team.

Candidate covariates:
- outcome utility;
- aggregate state;
- favourite/underdog strength gap;
- manager style prior;
- competition stage;
- expected opponent risk;
- confirmed personnel/formation.

Potential mappings:

`log(lambda_for_i*) += beta_R_for * R_i`

`log(lambda_against_i*) += beta_R_against * R_i`

High risk can raise both own scoring and concession intensity.

This is preferable to assuming increased motivation always raises win probability.

## 11. Tactical interaction

Context is bilateral.

The home team's risk appetite depends partly on the opponent's likely stance.

Candidate interaction terms:
- leader protection × trailing opponent aggression;
- two draw-satisfied teams;
- favourite protecting aggregate lead × counterattacking underdog;
- high-press team × fatigued build-up opponent.

Only low-dimensional, football-interpretable interactions with enough sample support are eligible.

## 12. Tempo latent variable

A shared match tempo factor may influence both scoring intensities.

Conceptual:

`T_match = f(team styles, stakes, aggregate state, weather, fatigue, referee if later validated)`

Then:

`log(lambda_home*) += gamma_home * T_match`

`log(lambda_away*) += gamma_away * T_match`

A shared tempo component also offers a natural route to positive goal-count dependence.

Tempo is latent and estimated statistically; possession alone is not tempo.

## 13. Tactical style priors

Where data supports it, maintain team/manager style features such as:
- pressing intensity proxy;
- directness;
- possession share;
- transition reliance;
- shot volume;
- defensive block depth proxies;
- set-piece dependence.

These are descriptive priors, not fixed identities.

Styles evolve over time and may change after manager/regime changes.

## 14. Matchup effects

A strong global team can have matchup-specific strengths/weaknesses.

Candidate research features:
- pressing team vs opponent build-up weakness;
- aerial/set-piece strength vs weak aerial defence;
- transition attack vs high defensive line;
- width/crossing vs narrow defensive structure.

These require reliable data and must be regularised heavily.

No manual tactical matchup narrative is allowed to alter probability unless translated into reproducible features.

## 15. Manager regime state

Manager change creates a possible structural break.

Maintain:
- manager ID;
- tenure start;
- matches under manager;
- formation/style changes;
- residual team performance under regime;
- uncertainty.

After manager change:
- retain squad/talent priors;
- reduce weight on old tactical/style features;
- do not erase all historical team strength;
- allow new regime evidence to gain weight as sample grows.

No generic `new manager bounce` term unless it survives out-of-sample testing.

## 16. Manager tactical prior

A manager may have historical tendencies from current and previous clubs.

Potential priors:
- rotation tendency;
- formation distribution;
- game-state conservatism/aggression;
- substitution timing;
- competition-priority patterns.

Transferability across clubs is uncertain and must be shrunk strongly.

## 17. Rivalry / derby

Derby is not inherently predictive.

If included, it is a context flag tested for effects on:
- cards/fouls;
- tempo;
- draw propensity;
- home advantage;
- scoring variance.

If no stable out-of-sample effect exists, it is display-only context.

H2H rivalry history is not a substitute for current team strength.

## 18. Travel model

Travel can affect fatigue/availability, especially in geographically large competitions and international matches.

Candidate features:
- great-circle distance;
- time-zone shift;
- border/international travel;
- days between travel and kickoff where known;
- consecutive away trips;
- altitude change.

Travel interacts with player workload rather than producing a universal penalty.

Domestic short travel may have effectively zero effect after regularisation.

## 19. Altitude

Altitude can be material in selected competitions.

Candidate variables:
- venue elevation;
- team habitual home elevation;
- elevation difference;
- travel/rest;
- acclimatisation history where inferable.

Effect is learned regionally/competition-specifically.

Never apply a generic altitude bonus globally.

## 20. Venue and neutral-site logic

Venue state:
- true home;
- true away;
- neutral;
- temporary/shared venue;
- behind closed doors/attendance restriction if reliably available.

Neutral venue removes ordinary team home advantage unless venue-specific support/travel evidence justifies a residual effect.

Temporary venues require uncertainty rather than automatic home treatment.

## 21. Surface

Pitch/surface type is optional evidence:
- natural grass;
- artificial turf;
- hybrid;
- unknown.

Potential effects are team- and competition-specific and must survive ablation.

No narrative surface penalty without evidence.

## 22. Weather engine

Weather is kickoff-specific and time-stamped.

Candidate features:
- temperature;
- apparent temperature;
- humidity;
- precipitation;
- wind speed/gust;
- severe-weather flag.

Weather effects should be modelled through nonlinear/interacting terms and strongly regularised.

Ordinary weather is expected to have minimal effect unless data proves otherwise.

## 23. Weather interactions

Potential research interactions:
- extreme heat × player workload;
- strong wind × crossing/direct-play teams;
- heavy rain × surface;
- severe cold × travel/acclimatisation.

These are hypotheses requiring out-of-sample support.

## 24. Referee context

Referee is optional for future versions.

Possible stable features:
- cards rate;
- penalties rate;
- foul tendency;
- home-bias diagnostics if statistically defensible.

Referee identity is excluded from V1 intrinsic model unless reliable current assignments and sufficient historical sample exist.

## 25. Red-card environment

Pre-match disciplinary tendencies can matter, but historical red-card rates are sparse.

Potential inputs:
- team cards/foul tendencies;
- rivalry context;
- referee card tendency;
- high-stakes context.

Use shrinkage and treat resulting red-card probability as a latent scenario risk rather than deterministic adjustment.

## 26. Pre-match red-card scenario integration

Future research may estimate:

`P(red card event | fixture context)`

and marginalise score distributions across red-card/no-red-card scenarios.

This is computationally/model complex and is not required for initial V1 unless it materially improves forecast quality.

## 27. Competition type

Different competition types may have different scoring/risk baselines:
- league;
- knockout cup;
- two-leg knockout;
- group stage;
- playoff;
- final;
- super cup.

Use separate hierarchical baselines where supported rather than one universal `cup` dummy.

## 28. First-leg behaviour

First legs may differ from ordinary matches, especially when teams preserve tie viability.

Candidate first-leg effects on:
- tempo;
- draw propensity;
- home advantage;
- goal total.

No assumption is frozen until validated by competition/rules era.

## 29. Final behaviour

Finals may have neutral venues and unusual risk profiles.

Final status is modelled jointly with:
- neutral venue;
- extra-time possibility;
- team strength;
- competition type.

Do not hard-code `finals are cagey`.

## 30. Extra-time awareness

Regulation-time betting markets settle according to bookmaker rules, normally 90 minutes for standard 1X2 unless explicitly stated otherwise.

The prediction model must distinguish:
- regulation-time score distribution;
- qualification/progression distribution;
- extra-time/penalty scenarios.

V1 William Hill 1X2 comparison uses the market's actual settlement definition.

## 31. Market-independent context

Target William Hill odds are excluded from intrinsic tactical state.

If market-aware research later estimates tactical/context states from consensus odds, that model is separated from independent edge generation.

## 32. News and AI-assisted context extraction

AI may help extract structured evidence from:
- manager press conferences;
- official club news;
- reputable reports;
- squad announcements.

AI output is never direct model truth.

Each extracted claim retains:
- source;
- timestamp;
- entity;
- claim type;
- confidence;
- corroboration state.

Examples:
- `manager_says_rotation_likely`;
- `player_returned_full_training`;
- `competition_priority_statement`.

These feed canonical evidence resolution first.

## 33. Context uncertainty

Many context variables are uncertain.

Maintain state/confidence rather than forcing binary values.

Example:
- mathematical aggregate state: high confidence;
- reported manager priority: medium/high depending on source;
- inferred tactical conservatism: lower confidence.

Uncertain context contributes less and increases model uncertainty.

## 34. Context baseline and anti-double counting

Team latent states already reflect recurring style and normal home/away behaviour.

Therefore context adjustment must represent deviation from normal state.

Examples:
- a naturally defensive team does not receive a new defensive bonus merely because it is defensive;
- manager style already embedded in recent results is not added again;
- only fixture-specific change in incentives/tempo/personnel should adjust baseline.

Define:

`Delta_Context_i = Context_fixture_i - Context_normal_i`

where practical.

## 35. Context-to-intensity mapping

Candidate structured mapping:

`log(lambda_home*) = log(lambda_home_XI) + beta_1 * RiskNeed_home + beta_2 * Tempo + beta_3 * AggregatePressure_home + beta_4 * TravelFatigue_home + beta_5 * WeatherInteraction_home + ...`

`log(lambda_away*) = log(lambda_away_XI) + analogous terms`

Low-score dependence/draw parameter may receive separate context covariates.

All coefficients are learned and regularised.

## 36. Nonlinearity

Context effects are often nonlinear.

Examples:
- extreme heat may matter; normal temperature may not;
- trailing by one goal in a second leg differs from trailing by four;
- three-day rest may matter more than five versus six days.

Candidate nonlinear methods:
- splines;
- monotonic transformations where justified;
- regularised interactions;
- gradient boosting challenger.

Interpretability and leakage safety remain requirements.

## 37. Scenario engine

For uncertain context, sample plausible states jointly with lineup scenarios.

Example:
- 60% normal approach;
- 30% moderate rotation/protected tempo;
- 10% heavy rotation/aggressive late need.

For scenario `s`:

`P(score) = sum_s P(score | XI_s, Context_s) * P(XI_s, Context_s)`

Where dependence between XI and context matters, joint scenarios are required rather than independent sampling.

## 38. Dynamic in-match model is out of V1 scope

This document is pre-match.

Live betting would require state transitions by:
- score;
- minute;
- red cards;
- substitutions;
- live xG/shots;
- market movement.

Do not contaminate V1 pre-match architecture with live assumptions.

## 39. Feature ablations

Mandatory ablations include:
- aggregate/knockout state;
- mathematical outcome utility;
- competition priority;
- manager regime;
- travel;
- altitude;
- weather;
- rivalry;
- tactical matchup features.

Any context module that does not improve rolling proper scoring/calibration/robustness is removed or made display-only.

## 40. Context quality score

Internal context module records quality components:
- completeness;
- provenance reliability;
- freshness;
- rule/identity integrity;
- inference uncertainty.

Mathematical competition-state evidence can score high even when media context is absent.

AI-derived tactical inference alone cannot produce high context quality.

## 41. Expected production outputs

For each fixture/team preserve internal outputs such as:
- `risk_need`;
- `draw_utility`;
- `aggregate_pressure`;
- `competition_priority`;
- `tempo_delta`;
- `travel_load`;
- `manager_regime_uncertainty`;
- `weather_effect`;
- context-quality score;
- primary context drivers;
- context-adjusted `lambda_home/lambda_away`.

User-facing UI may simplify these into concise critical notes.

## 42. Example: favourite protecting aggregate lead

Suppose Team A is intrinsically much stronger but leads the tie 3-0 after first leg.

Incorrect rule:

`stronger team + important match => higher win probability`

Correct process:
- qualification utility already high;
- draw/loss-by-small-margin utility may be acceptable;
- rotation probability may rise;
- attacking risk may fall;
- opponent risk may rise;
- total-goal distribution and BTTS can shift;
- Team A match-win probability may fall while qualification probability remains very high.

## 43. Example: final-day true must-win

Team B requires a win; a draw is equivalent to failure.

Incorrect rule:

`must win = +motivation = +5% win chance`

Correct process:
- `U(W)-U(D)` is extreme;
- projected risk appetite may increase;
- own lambda can rise;
- opponent transition/concession lambda can also rise;
- draw probability may fall;
- BTTS/Over probabilities may rise;
- net win probability can rise, fall or remain similar depending on strength and opponent response.

## 44. Example: ordinary weather

17°C, light wind, dry conditions.

Expected behaviour:
- weather module effect approximately zero after regularisation;
- no narrative adjustment.

This prevents fake precision.

## 45. Research exit criteria

Before implementation freeze, this engine must define/validate:
- competition-rule parser for objective utility state;
- knockout aggregate representation;
- candidate outcome-utility functions;
- draw/tempo/risk parameterisation;
- manager regime decay;
- travel/altitude features;
- weather source/freshness rules;
- context scenario sampling;
- context-to-goal-intensity mapping;
- context uncertainty contribution;
- ablation thresholds.

## Canonical principle

ElevenVector does not predict narratives. It models how evidence-backed fixture context may alter the stochastic process of the match relative to the teams' normal strength and expected personnel.
