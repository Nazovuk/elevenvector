# ElevenVector Freshness, FEQ & BAQ Scoring

**Status:** Pre-freeze canonical quality specification

## Purpose

Define when evidence becomes stale and how football evidence quality (FEQ) and betting actionability quality (BAQ) are calculated without creating decorative pseudo-precision.

## 1. Principles

- Freshness is domain-specific.
- Quality is based on evidence actually available at prediction time.
- Missing is different from stale, conflicted and identity-unresolved.
- FEQ measures football-evidence quality; BAQ measures bookmaker/actionability evidence quality.
- FEQ/BAQ are not outcome probabilities and are not model confidence.
- Quality scores can gate model modules and recommendations but do not manually alter 1X2 probabilities.

## 2. Freshness states

Every resolved time-sensitive observation receives:

- `FRESH`
- `AGING`
- `STALE`
- `IMMUTABLE_OR_RECONCILED`
- `NOT_APPLICABLE`

TTL is measured from `observed_at` or source `effective_at` according to feature semantics.

## 3. Initial V1 freshness table

These are initial operational values to be validated and may tighten near kickoff.

### Completed results/statistics/lineups
- reconciled completed result: immutable
- historical match statistics: immutable after reconciliation
- historical lineup: immutable after reconciliation
- H2H history: derived from immutable cache

### Competition/provider metadata
- competition identity/rules: 30 days unless season/rule change window
- provider capability/coverage profile: 7 days; immediate refresh after anomaly
- season schedule: 24 hours normally; 2–6 hours around postponement-heavy periods when relevant

### Team/squad state
- manager identity: 24 hours during active season; immediate refresh after credible change evidence
- squad registration: 7 days normally; 24 hours during transfer windows/deadline periods
- transfers: 24 hours in transfer windows, 7 days otherwise
- player profile/static attributes: 30 days+

### Availability
Prediction-stage dependent maximum age:
- >48h to kickoff: 24h
- 12–48h: 12h
- 3–12h: 6h
- <3h: 2h for current availability evidence if actionability depends on it
- official confirmed out/suspension with fixture applicability: valid until contradicted/fixture passes

### Projected XI
- >12h to kickoff: 12h
- 3–12h: 6h
- <3h: 2h
- once official XI is expected but not yet available, projected XI remains usable but lineup-quality cap applies

### Confirmed XI
- valid from official publication through kickoff, unless late withdrawal/revision occurs
- after kickoff becomes immutable historical evidence

### Current news/context
- ordinary current context: 12h
- rotation/manager statement near kickoff: 6h
- decision-critical late news <3h: target 2h
- unchanged source text analysed by AI is reusable via content hash

### Weather
- >24h to kickoff: 12h
- 6–24h: 6h
- <6h: 3h
- ordinary weather is optional; refresh only if decision-relevant

### William Hill odds
Odds freshness is stricter and stage dependent:
- >24h: 6h may be acceptable for WATCH/screening
- 6–24h: 2h
- 1–6h: 30–60 min target for actionable use
- <1h: 15–30 min target where quota permits
- exact thresholds are provider/quota policy inputs; stale quote cannot be ACTIONABLE

## 4. Freshness decay

Within a domain TTL, quality may decay continuously rather than cliff-edge only.

Candidate factor:

`F(age) = exp(-ln(2) * age / freshness_half_life)`

with hard stale cutoff at domain maximum.

V1 may initially use piecewise factors for auditability:
- fresh first half of TTL: 1.00
- aging second half: 0.75
- beyond TTL: 0.25 or 0 depending on feature; decision-critical market/lineup data normally 0 for actionability

The exact mapping is versioned.

## 5. Observation quality components

Each quality-bearing observation can be assigned components in `[0,1]`:

`Q_obs = A * F * C * I`

where:
- `A` = source authority/reliability factor;
- `F` = freshness factor;
- `C` = consistency/conflict factor;
- `I` = identity integrity factor.

This multiplication acts as a conservative gate: one catastrophic component can collapse evidence quality.

Initial source-authority priors:
- official/primary authority: 1.00
- validated structured provider: 0.90
- reputable secondary/current reporting: 0.75
- low-assurance discovery evidence: 0.40 and normally not model-eligible alone

These are design priors, not permanent truth; provider/domain reliability can be empirically calibrated.

## 6. Conflict factor

Initial policy:
- no material conflict: 1.00
- minor reconcilable disagreement: 0.85
- unresolved material conflict: 0.40
- critical contradiction affecting identity/availability/market mapping: 0 and hard blocker where applicable

Raw observations remain stored; only resolved quality is reduced.

## 7. Identity factor

Initial policy:
- exact canonical provider alias/verified fixture match: 1.00
- deterministic cross-provider match with all key fields aligned: 0.95
- controlled tolerance match requiring secondary evidence: 0.80
- ambiguous/fuzzy unresolved: 0 and `UNRESOLVED_IDENTITY`

No recommendation can pass with critical fixture/market identity factor zero.

## 8. FEQ dimensions

V1 FEQ contains nine football dimensions, each 0–100 before aggregation:

1. `history` — completed fixture/result depth and recency
2. `team_process` — goals/shots/process evidence
3. `advanced` — xG/xA/big-chance quality where model could use it
4. `player` — player participation/performance evidence
5. `lineup` — projected/confirmed XI evidence
6. `availability` — injury/suspension/eligibility quality
7. `schedule` — rest/adjacent fixtures/load
8. `context` — objective stage/aggregate/manager/priority evidence
9. `identity` — entity/fixture provenance integrity

