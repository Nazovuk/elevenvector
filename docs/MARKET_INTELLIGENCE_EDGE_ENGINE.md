# ElevenVector Market Intelligence & Edge Engine

**Status:** Gate 1/2 bridge — mathematical design draft

## Objective

Convert bookmaker prices into clean market-implied probability benchmarks and determine whether ElevenVector's calibrated intrinsic probabilities contain actionable independent edge.

The engine must preserve the separation between:

- football forecast;
- bookmaker probability;
- bookmaker margin;
- model uncertainty;
- market freshness;
- actionability.

A high model probability is not automatically a bet. A positive point edge is not automatically a robust bet.

## 1. Primary market scope

V1 canonical William Hill markets:

- 1X2;
- BTTS Yes/No;
- Over/Under 2.5.

Empirically validated provider routing:

- Odds-API.io: William Hill fixture discovery + 1X2 primary;
- The Odds API: William Hill BTTS and O/U 2.5, plus 1X2 verification where required.

Provider routing is infrastructure; canonical market objects must be provider-neutral.

## 2. Quote snapshot

Every quote is immutable evidence with:

- fixture identity;
- bookmaker;
- market;
- outcome;
- decimal odds;
- provider;
- provider event ID;
- provider update timestamp if supplied;
- ElevenVector observed timestamp;
- prediction stage;
- freshness state;
- identity integrity.

Never overwrite an earlier quote with a later quote.

## 3. Raw implied probability

For decimal odds `o_i`:

`q_i = 1 / o_i`

The sum of `q_i` normally exceeds one because of bookmaker margin.

For 1X2:

`overround = q_H + q_D + q_A - 1`

For binary markets:

`overround = q_1 + q_2 - 1`

Raw implied probability is not fair probability.

## 4. De-vig baseline

Proportional normalisation baseline:

`p_i_prop = q_i / sum_j q_j`

This is transparent and mandatory as benchmark.

But it assumes margin is distributed proportionally and may not fully address favourite-longshot bias.

## 5. Alternative de-vig methods

Benchmark at least:

- proportional/normalised inverse odds;
- additive margin removal where mathematically valid;
- power method;
- Shin-style method for 1X2 where implementation/data support it.

The chosen method is selected using historical closing-price/outcome calibration and stability, not because one method is fashionable.

Store:

`fair_probability_method`

with every market benchmark.

## 6. Favourite-longshot bias

Bookmaker margin may not be uniform across price levels.

Research diagnostics must stratify by:

- odds band;
- implied probability band;
- market type;
- competition;
- bookmaker quote stage.

If a de-vig method leaves systematic favourite/longshot miscalibration, the benchmark method must be reconsidered.

Do not 'correct' William Hill using ElevenVector outcome results in a way that leaks future information into historical edge calculations.

## 7. Intrinsic probability independence

Canonical edge uses the market-independent calibrated ElevenVector model:

`p_EV = calibrated_intrinsic_probability`

Target William Hill odds are excluded from the intrinsic model.

Then:

`edge_point = p_EV - p_WH_fair`

This is the clean independent probability disagreement.

## 8. Expected value

For decimal odds `o` and calibrated probability `p`:

`EV_per_unit = p * o - 1`

Equivalent:

`EV = p*(o-1) - (1-p)`

Positive EV is necessary but not sufficient for an actionable recommendation because `p` is uncertain.

## 9. Break-even probability

For decimal odds `o`:

`p_break_even_raw = 1/o`

For selection against a bookmaker market, edge analysis should normally compare against de-vigged fair probability for informational disagreement while EV uses the actual offered odds.

These answer different questions:

- fair-probability edge: how much ElevenVector disagrees with the bookmaker's underlying market assessment;
- offered-price EV: whether the actual quote has positive expected return under ElevenVector probability.

## 10. Probability uncertainty

Suppose ElevenVector has point probability `p_hat` and uncertainty distribution/interval.

