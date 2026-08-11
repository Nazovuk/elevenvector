# ElevenVector Decision & Daily Ranking Engine

**Status:** Gate 1/2 bridge — mathematical design draft

## Objective

Convert calibrated market assessments into a disciplined daily decision set and ranked `Top 5 Best Selections` without confusing high win probability, high model confidence, high edge, and high expected value.

The engine must be willing to return fewer than five selections or no selections at all.

## 1. Inputs

For every fixture-market-outcome candidate:

- calibrated ElevenVector probability;
- probability uncertainty interval;
- William Hill offered odds;
- de-vigged William Hill fair probability;
- point edge;
- conservative edge where available;
- offered-price EV;
- conservative EV;
- FEQ;
- BAQ;
- model confidence;
- model disagreement;
- lineup/rotation uncertainty;
- quote freshness;
- prediction stage;
- market type;
- competition/data class;
- blockers/warnings;
- market-correlation metadata;
- prediction and quote snapshot IDs.

## 2. First principle: filtering before ranking

Do not rank every candidate and then take the top five.

First apply hard eligibility gates. Only candidates that survive become rankable.

Typical hard blockers:
- fixture/team identity conflict;
- market mapping conflict;
- stale or unconfirmed William Hill quote;
- probability output invalid;
- FEQ below policy floor;
- BAQ below policy floor;
- model class unsupported for recommendation;
- severe unresolved injury/rotation conflict;
- prediction timestamp or odds timestamp integrity failure;
- market outcome unavailable at William Hill.

A blocked candidate can still have a football forecast but cannot be labelled actionable.

## 3. Candidate states

Canonical states:

- `PASS_DATA`;
- `PASS_MARKET`;
- `PASS_NO_EDGE`;
- `PASS_UNCERTAINTY`;
- `WATCH`;
- `CANDIDATE`;
- `ACTIONABLE`;
- `WITHDRAWN`;
- `EXPIRED`.

State transitions are timestamped and reason-coded.

## 4. Probability is not rank score

Do not rank by `P(win)`.

A 78% favourite at 1.20 may be negative EV, while a 46% outcome at 2.40 may be positive EV.

Probability is one component of the market assessment, not selection quality.

## 5. Edge is not rank score

Do not rank by raw percentage-point edge alone.

A +6pp edge from a low-FEQ, high-disagreement model may be weaker than a +3pp edge from a well-calibrated rich-data model.

Large disagreement can also indicate a data or identity problem.

## 6. EV is not rank score

Do not rank solely by expected return.

EV estimates inherit uncertainty from model probability. High-odds selections can produce impressive point EV from small probability errors.

Use uncertainty, calibration and evidence quality before actionability.

## 7. Eligibility policy

Policy parameters are learned/frozen on development data, not chosen after observing final test ROI.

Candidate requirements may include:
- minimum FEQ;
- minimum BAQ;
- minimum model confidence;
- maximum model dispersion;
- quote freshness requirement;
- minimum point edge;
- minimum conservative edge or conservative EV;
- calibrated market-specific floors;
- stricter longshot requirements;
- prediction-stage requirements for high-rotation fixtures.

Thresholds can differ by market and coverage class if validated.

## 8. Robustness tiers

Example internal tiers:

### Tier R0 — no robust edge
Fails point or conservative threshold.

### Tier R1 — point edge
Positive point edge and EV but uncertainty still overlaps market substantially.

### Tier R2 — supported edge
Good FEQ/BAQ, calibrated model, moderate uncertainty, point edge survives policy.

### Tier R3 — robust edge
Strong evidence quality, low disagreement, fresh market and positive conservative edge/EV.

These are evidence classes, not marketing labels. Thresholds remain versioned.

## 9. Ranking as multi-objective decision

A single hand-written expression such as:

`score = edge * confidence * FEQ`

is prohibited as canonical design.

Preferred approach is a two-stage policy:

1. hard/soft eligibility constraints;
2. rank surviving candidates using a learned monotonic utility/ranking model trained on frozen out-of-sample forecasts.

The ranking model may use only pre-decision information.

## 10. Ranking targets

Possible research targets include:

- future CLV;
- risk-adjusted realised return;
- probability that edge remains positive at close;
- composite utility based on frozen probability quality and market value.

ROI alone is too noisy as a direct target.

