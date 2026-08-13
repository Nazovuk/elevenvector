# M13.5 Shadow Model Quality and Coverage

## Decision

**No new Shadow artifact is activated.** The bounded canonical study finds
real team differentiation inside the 76-row Eliteserien/K League 1 fitting
scope, but no candidate has strict coverage for any of the current next 12
fixtures. Pooled fallback preserves 9/12 user-visible coverage only by removing
the team differentiation this milestone is intended to recover.

The evidence also remains below the canonical 120-sample M6 floor, so there are
no legitimate development folds, no matched out-of-sample metrics, and no basis
for hyperparameter selection or calibration. The correct result is therefore a
diagnostic improvement and a no-change activation decision.

Production remains `NO_CHAMPION`. Existing prediction and prospective rows are
unchanged.

## Scope and invariants

- Repository baseline: `a7df6b05c533e386efa8ca7fa88b919bc8e4a473`.
- Stored completed fixtures: 140.
- M6-eligible fixtures: 76; 64 excluded (`52 TEAM_HISTORY_UNAVAILABLE`,
  `12 COMPETITION_PRIOR_UNAVAILABLE`).
- Eligible fitting scope: Eliteserien and K League 1, 28 teams.
- Required M6 evidence: 120 (`60 train + 20 validation + 40 final holdout`).
- Target William Hill prices are not model inputs.
- Provider calls, network acquisition, AI calls and paid operations: zero.
- Calibration remains `UNAVAILABLE`.

## Current artifact forensic audit

The intended broad M13.4 artifact is:

- artifact ID: `c63e9e8b-1546-525e-818e-63884b35e941`;
- artifact hash: `c01039ff6e62441021b4246bdb3e0799d480d65eaedf9fa696a48c987ed020c9`;
- family: `B2_INDEPENDENT_POISSON`;
- role/status: `CHALLENGER / SHADOW_ELIGIBLE`;
- training samples: 76;
- training competitions/teams: 2 / 28;
- inference scope: 5 active domestic competitions / 68 active senior teams;
- half-life/L2: 180 days / 1.0;
- calibration: unavailable;
- production evidence: `INSUFFICIENT_EVIDENCE_FOR_PRODUCTION`.

The artifact contains the same competition intercept `0.15292473033306458`
and home advantage `0.17723241418480912` for each of its five inference-scope
competitions. This produces pooled lambdas `1.3911867286551665` home and
`1.1652372686207062` away. Its `rho` is fixed to zero.

All 68 attack parameters and all 68 defence parameters are exactly `0.0`.
That is not the result of L2 optimisation. `prepare_shadow_activation`
explicitly replaced the fitted 28-team parameters with zeros and copied two
weighted pooled competition values across the broad inference scope. The
activated artifact therefore has two active free values. A formal ridge
effective-degrees-of-freedom statistic is unavailable because the fitted
Hessian was not serialized; reporting a fabricated trace estimate would be
misleading. The pre-activation two-competition B2 fit has 58 nominal free
dimensions after two centring constraints, against only 76 eligible matches.

At the same 180-day/L2=1.0 setting, the underlying fit has non-zero attack and
defence effects for all 28 training teams. Twelve of those teams have three or
fewer eligible appearances (minimum 1, maximum 10), and absolute fitted effects
reach `0.8436` attack and `0.9081` defence. Complete zero shrinkage is therefore
not mathematically produced by L2; it is a defensible unseen-team fallback, but
not evidence of team-specific strength for the active upcoming leagues.

There is also no singular persisted Shadow-active pointer. The product selects
the latest challenger prediction per fixture. Eight displayed fixtures resolve
to the broad M13.4 artifact, while Guingamp-Boulogne resolves to the older
10-sample artifact `90b6be23-72bd-561c-89ee-e2102ed987e6`. This explains why
one displayed forecast is highly differentiated while the other eight are
identical. It is an activation-governance limitation, not evidence that the
broad artifact learned Guingamp-specific effects.

## Current forecast differentiation

For the nine currently forecast next-12 fixtures:

| Diagnostic | Current value |
| --- | ---: |
| Forecast coverage | 9/12 (75.0%) |
| Distinct 1X2 triples | 2/9 |
| Distinct lambda pairs | 2/9 |
| Fixtures sharing the pooled output | 8/9 |
| Mean pairwise 1X2 Euclidean distance | 0.089613 |
| Home-lambda variance | 0.128448 |
| Away-lambda variance | 0.004812 |
| Non-zero team-effect share | 1/9 (11.1%) |
| Pooled-fallback share | 8/9 (88.9%) |

The pooled triple is Home `42.0967%`, Draw `26.4488%`, Away `31.4545%`.
Guingamp-Boulogne is Home `9.6427%`, Draw `37.8652%`, Away `52.4921%` from
the older artifact.

## Extreme Shadow/William Hill divergence audit

