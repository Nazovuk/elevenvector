# M13.40 governed population Poisson qualification

Outcome: **M13.40 BLOCKED — SELECTED_POOLED_HOLDOUT_QUALITY_GATE_FAILED**.
No final challenger was fitted, persisted or routed. The development-selected
global Poisson failed the preregistered held-out B0 floor: 1X2 log loss
0.997006 versus 0.968403 on the same 32 forecasts. The alternative competition
candidate also scored worse than B0; it was not substituted after seeing holdout.

## Existing implementation

`registry.prepare_shadow_activation` calls the provisional B2 fitter on M6
feature-eligible rows with half-life 180 days, team L2 1 and 600 iterations, without
fitting DC rho. It averages fitted competition log intercepts and home advantages
using unweighted training competition row counts, copies those shared coefficients
to its declared scope, and explicitly stores zero attack/defence effects.

Consequently it produces a single shared pair of Poisson intensities within a
narrow parameter-key scope. It is a provisional complete-pooling projection of a
team fit, not the maximum-likelihood fit of a population-only likelihood, and not
a hierarchical partial-pooling model. Its M6-feature requirement unnecessarily
restricts the evidence a genuine population likelihood could use.

It uses `goal-model-v1.0.0`, `INDEPENDENT_POISSON`, EARLY, the M7 `model-artifact-v1.0.0`
artifact schema, and SHADOW_ELIGIBLE permission; calibration and performance
claims are unavailable. Its inference requires compatible schema/contract,
BASIC or supported BROAD class, competition intercept/home-advantage keys and
both teams' parameter keys. Latest scope: K League 1, Ligue 2, Eliteserien,
Championship and 2. Bundesliga; 68 teams, 76 fit samples. Older scope: Ligue 2
and 2. Bundesliga; 20 teams, 10 samples, obsolete schema/contract. Neither has
parameters for any of the 34 current B3 gaps. No production champion exists.

## Separate local population contract

`elevenvector_quantitative.pooled` implements the already-governed independent
Poisson likelihood with the team effects absent from the model:

- Global: `X ~ Poisson(lambda_H)`, `Y ~ Poisson(lambda_A)`.
- Competition: `X ~ Poisson(lambda_H,c)`, `Y ~ Poisson(lambda_A,c)`.
- `w_i = exp(-log(2) * age_days_i / 180)`.
- For each fitted group, `lambda_H = sum(w_i * home_goals_i) / sum(w_i)`;
  `lambda_A = sum(w_i * away_goals_i) / sum(w_i)`.
- Equivalent log coordinates are `mu = log(lambda_A)` and
  `h = log(lambda_H / lambda_A)`.

Model version: `population-poisson-v1.0.0`. Scope policy:
`population-competition-support-v1.0.0`. No learned team effects, team-key padding,
partial pooling, covariates, markets, calibration or DC correction are introduced.
The canonical adaptive Poisson grid is reused directly, without passing fictitious
team-strength inputs to B3. H/D/A, BTTS and O/U derive from the same score matrix.

The finite optimum requires positive home and away weighted goal totals. In
independent log-rate coordinates the Hessian at the optimum is diagonal with
entries `sum(w_i * home_goals_i)` and `sum(w_i * away_goals_i)`, both strictly
positive. The analytic solution has zero score gradient within floating tolerance.
This certificate is appropriate to this likelihood; it is not a DC certificate.

Statistical scope requires at least 30 owned training rows per competition,
independently of mathematical existence. Total supported training requires 60.
These are fixed reporting safeguards, not claims of sufficient calibration or
statistical precision. Unsupported and sparse competitions do not borrow an
unvalidated global fallback. Scope decisions use each training partition only.
Positive weights, duplicate IDs, integer final scores and availability are checked.
The numerical guard preserves maximum lambda 8, tail <=1e-8 and simplex/complement
error <=1e-10. Changing the scope minimum requires a new policy.

The population mathematics does not consume Elo or per-team attack/defence.
A separate future approved route could serve MODEL_DEGRADED without relabelling
it BASIC, but must validate canonical identity, supported competition, input
schema and home/away/neutral-venue semantics. M4 currently marks neutral venue
NOT_APPLICABLE rather than asserting an observed non-neutral venue; this is an
additional future integration check, not permission to invent a feature.
Existing B3/legacy eligibility, finite-support and convergence policies are unchanged.
No production registry adapter or deployment route was added.

## Frozen research design

Policy hash:
`9630d1917d320cae757c665c328b5b5bef51e999d15c984bf1e7d7771e6bd447`.
Policy was written before candidate metrics. Source snapshot:
`d33f63fa5d9b96cf483e1b86b150df2a98900b670f035971510ed89afc4b4d57`.
Separate pooled cohort fingerprint:
`363ecb010986a9c215e991839fdafbb5d79381f1ba4a2c16d66d14eae841e7fd`.

The local corpus has 2,698 immutable canonical completed results. Ten are outside
the current active governed registry (League One and Coupe de France); 2,688
pooled-eligible rows remain, across 32 competitions and 525 teams, June 9, 2025
through August 21, 2026. Their M4 labels are 2,366 BASIC, 5 BROAD, 317 DEGRADED;
only 1,862 meet team-specific B3 feature eligibility, which is not required here.

Exact local result IDs/scores/teams/competitions are bound to the immutable
snapshot. Explicit `historical-availability-v1.0.0` settlement timestamps equal
kickoff plus eight hours; real ingestion timestamps are not rewritten. All
training availability precedes the validation block cutoff. Targets and tied
kickoff batches cannot straddle training and validation. This is reconstructed
historical research, not claimed prospective capture.