Do not treat `p_hat=0.58` as exact.

Store where available:
- point probability;
- lower/upper calibrated interval;
- confidence class;
- model disagreement;
- FEQ.

Conservative edge candidate:

`edge_lower = p_lower - p_WH_fair`

Conservative offered-price EV:

`EV_lower = p_lower * o - 1`

A point-positive EV with negative conservative EV is weaker evidence than one positive under both.

## 11. Edge taxonomy

Internal states should distinguish:

- `NO_EDGE`;
- `POINT_EDGE_ONLY`;
- `ROBUST_EDGE`;
- `MARKET_STALE`;
- `MARKET_UNCONFIRMED`;
- `MODEL_LOW_CONFIDENCE`;
- `DATA_QUALITY_BLOCK`;
- `IDENTITY_BLOCK`.

Thresholds are learned/policy-versioned rather than hard-coded permanently.

## 12. Quote freshness

Odds are time-sensitive.

Freshness depends on:
- provider update time;
- observed time;
- time to kickoff;
- market volatility;
- prediction stage.

A quote observed hours ago shortly before kickoff may be unusable even if the football prediction remains valid.

Market freshness is BAQ, not FEQ.

## 13. Market movement

If multiple snapshots exist, calculate:

- opening-to-current movement;
- current-to-close movement after event for research;
- probability movement after de-vig;
- ElevenVector-vs-market convergence/divergence.

Do not infer causality from price movement alone.

A market move may reflect information, liquidity, margin changes or noise.

## 14. Closing Line Value

For a backed outcome, compare the obtained/decision quote against final captured pre-kickoff closing proxy.

Possible decimal-odds CLV forms:

`CLV_odds = decision_odds / closing_odds - 1`

or compare de-vigged probabilities.

Canonical research should preserve both quote-based and fair-probability movement metrics.

Positive CLV is useful evidence that the model/policy identified information before the market incorporated it, but it is not proof of long-run profit.

## 15. Decision timestamp integrity

Historical betting research must use the quote actually observable at the prediction timestamp.

Never evaluate an early prediction against a later better price unless explicitly studying hypothetical execution.

Prediction and quote snapshot IDs are linked immutably.

## 16. Odds availability versus fixture availability

A fixture may be in ElevenVector's football universe but lack confirmed William Hill market data.

States:
- `WH_CONFIRMED`;
- `WH_ASSUMED_UNVERIFIED`;
- `WH_NOT_LISTED_CONFIRMED` where reliable evidence exists;
- `WH_MARKET_MISSING`;
- `WH_STALE`.

Only confirmed/fresh market evidence should support a William Hill-specific actionable recommendation.

An assumed fixture can still receive a football prediction.

## 17. Market-specific model probabilities

1X2, BTTS and O/U probabilities should normally derive from the coherent calibrated score distribution, with direct market-specific challenger/calibration models allowed.

If a direct BTTS/O-U challenger materially improves calibration, ensemble it using out-of-fold evidence.

Store component disagreement by market.

## 18. Cross-market consistency

Because the same match produces several markets, monitor logical/coherence anomalies.

Examples:
- extremely high BTTS with extremely low expected total goals may indicate calibration/model inconsistency;
- probability outputs derived from separate challengers can become incoherent with the score matrix.

The score-distribution forecast remains the coherence anchor.

Direct market challengers must not silently replace it without reconciliation.

## 19. Multiple opportunities in one fixture

A fixture may show positive edge in Home, BTTS and Over 2.5 simultaneously. These are correlated exposures.

The ranking/decision engine must not treat them as independent bets.

Store fixture-level correlation/dependence evidence from the score matrix.

V1 daily best selections should normally avoid mechanically filling the list with several highly correlated markets from one match unless explicitly allowed and clearly labelled.

## 20. Correlation from score simulations

Use score-distribution/Monte Carlo draws to estimate covariance among candidate market payoff indicators.

For candidates `a,b`:

`Corr(I_a, I_b)` estimated from predictive simulations.

This later supports portfolio-level selection/risk control.

## 21. Market edge versus football confidence

A large edge from a low-quality model can be less actionable than a smaller edge from a high-quality model.

Do not multiply arbitrary scores such as:

`edge * FEQ * confidence`

without calibration.

Instead, decision policy should learn/validate thresholds or ranking transformations on frozen out-of-sample forecasts.

## 22. Market disagreement as diagnostic

Large disagreement between ElevenVector and William Hill triggers diagnostic checks:

- identity mismatch?
- stale quote?
- missing injury/lineup evidence?
- model data class degraded?
- recent regime change?
- bookmaker market move already underway?

Large edge is not automatically exciting; it can be evidence of a bug.

## 23. Sanity-check circuit breaker

Candidate market recommendation is blocked if:
- team/fixture identity unresolved;
- odds outcome mapping ambiguous;
- probability simplex invalid;
- quote stale beyond policy;
- FEQ below market policy floor;
- BAQ below floor;
- severe model disagreement beyond validated tolerance;
- known critical evidence conflict unresolved.

The football prediction remains visible where appropriate, but betting actionability becomes `PASS`.

## 24. Market-aware research model

A separate research model may include consensus market probabilities as features to test maximum predictive accuracy.

Rules:
- never use target William Hill quote to claim independent William Hill edge;
- label outputs `MARKET_AWARE`;
- compare against intrinsic model separately;
- use consensus from other bookmakers only if provider/licensing/cost allow;
- avoid leakage from closing prices into earlier-stage predictions.

Potential future use: diagnostic benchmark showing how much information the market adds beyond ElevenVector football data.

## 25. Recommendation edge floors

No permanent universal edge threshold is specified at design time.

Research must examine:
- calibration error by probability/odds band;
- model uncertainty;
- market vig;
- quote freshness;
- selection count;
- CLV;
- realised ROI with confidence intervals.

A 2 percentage-point edge may be meaningful in one well-calibrated region and noise in another.

Thresholds are policy parameters selected on historical development data and frozen before evaluation.

## 26. Longshot discipline

High decimal odds amplify probability-estimation error.

Policy may require:
- higher confidence;
- stronger conservative edge;
- higher FEQ;
- larger sample support;
- stricter calibration evidence

for longshot recommendations.

This is validated rather than assumed, but no system should treat a 3-point probability error at odds 8.0 as equivalent to the same error at odds 1.50.

## 27. Favourite discipline

Very short favourites can show high win probability but poor offered value.

A 78% favourite at odds 1.20 is negative EV despite looking 'safe'.

ElevenVector must never rank selections merely by win probability.

## 28. Draw market

Draws require particular caution because:
- lower base frequency;
- score dependence matters;
- calibration can be difficult;
- market margin allocation may differ.

Draw recommendations require their own calibration and edge validation; they are not simply residual probability.

## 29. BTTS and totals

BTTS/O-U recommendation policy is evaluated separately from 1X2.

Different feature/model strengths may dominate:
- pace/tempo;
- attack/defence balance;
- tactical context;
- lineup attacking/defensive deltas;
- weather only if validated.

Do not transfer a 1X2 edge threshold blindly to binary goal markets.

## 30. Price sensitivity

For every candidate selection compute the minimum acceptable decimal odds for the current probability/policy.

Pure break-even:

`o_break_even = 1 / p_EV`

For required expected-value margin `r`:

`o_required = (1+r) / p_EV`

For conservative probability use `p_lower`.

This allows the UI to explain that a pick is actionable at 2.10 but not at 1.85.

## 31. Prediction movement versus market movement

Track both independently.

Example:
- EV Home probability moves 58% -> 64% after confirmed XI;
- WH fair probability moves 57% -> 61%;
- edge changes 1pp -> 3pp.

This decomposition reveals whether new football evidence created edge or the market moved similarly.