Preferred initial approach: deterministic policy using validated thresholds and lexicographic ranking, then benchmark learned ranking after enough historical decision examples exist.

## 11. Lexicographic baseline ranking

Transparent baseline ordering:

1. actionability state;
2. robust edge tier;
3. conservative EV/edge;
4. model confidence;
5. FEQ/BAQ;
6. market freshness;
7. model disagreement;
8. point EV/edge as tie-breakers.

This is easier to audit than an opaque scalar score and provides the baseline challenger for future learned ranking.

## 12. Market-specific calibration

1X2, BTTS and O/U 2.5 are not assumed equally predictable.

Ranking policy tracks historical calibration and uncertainty separately for:
- home win;
- draw;
- away win;
- BTTS Yes/No;
- Over/Under 2.5.

If one market family is poorly calibrated in a data class, confidence/actionability thresholds tighten or that market is disabled there.

## 13. Odds-band calibration

Decision policy monitors calibration by odds/probability band.

Example bands are research-defined, not permanently fixed:
- short favourites;
- moderate favourites;
- near-even outcomes;
- moderate underdogs;
- longshots.

A model may be globally calibrated but systematically overconfident in longshots.

## 14. Conservative probability

Where uncertainty intervals exist, define candidate lower-bound probability for a backed outcome:

`p_cons = Q_alpha(P_model)`

where `Q_alpha` is a validated lower predictive quantile.

Then:

`EV_cons = p_cons * odds - 1`

and

`edge_cons = p_cons - p_WH_fair`

The confidence level `alpha` is a policy parameter validated historically.

## 15. No pseudo-precision

If rigorous intervals are unavailable, do not fabricate `p_lower`.

Use confidence classes, FEQ, BAQ and stricter point-edge thresholds until uncertainty estimation is validated.

## 16. Lineup-stage gating

Prediction stage can affect actionability.

Examples:
- stable league match with low rotation risk may be actionable PRE_XI;
- congested European/cup context with high lineup entropy may remain WATCH until official XI;
- confirmed XI can promote/demote candidate immediately.

Policy is empirical, but lineup uncertainty must be visible.

## 17. Probability movement

For each candidate track movement between snapshots:

- EARLY;
- PRE_XI;
- CONFIRMED_XI;
- FINAL_PRE_KICKOFF.

Derived values:

`Delta_p_model = p_now - p_previous`

`Delta_p_market = p_WH_now - p_WH_previous`

`Delta_edge = edge_now - edge_previous`

Large unexplained model movement is diagnostic.

## 18. Withdrawal logic

An ACTIONABLE selection can be withdrawn before kickoff if:
- William Hill price falls below required odds;
- new injury/lineup evidence changes probability;
- FEQ/BAQ deteriorates;
- market identity conflict appears;
- quote becomes stale/unavailable;
- conservative edge disappears.

Historical evaluation uses the actual decision lifecycle rather than pretending the original recommendation stayed valid.

## 19. Minimum acceptable odds

For every selection store:

`odds_break_even = 1 / p_EV`

and, where policy requires minimum target return `r`:

`odds_required = (1+r) / p_policy`

`p_policy` may be point or conservative probability depending on policy.

A candidate becomes non-actionable if current odds drop below `odds_required`.

## 20. Daily pool construction

The daily pool begins only with fixtures inside the approved competition universe and William Hill-listed/confirmed universe according to current provider capability.

Then generate eligible markets:
- 1X2 outcomes;
- BTTS Yes/No;
- O/U 2.5.

The pool can therefore contain multiple market candidates per fixture.

## 21. Correlation control

Selections are not independent.

Correlation types:
- same fixture cross-market;
- same team across adjacent fixtures;
- league/systemic conditions;
- overlapping result/goal narratives.

Use predictive score simulations to estimate same-fixture correlation where possible.

## 22. Same-fixture concentration

Default Top 5 policy should normally allow at most one selection per fixture unless a multi-market exception is explicitly validated.

Reason: Home Win + Over + BTTS can represent the same underlying match scenario and falsely diversify the list.

An alternative market may be shown as secondary insight without occupying another Top 5 slot.

## 23. Team concentration

A daily list usually contains one fixture per team by definition, but multi-day reports and future products should prevent excessive exposure to repeated team/model regime risks.

## 24. Competition concentration

Do not impose arbitrary diversification for appearance alone.