Weather is tracked separately as optional `weather_quality` and enters FEQ only if weather module is active for that fixture/model version.

## 9. FEQ dimension construction

A dimension score combines:

`Dimension = Coverage * ObservationQuality * SampleAdequacy`

all scaled 0–100.

### Coverage
Fraction/importance-weighted availability of features required by the routed model.

### ObservationQuality
Authority/freshness/conflict/identity quality of the observations.

### SampleAdequacy
Effective historical sample or evidence certainty.

This prevents `40 stats returned` from automatically meaning high quality when critical metrics/sample reliability are absent.

## 10. Initial FEQ weights

Initial V1 aggregation weights, subject to validation:
- history: 0.14
- team_process: 0.16
- advanced: 0.10
- player: 0.10
- lineup: 0.14
- availability: 0.12
- schedule: 0.08
- context: 0.06
- identity: 0.10

Sum = 1.00.

These weights describe evidence quality importance, not football-model feature coefficients.

## 11. Routed-weight renormalisation

If a dimension is genuinely `NOT_APPLICABLE` to a routed model, its weight can be removed and remaining weights renormalised.

If a dimension is applicable but missing because provider data are poor, it scores low/zero and its weight is NOT removed.

Example: xG module is not required in `MODEL_BASIC`, so advanced dimension has a lower routed relevance/can be excluded according to model spec. In `MODEL_RICH`, missing xG is a real quality loss.

This distinction prevents data-poor leagues from receiving artificially high FEQ by declaring every missing rich feature irrelevant after the fact.

## 12. FEQ aggregation

Baseline weighted score:

`FEQ_raw = sum_d w_d * Q_d`

Then apply hard caps.

Initial cap rules:
- unresolved fixture/team identity: FEQ <= 30 and no actionable bet
- critical availability conflict for a high-impact player near kickoff: FEQ <= 65 until resolved
- no usable lineup evidence in a high-rotation fixture within 3h of kickoff: FEQ <= 60
- historical sample below routed minimum: FEQ <= 55
- provider anomaly/schema drift unresolved: FEQ <= 50 for affected domain/fixture

Caps are versioned and must be empirically reviewed.

## 13. FEQ display precision

Internally store numeric score for routing/research.

User-facing V1 should prefer bands until calibration against forecast error is mature:
- 85–100: `VERY_HIGH`
- 70–84: `HIGH`
- 55–69: `MODERATE`
- 40–54: `LOW`
- <40: `VERY_LOW`

Avoid presenting `82.37/100` as if scientifically exact.

## 14. BAQ dimensions

Betting Actionability Quality contains:

1. `bookmaker_confirmation`
2. `quote_freshness`
3. `market_completeness`
4. `market_identity`
5. `provider_consistency`
6. `prediction_quote_timestamp_integrity`

## 15. Initial BAQ weights

- bookmaker_confirmation: 0.20
- quote_freshness: 0.25
- market_completeness: 0.15
- market_identity: 0.20
- provider_consistency: 0.10
- prediction_quote_timestamp_integrity: 0.10

## 16. BAQ hard rules

- William Hill not confirmed for target market: BAQ <= 50 and cannot be ACTIONABLE
- stale target quote: BAQ <= 40 and cannot be ACTIONABLE
- ambiguous outcome/fixture mapping: BAQ = 0 for that market
- prediction timestamp later than quote validity/incorrect historical pairing: BAQ = 0 for evaluation/actionability
- provider price conflict with no freshness resolution: BAQ <= 60

## 17. BAQ aggregation

`BAQ_raw = sum_d v_d * Q_d`

then hard caps.

Suggested bands:
- 85–100: `EXECUTION_READY`
- 70–84: `GOOD`
- 55–69: `WATCH_ONLY`
- <55: `NOT_ACTIONABLE`

Actionability thresholds are later validated by market type and prediction stage; bands alone do not create a bet.

## 18. FEQ versus model confidence

Model confidence is not a duplicate weighted FEQ.

Model confidence should later incorporate:
- FEQ;
- latent parameter uncertainty;
- effective sample size;
- ensemble/model disagreement;
- lineup scenario entropy;
- calibration reliability for the routed class/market;
- early-season uncertainty.

FEQ is evidence quality; confidence is epistemic certainty in the forecast.

## 19. FEQ/BAQ validation

Before numeric scores are considered mature, test whether lower quality bands actually correspond to:
- higher log loss/Brier error;
- wider model disagreement;
- worse calibration;
- more prediction movement after new evidence;
- worse CLV/actionability stability for BAQ.

If a dimension or weight has no relationship to observed reliability, revise/remove it.

## 20. Cost-aware freshness

TTL does not mean mandatory refresh exactly at expiry.

Refresh occurs only when:
- the fixture is in a stage that needs the feature;
- the feature can change the decision/model materially;
- provider quota/cost policy permits it.

A stale optional feature may simply be excluded rather than refreshed for a clear PASS fixture.

## 21. Near-kickoff priority

For shortlisted/actionable/user-selected matches, refresh priority is:
1. confirmed XI / critical availability;
2. William Hill price;
3. material late context;
4. exceptional weather;
5. non-critical enrichment.

This ordering protects both prediction integrity and free-tier budget.

## 22. Freeze condition

V1 implementation uses this scoring specification as the initial quality policy. Weights/caps are design priors and must be versioned as `quality_policy_v1`; they cannot be silently changed after observing evaluation outcomes.