The rule is `absolute edge >= 10pp` or `absolute EV >= 25%`. It identifies 12
of the 27 current 1X2 overlaps. FEQ is `15.13` throughout. `Pooled` means all
four fixture-team attack/defence effects are neutral.

| Fixture | Outcome | Model | WH fair | Odds | Edge | EV | BAQ / freshness | Route | Likely cause |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| Grenoble-Metz | Away | 31.45% | 45.57% | 2.00 | -14.12pp | -37.09% | 99 / Fresh | Pooled B2 | Baseline weakness; competition transfer |
| Grenoble-Metz | Home | 42.10% | 26.81% | 3.40 | +15.29pp | +43.13% | 99 / Fresh | Pooled B2 | Baseline weakness; competition transfer |
| Guingamp-Boulogne | Away | 52.49% | 20.80% | 4.40 | +31.70pp | +130.97% | 40 / Stale | 10-sample B2; non-neutral | Insufficient team history; stale market |
| Guingamp-Boulogne | Draw | 37.87% | 26.91% | 3.40 | +10.95pp | +28.74% | 40 / Stale | 10-sample B2; non-neutral | Insufficient team history; stale market |
| Guingamp-Boulogne | Home | 9.64% | 52.29% | 1.75 | -42.65pp | -83.13% | 40 / Stale | 10-sample B2; non-neutral | Insufficient team history; stale market |
| Laval-Nantes | Away | 31.45% | 44.50% | 2.05 | -13.05pp | -35.52% | 40 / Stale | Pooled B2 | Baseline weakness; stale market |
| Laval-Nantes | Home | 42.10% | 26.07% | 3.50 | +16.03pp | +47.34% | 40 / Stale | Pooled B2 | Baseline weakness; stale market |
| Red Star-Sochaux | Away | 31.45% | 21.92% | 4.20 | +9.54pp | +32.11% | 92.75 / Aging | Pooled B2 | Baseline weakness; competition transfer |
| Reims-Dunkerque | Away | 31.45% | 21.74% | 4.20 | +9.72pp | +32.11% | 99 / Fresh | Pooled B2 | Baseline weakness; competition transfer |
| Reims-Dunkerque | Home | 42.10% | 52.17% | 1.75 | -10.08pp | -26.33% | 99 / Fresh | Pooled B2 | Baseline weakness; competition transfer |
| Saint-Etienne-Clermont | Away | 31.45% | 18.12% | 5.00 | +13.33pp | +57.27% | 40 / Stale | Pooled B2 | Baseline weakness; stale market |
| Saint-Etienne-Clermont | Home | 42.10% | 59.22% | 1.53 | -17.13pp | -35.59% | 40 / Stale | Pooled B2 | Baseline weakness; stale market |

No stored evidence proves that any William Hill price is an outlier. A single
bookmaker snapshot is insufficient for that classification. Fresh large
disagreements point primarily to transferred pooled-model weakness; stale
prices are an additional blocker, not a reason to alter either probability.
All outputs remain observational `PASS_DATA` evidence.

## Canonical candidate grid

The study evaluates exactly the cross-product of half-lives `30/90/180` days
and L2 penalties `0.01/0.1/1.0`. Every fit is deterministic, finite, simplex
valid and team-specific inside the 76-row training scope. Metrics below are
weighted **in-sample fit diagnostics**, not development or promotion evidence.
`Distance` is mean pairwise Euclidean distance across 1X2 vectors.

| Half-life | L2 | Non-zero A/D | Max abs effect | Distance | Lambda variance H/A | B2 score NLL | B3 score NLL | rho | Strict next-12 coverage |
| ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 30 | 0.01 | 28/28 | 2.9544 | 0.5223 | 1.1638 / 0.9359 | 2.3491 | 2.3491 | +0.01 | 0/12 |
| 30 | 0.1 | 28/28 | 1.7129 | 0.5067 | 1.1121 / 0.8999 | 2.3682 | 2.3681 | +0.01 | 0/12 |
| 30 | 1.0 | 28/28 | 0.9162 | 0.4311 | 0.8029 / 0.6517 | 2.4391 | 2.4390 | +0.02 | 0/12 |
| 90 | 0.01 | 28/28 | 2.9569 | 0.4937 | 0.9726 / 0.7414 | 2.4581 | 2.4579 | -0.05 | 0/12 |
| 90 | 0.1 | 28/28 | 1.7735 | 0.4811 | 0.9389 / 0.7197 | 2.4721 | 2.4718 | -0.05 | 0/12 |
| 90 | 1.0 | 28/28 | 0.9229 | 0.4229 | 0.7442 / 0.5565 | 2.5210 | 2.5208 | -0.05 | 0/12 |
| 180 | 0.01 | 28/28 | 2.9561 | 0.4857 | 0.9360 / 0.7047 | 2.4865 | 2.4861 | -0.07 | 0/12 |
| 180 | 0.1 | 28/28 | 1.7889 | 0.4737 | 0.9052 / 0.6852 | 2.4991 | 2.4987 | -0.07 | 0/12 |
| 180 | 1.0 | 28/28 | 0.9081 | 0.4192 | 0.7318 / 0.5364 | 2.5427 | 2.5423 | -0.07 | 0/12 |