## 32. Recommendation lifecycle

Possible states:
- `WATCH` — football probability interesting but no/weak price edge;
- `CANDIDATE` — preliminary point edge, unresolved uncertainty;
- `ACTIONABLE` — policy gates passed;
- `PASS` — no acceptable opportunity;
- `WITHDRAWN` — previously actionable but price/evidence moved;
- `EXPIRED` — kickoff passed.

Every state transition stores timestamp and reason.

## 33. Daily ranking input

The Market Intelligence Engine does not itself choose Top 5.

It outputs candidate-level evidence:
- calibrated probability;
- fair market probability;
- offered odds;
- point edge;
- EV;
- conservative edge/EV where available;
- FEQ;
- BAQ;
- model confidence;
- quote freshness;
- market movement;
- correlation metadata;
- blockers/warnings.

The downstream Decision & Ranking Engine chooses the daily list.

## 34. Evaluation metrics

Market-engine research reports:
- de-vig calibration by method;
- edge calibration (`predicted edge` vs realised differential where interpretable);
- CLV distribution;
- ROI/yield;
- selection count;
- odds-band performance;
- market-type performance;
- maximum drawdown as downstream risk diagnostic;
- bootstrap confidence intervals;
- turnover and recommendation stability.

ROI alone never selects a model/de-vig method.

## 35. Multiple testing control

Searching many leagues, markets, thresholds and model variants creates false discoveries.

Research governance must:
- predefine primary metrics;
- separate development and final evaluation;
- report number of variants tested;
- prefer broad robust effects over narrow profitable slices;
- treat post-hoc subgroup discoveries as hypotheses requiring new validation.

## 36. Free-tier request discipline

William Hill market enrichment is demand-driven.

Preferred architecture:
1. Odds-API.io identifies relevant William Hill-listed fixtures and 1X2;
2. football model produces probabilities/shortlist;
3. The Odds API BTTS/O-U calls are made only for selected/candidate fixtures where needed;
4. cache immutable quote snapshots;
5. avoid repeated calls when freshness policy does not require them.

This preserves scarce monthly The Odds API quota.

## 37. Provider disagreement

If two providers return different William Hill prices for the same market/time region:
- do not average blindly;
- compare timestamps;
- verify bookmaker/market identity;
- prefer fresher trusted evidence according to provider policy;
- mark conflict if unresolved.

Provider conflict reduces BAQ.

## 38. Required output object

Conceptual canonical object:

```text
MarketAssessment {
  fixture_id
  market
  outcome
  bookmaker
  odds
  odds_observed_at
  odds_freshness
  raw_implied_probability
  fair_market_probability
  devig_method
  ev_probability
  ev_probability_interval
  point_edge
  conservative_edge
  expected_value
  conservative_expected_value
  feq
  baq
  model_confidence
  market_state
  blockers[]
  warnings[]
  prediction_snapshot_id
  quote_snapshot_id
  policy_version
}
```

## 39. Non-negotiable prohibitions

- No ranking by win probability alone.
- No treating raw `1/odds` as fair probability without acknowledging vig.
- No target William Hill odds inside the intrinsic edge model.
- No stale quote presented as current.
- No positive point edge automatically labelled a bet.
- No silent averaging of conflicting provider quotes.
- No historical evaluation using odds unavailable at the prediction timestamp.
- No ROI-only optimisation.
- No ignoring correlation among selections.
- No pretending market absence means fixture absence.

## 40. Promotion criteria

Market Intelligence Engine is production-eligible when:
- bookmaker/market identity is reliable;
- quote snapshots are timestamped and immutable;
- at least one de-vig baseline is validated;
- target markets map correctly;
- edge uses calibrated intrinsic probabilities;
- freshness policy exists;
- blockers/circuit breakers work;
- historical evaluation is timestamp-safe;
- free-tier request budget is operationally feasible.

Betting recommendations remain disabled until the downstream Decision & Ranking policy