The final 40 chronological rows are frozen as holdout. Four development blocks
use expanding training, with boundaries moved to preserve kickoff ties:

| Fold | Available training | Validation |
|---|---:|---:|
| 1 | 524 | 530 |
| 2 | 1,021 | 529 |
| 3 | 1,568 | 531 |
| 4 | 2,117 | 529 |

Rank global and competition population candidates by development 1X2 log loss
on exactly common admissible IDs; an exact tie favors global. No hyperparameter
search or coverage-based choice. The old projected B2 family is a diagnostic
comparator, with its original BASIC/BROAD and team-key restrictions; it is not
eligible for final certification under the new population contract.

Selection and the quality gate are separate. Selected development AND holdout
log loss must each be no worse than B0 on at least 30 matched forecasts, with all
four development folds represented. Failure blocks final fitting and persistence.
B0 reuses the repository's competition prior with +1 outcome smoothing and +1/+1
binary smoothing. The final holdout cannot select another model or calibration.
Historical records may have appeared in prior research; this is not a novel
prospective test set.

## Results and denominators

Each table compares exactly matched fixtures. Losses are lower-is-better.
Population and B0 development coverage is 1,146/2,119; holdout is 32/40.
Sparse/unseen training competition scope accounts for abstention.

| Development, n=1,146 | 1X2 LL | Brier | BTTS LL | O/U LL | Score NLL |
|---|---:|---:|---:|---:|---:|
| Global population | 1.068717 | 0.646089 | 0.692333 | 0.693218 | 3.032865 |
| Competition population | 1.072226 | 0.648715 | 0.689362 | 0.701118 | 3.045026 |
| B0 prior | 1.083040 | 0.655052 | 0.695854 | 0.700607 | N/A |

| Holdout, n=32 | 1X2 LL | Brier | BTTS LL | O/U LL | Score NLL |
|---|---:|---:|---:|---:|---:|
| Global population, selected | 0.997006 | 0.596500 | 0.711675 | 0.693771 | 3.235295 |
| Competition population | 1.005209 | 0.601788 | 0.678226 | 0.636864 | 3.191060 |
| B0 prior | 0.968403 | 0.579505 | 0.682996 | 0.630444 | N/A |

On the separate legacy-common development set (908), global/competition/legacy/B0
log losses are 1.065873 / 1.069701 / 1.066562 / 1.078714. On the legacy-common
holdout set (23), they are 0.922429 / 0.958042 / 0.931086 / 0.917886. That 23-row
comparison is below the reporting gate and does not qualify the old artifact.

A fixed-seed 1,000-repeat paired matchday bootstrap for selected minus B0 gives
95% intervals [-0.028287, 0.001258] on development (102 days) and
[-0.052056, 0.075924] on holdout (only four days). These do not establish stable
superiority. Calibration remains unavailable; there was no calibration fit.

All 3,287 generative evaluation outputs pass finite-rate, coherent probability,
complement and tail checks. Lambda range is 0.875748–1.928205; maximum tail
9.990707e-9; maximum normalization residual 1.110223e-16. Inference repeats exactly.
Numerical success does not overturn the failed research gate. No final artifact
or final convergence certificate was issued.

## Entire current governed horizon and disposition

Fresh September 5–12 Europe/London horizon: 64 fixtures, 30 competitions,
128 teams, all 64 stage-open. B3 covers 30; 34 remain unavailable.

Owned population support: 27 supported competitions, five mathematically finite
but statistically sparse (Primeira Liga, Super Lig, Jupiler Pro League, Eredivisie,
Bulgarian First League), and six governed competitions with no owned result
support (Allsvenskan, Bundesliga, Danish Superliga, Norwegian First Division,
Superettan, Urvalsdeild). No observed competition has a zero-total finite-optimum
failure in the pooled cohort.

Eleven current B3 gaps lie in supported competition scope. This is a scope-only
ceiling, not eleven qualified forecasts. It differs from M13.39's eight because
a genuine population-only likelihood does not require the legacy BASIC feature
contract. Even the scope-only 41/64 ceiling is below 70%; quality-qualified gain
is zero. Actual combined readiness stays 30/64 = 46.875%, unavailable 34.

A frozen holdout-stage population model was compared with the 30 current persisted
B3 predictions for probability diagnostics only; mean absolute H/D/A difference
is 0.085304. B3 remains the route for all 30. Historical holdout ID overlap is 23,
but the archived B3 report has aggregate metrics only (40 rows, LL 1.029727).
No valid paired historical B3 quality comparison can be extracted for that subset;
comparing different denominators or refitting B3 would be inappropriate.

`70_PERCENT_WITH_POOLED_NOT_PROVEN`: 45 forecasts required, 15 additional.
`POOLED_PERSISTENCE_NOT_JUSTIFIED`: artifact/feature/prediction/prospective/audit
write manifest contains zero rows and zero estimated write bytes.

Keep B3 priority and explicit unavailable states. History acquisition still has
zero qualified useful requests. A future M13.41 should pre-register independent
validation/calibration research with an untouched temporal evaluation window,
without retuning on this holdout, refitting B3, or interpreting B0's better score
as automatic persistence authority. No provider or production write is justified.

## Reproduction and evidence

Pure model tests: `PYTHONPATH=python/src .venv/bin/python -m pytest python/tests/test_pooled.py`.
Local run scripts, frozen policy, exact cohort/fold IDs, prediction arrays, metrics,
bootstrap results, scope audits and every current fixture route are retained in
ignored `data/recovery/m13_40/`. No source snapshot or B3 artifact was changed.
The general module is network-free; no database schema or production route changed.