Lower L2 values create more dispersion and lower in-sample NLL, but effects
near three log-goals are an obvious overfitting warning. The 30-day half-life
looks strongest only on reused training outcomes and is also the most
dispersed. Neither observation is eligible for selection without chronological
development evidence.

## B0-B3 descriptive comparison

The canonical M6 plan is `INSUFFICIENT_EVIDENCE`: 76 rows cannot form the
required 120-row train/validation/holdout structure. Consequently the matched
development sample count is zero and all out-of-sample candidate metrics are
unavailable. The following 180-day/L2=1.0 values reuse the 76 fitting rows and
are included only to verify implementation behavior.

| Family | 1X2 log loss | Brier | RPS | BTTS log loss | O/U log loss | Score NLL |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| B0 Competition Prior | 1.0268 | 0.6204 | 0.4645 | 0.6749 | 0.6256 | n/a |
| B1 Elo | 0.9735 | 0.5766 | 0.4207 | 0.6749 | 0.6256 | n/a |
| B2 Independent Poisson | 0.7801 | 0.4456 | 0.3027 | 0.5785 | 0.5492 | 2.5640 |
| B3 Dixon-Coles | 0.7818 | 0.4473 | 0.3033 | 0.5760 | 0.5492 | 2.5631 |

B1 is supported only as an independent canonical baseline. The repository does
not implement an Elo-informed B2/B3 parameter prior or input bridge, so no
hybrid is created.

At 180-day/L2=1.0, B3 fits `rho=-0.07`: it increases 0-0 and 1-1 mass and
reduces 0-1 and 1-0 mass. Relative to B2 across the 76 reused fitting rows:

- draw probability rises by 1.2215pp on average (maximum 1.8903pp);
- home and away each fall by 0.6107pp on average (maximum 0.9451pp);
- BTTS rises by 0.6107pp on average (maximum 0.9451pp);
- O/U 2.5 is unchanged within floating-point tolerance;
- scoreline NLL improves only from 2.5640 to 2.5631 in-sample;
- strict next-12 coverage remains 0/12.

This does not establish superiority.

## Coverage and activation decision

| Candidate route | Current next-12 coverage | Team-specific upcoming forecasts | Decision |
| --- | ---: | ---: | --- |
| B0 strict fitted scope | 0/12 | 0 | Research only |
| B1 strict fitted scope | 0/12 | 0 | Independent baseline only |
| B2 strict fitted scope | 0/12 | 0 | Reject activation |
| B3 strict fitted scope | 0/12 | 0 | Reject activation |
| Existing broad pooled B2 | 9/12 | 0 from broad artifact | Keep provisional state |
| Older 10-sample B2 | 1/12 | 1 | Do not elevate |

Activating any strict candidate would reduce coverage from 9/12 to 0/12. Adding
zero-valued unseen teams restores coverage but returns to the current pooled
output. Fitting the current upcoming Ligue 2 teams from one recent match each
would bypass the M6 eligibility and stability evidence and is not defensible.

No artifact is registered, no prediction is materialized, no comparison or
decision is recomputed, and no old row is changed. Forecast diversity and edge
distribution are therefore unchanged before/after. This is intentional.

## Calibration and decision safety

- Prospective completed evaluations: 0.
- Required dashboard/calibration floor: 200.
- Calibration status: `UNAVAILABLE`.
- No temperature, Platt or isotonic fit is created.
- M9 thresholds and ranking are unchanged.
- Production champion status remains `NO_CHAMPION`.
- Extreme edges remain observational and blocked by low FEQ, stale markets or
  the non-production boundary.

## Research diagnostics and tests

M13.5 adds deterministic research-only helpers for:

- the exact 3x3 canonical candidate grid;
- fitted-versus-explicit-zero team-effect profiling;
- probability and lambda differentiation;
- strict fitted-scope coverage;
- weighted B2/B3 fit NLL and numerical validity;
- matched B0-B3 development comparison that returns
  `INSUFFICIENT_EVIDENCE` when no canonical folds exist.

These diagnostics are sanity checks. They are not promotion metrics and make no
performance claim.

## Remaining limitations

1. Forty-four additional M6-eligible samples are required before the canonical
   120-row model-selection plan can run.
2. Current eligible data do not overlap the upcoming Ligue 2/Championship team
   scope, so differentiation cannot be transferred honestly.
3. Formal ridge effective degrees of freedom require additional fitting
   diagnostics such as the penalized Hessian trace.
4. A singular append-only Shadow activation pointer would be preferable to the
   current latest-prediction-per-fixture read convention.
5. Market-outlier classification requires independent timestamp-aligned market
   evidence; current stored William Hill snapshots alone cannot prove it.
6. Future matched prospective artifact comparison remains unavailable until
   completed valid observations exist for multiple artifacts.