If the five best independent opportunities are in one league, the system may select them, provided correlation/systematic uncertainty is acceptable.

But league-level data/provider anomalies can create common-mode risk; this is reflected in quality/correlation diagnostics.

## 25. Top 5 is a maximum, not quota

Canonical rule:

`TopSelectionsCount <= 5`

If only two candidates pass all actionability gates, the report contains two.

If none pass, report:

`No actionable selections today.`

Never weaken thresholds to fill five slots.

## 26. Best football prediction vs best betting selection

Maintain separate rankings:

### Forecast confidence ranking
Matches where ElevenVector is most confident in the football distribution.

### Betting opportunity ranking
Markets with the strongest validated price/value evidence.

A very predictable heavy favourite can rank high in forecast confidence but not appear in betting selections because price is poor.

## 27. User-selected pool mode

When the user manually selects fixtures:
- run full football analysis for all selected fixtures;
- return probabilities even if betting policy says PASS;
- evaluate all supported William Hill markets;
- highlight best market per fixture where appropriate;
- preserve PASS reasons.

The ranking engine does not hide football analysis because there is no bet.

## 28. Daily automatic mode

Pipeline:

1. discover approved William Hill fixtures;
2. run low-cost screening model/features;
3. exclude obvious non-candidates where safe;
4. enrich remaining fixtures with expensive player/context/BTTS/O-U evidence;
5. generate calibrated final market assessments;
6. apply actionability gates;
7. correlation-aware rank;
8. output up to five best selections.

This supports free-tier request discipline.

## 29. Two-stage computational screening

Do not spend full API/AI budget on every daily fixture.

### Stage S1 — cheap screen
Uses cached fixtures, team strength, basic recent form and 1X2 market evidence.

Purpose: estimate whether any plausible edge region exists.

### Stage S2 — deep analysis
Only shortlisted fixtures receive:
- detailed player availability;
- expected XI/rotation scenarios;
- richer stats;
- context/news analysis;
- BTTS/O-U William Hill odds as required;
- optional AI evidence extraction.

S1 can never produce final actionable status if required deep evidence is missing.

## 30. Screening false-negative control

Cheap screening risks discarding a match where late/hidden information creates edge.

Research must measure recall:

`screen_recall = final_actionable_candidates_retained_by_S1 / all_final_actionable_candidates`

S1 threshold should prioritise high recall over aggressive request savings.

## 31. Ranking uncertainty

If two candidates have statistically indistinguishable utility/evidence, do not overstate rank precision.

Store rank tiers or near-tie indication.

`#1` versus `#2` may not be meaningfully different.

## 32. Explanation object

Every ranked selection stores structured drivers:

- strongest positive model drivers;
- strongest negative risks;
- lineup/rotation state;
- context state;
- William Hill price/fair probability;
- EV edge;
- why it passed policy;
- what would invalidate it;
- minimum acceptable odds where relevant.

Narrative text is generated from structured evidence, not used as the source of the decision.

## 33. Critical-info surfacing

If an otherwise strong selection is sensitive to one unresolved issue, surface it prominently.

Examples:
- star striker 50/50;
- expected 5-player rotation;
- goalkeeper uncertainty;
- severe weather;
- aggregate-state tactical anomaly;
- quote stale.

Do not bury a decision-critical risk inside long prose.

## 34. PASS explanation

PASS must be informative.

Examples:
- `PASS — William Hill price too short. Model 62%, fair market 60%, offered EV -1.4%.`
- `PASS — apparent +5pp edge, but lineup uncertainty high and conservative edge negative.`
- `PASS — football model strong, William Hill market not confirmed.`

## 35. Ranking policy versioning

Every daily report stores:
- policy version;
- model version;
- feature version;
- calibration version;
- de-vig method;
- prediction stage;
- selection timestamp.

Historical ranks must be reproducible.

## 36. Development versus evaluation

Ranking thresholds and policy logic are tuned only on development walk-forward outputs.

Final evaluation period is frozen.

Do not inspect final-test ROI and then alter:
- edge thresholds;
- odds bands;
- confidence thresholds;
- Top 5 constraints;
- market exclusions.

Changes after test observation define a new research hypothesis requiring new future validation.

## 37. Evaluation scorecard

For all actionable selections and by rank bucket report:

- number of selections;
- hit rate as descriptive only;
- average odds;
- average calibrated edge;
- average point EV;
- average conservative EV where available;
- ROI/yield;
- CLV;
- Brier/log loss on selected subset;
- maximum drawdown;
- bootstrap confidence intervals;
- performance by market;
- performance by odds band;
- performance by FEQ/BAQ/confidence;
- performance by coverage class;
- withdrawal rate;
- PASS rate.

## 38. Rank validation

A useful ranking system should show monotonic quality:

Top-ranked selections should, over sufficient sample, show stronger CLV/realised risk-adjusted evidence than lower-ranked eligible candidates.

If rank 1 does not outperform rank 5 or lower eligible candidates across large samples, the ranking layer adds no value and should be simplified.

## 39. Calibration after selection

Selection can distort calibration because only extreme edges are chosen.

Re-check probability calibration within the selected subset and by selection tier.

A globally calibrated model can become miscalibrated after aggressive filtering.

## 40. Optional utility model

After sufficient sample, benchmark a constrained learned utility/ranker using features such as:
- conservative edge;
- EV;
- model confidence;
- FEQ/BAQ;
- dispersion;
- odds band;
- market family;
- quote movement;
- lineup entropy;
- prediction stage.

Restrictions:
- monotonic constraints where logically appropriate;
- no final-test leakage;
- strong regularisation;
- transparent challenger against lexicographic baseline;
- no opaque model if gain is marginal.

## 41. Portfolio-level optimisation — future

If the product later supports staking or multiple simultaneous bets, rank-only logic is insufficient.

Future candidate optimisation:

maximise expected log growth or risk-adjusted utility subject to:
- bankroll risk;
- selection correlation;
- max exposure per fixture/league;
- probability uncertainty;
- staking constraints.

Fractional Kelly is a future research candidate, not V1 requirement.

## 42. No martingale / loss chasing

Staking policy, if ever added, must never increase stake merely because previous bets lost.

Martingale and loss-chasing systems are prohibited.

## 43. Decision circuit breakers

Immediately block recommendations on:
- provider mapping anomaly;
- duplicated fixture identity;
- inconsistent kickoff time beyond tolerance;
- odds parse anomaly;
- impossible overround;
- invalid probability simplex;
- stale critical availability evidence;
- model version/calibration mismatch;
- missing required audit snapshot.

## 44. Daily report contract

Conceptual output:

```text
DailyDecisionReport {
  report_date
  generated_at
  universe_size
  william_hill_confirmed_fixture_count
  screened_fixture_count
  deep_analysis_count
  actionable_count
  pass_count
  top_selections[] <= 5
  watchlist[]
  policy_version
  model_versions[]
  data_quality_summary
  request_budget_summary
}
```

Each `top_selection` includes:

```text
Selection {
  rank
  fixture
  market
  outcome
  kickoff
  model_probability
  probability_interval
  william_hill_odds
  william_hill_fair_probability
  edge
  conservative_edge
  expected_value
  conservative_expected_value
  min_acceptable_odds
  confidence
  feq
  baq
  lineup_state
  rotation_risk
  key_drivers[]
  key_risks[]
  invalidation_conditions[]
  prediction_snapshot_id
  quote_snapshot_id
}
```

## 45. Non-negotiable prohibitions

- No forced five selections.
- No ranking by win probability alone.
- No ranking by raw edge alone.
- No ranking by historical ROI alone.
- No hand-written `edge * confidence * FEQ` score as production truth.
- No stale William Hill price in an actionable card.
- No duplicated correlated same-fixture selections by default.
- No hiding PASS reasons.
- No post-hoc threshold tuning on final evaluation results.
- No recommendation from a cheap screening pass alone.
- No betting recommendation when football prediction exists but market evidence fails BAQ.

## 46. Promotion criteria

The Decision & Ranking Engine becomes production-eligible only when:
- hard eligibility gates are reproducible;
- PASS states are working;
- ranking is leakage-safe;
- rank ordering shows value over baseline policy or is simplified;
- same-fixture correlation control is implemented;
- Top 5 behaves as a maximum, not quota;
- quote lifecycle/withdrawals are supported;
- report provenance is complete;
- request-budget screening retains high recall;
- walk-forward evaluation supports the chosen policy.

Until then, ElevenVector may display football predictions and market assessments without declaring daily best bets.