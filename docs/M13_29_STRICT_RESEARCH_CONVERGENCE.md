# M13.29 local strict research and convergence

## Scope

This workflow consumes an immutable local research snapshot. It has no database
URL, provider adapter, acquisition, market input, or persistence operation.
Historical reports and artifacts remain immutable. Research checkpoint artifacts
are `RESEARCH_ONLY`, uncertified, and must not be registered for Shadow use.

## Legacy compatibility semantics

`research.predict_goal_model` historically used `.get(team, 0.0)` for four
attack/defence effects. It rejected an unknown competition, but a known
competition with an unseen home/away team could receive a B2/B3 forecast.
`benchmark_predictions` therefore exposed these rows to development evaluation,
hyperparameter selection, OOF calibration, and final-holdout metrics. B0 has no
team effects; B1 uses its separate initial Elo prior of 1500 for an unseen team.
The zero fallback does not insert rows into training or create fitted team
parameters. `registry.infer_with_artifact` already rejects missing competition
or team parameters before inference. Pooled artifacts are a separate explicitly
governed route; they are not evidence of fitted unseen-team effects.

The explicit `strict_team_scope=True` research mode rejects incomplete fitted
maps before model-input construction. The legacy default is retained solely for
backward-compatible historical diagnostics; it cannot certify a new artifact.
The new `strict_research` command always uses strict forecasts for selection.
Its legacy outputs are labelled historical comparators and are never admitted
to corrected selection. Scope exclusions retain fold, fixture, competition,
home/away identities, and which side is unseen.

For each chronological fold, corrected evaluation intersects fixture identities
across **all four families and all nine already-approved candidates**. Invalid
numerical predictions are excluded from the same common set, not converted into
zeros or a model-specific denominator. Empty common folds fail closed. Both
pooled proper scores and unweighted mean fold log loss are reported; the latter
preserves the existing M6 hyperparameter ranking rule. The final holdout is
examined only after development selection and has separately labelled original
and strict denominators. Family ranking must not be confused with the legacy
`select_hyperparameters` operation, which selects parameters within B3 only.

## Existing optimizer, unchanged

For fixture m, the Poisson-stage objective is

`F = sum_m w_m [exp(eta_H)-y_H eta_H+log(y_H!) + exp(eta_A)-y_A eta_A+log(y_A!)]
     + L2/2 * sum_t (attack_t^2 + defence_t^2)`.

The existing algorithm uses diagonal-scaled gradient descent. Its step is
`0.18 / sqrt(1 + iteration/40)`. Competition gradients divide by competition
weight; team gradients divide by team weight plus L2. Attack and defence are
centred, with the compensating intercept shift preserving lambdas. There is no
line search or convergence-based stopping rule: the default is exactly 600
iterations. Global objective monotonicity is not guaranteed by this code.
Observed checkpoint decreases are not a proof of monotonicity at every step.

After that stage, rho is selected from the existing `[-0.30, 0.30]` grid in 0.01
steps using the conditional weighted Dixon–Coles score likelihood and its
existing validity/tie policy. The gradient fitter is **not** joint optimization
of the full Dixon–Coles likelihood. No objective, initialization, recency weight,
regularization, update, centring rule, or rho policy was changed by this task.
Checkpoint callbacks observe copied state; tests require exact equality with
independently stopped uninstrumented fits.

## Finite-optimum prerequisite

Intercept and home advantage are unpenalized. Positive weighted home and away
goal totals in every fitted competition are required for a finite minimizer.
For a competition with zero away goals, the direction

`mu_c -> mu_c - k; h_c -> h_c + k`, for `k > 0`,

preserves all home intensities and the team regularization penalty while
multiplying every away intensity by `exp(-k)`. Its away negative-log-likelihood
term decreases strictly for every finite k. The infimum occurs only at zero
away intensity, requiring unbounded log parameters. A zero home-goal channel has
the analogous unpenalized decreasing-home-intensity direction.

This is not resolved by a smaller update, a larger iteration budget, a stable
probability display, or a looser tolerance. Removing the competition, inserting
a pseudocount, or penalizing the intercept changes scope/mathematics and requires
a separately governed decision. The certification task makes none of those
changes.

## Versioned certificate

`poisson-dual-gap-certificate-v1.0.0` requires all of:

1. Finite parameters/diagnostics and finite-optimum prerequisites.
2. Valid mean-zero attack/defence identification (absolute residual <= 1e-10).
3. A feasible Poisson-stage dual bound and mean primal-dual gap <= **1e-8 nats
   per weighted fixture**.
4. Deterministic independent fitting and inference.
5. Existing all-scope numerical probability/rho gates, including tail <= 1e-8
   and simplex/complement residuals <= 1e-10.

The 1e-8-nat budget is an explicit numerical objective-accuracy budget, not the
previous ad-hoc 1e-4 log-update threshold and not a threshold inferred from this
run's score or profitability. It bounds average optimization error directly;
updates and prediction drift remain diagnostics. The budget is fixed by policy
version and cannot be relaxed per run. Data with a nonattained optimum fail
independently of this budget. A finite numerical approximation to a boundary
solution must not be described as a converged finite artifact.

### Dual construction and justification

For each home/away observation, let `u=w*exp(eta)` and `v=w*y`. Rescale u within
each competition/side to its observed weighted goal total, obtaining q. Thus
`r=q-v` sums to zero for each competition and for its home channel, satisfying
the dual constraints for unpenalized intercepts/home advantages.

The dual lower bound is

`D = sum(q - q*log(q/w)) - ||P A_team^T r||^2/(2*L2) + sum(w*log(y!))`,

with `0*log(0)=0`; P removes the mean separately in attack and defence blocks.
This follows by conjugacy of the weighted exponential likelihood and the
quadratic regularizer restricted to the centred subspace. Weak duality gives
`D <= F* <= F`, so `F-D` bounds remaining objective improvement. The code checks
feasibility and weak-duality consistency with a scale-aware floating-point
allowance of `64 * machine_epsilon * objective/goal scale`; it does not mask a
material negative gap. The diagnostic is conditional on the supplied snapshot
and existing staged fitter, not a statistical guarantee of forecast quality.

Tests cover a known exact finite optimum, a perturbed nonoptimal fit, a valid
dual lower bound, the zero-goal nonattainment direction, tiny updates caused by
a vanishing learning rate, nonfinite values, missing independent/numerical proof,
and rejection of per-run budget changes.

## Reproduction

All paths below are local. Replace the shell variables with the saved snapshot,
old report, and a new output directory. Do not supply a production DB URL.

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.strict_research \
  --snapshot "$SNAPSHOT_PATH" --output-directory "$REPORT_OUTPUT_A" --workers 3
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.strict_research \
  --snapshot "$SNAPSHOT_PATH" --output-directory "$REPORT_OUTPUT_B" --workers 3
PYTHONPATH=python/src .venv/bin/python tools/research/trace_convergence.py \
  --snapshot "$SNAPSHOT_PATH" --report "$OLD_M6_REPORT_PATH" \
  --output-directory "$TRACE_OUTPUT" --checkpoints 600 1200 2400 4800
make research-test model-test verify PYTHON=.venv/bin/python
```

The trace includes the first/middle/last eligible fixture per competition as a
deterministic probe set. It records the objective and dual bound, projected
gradient, one-step update, one-step parameter/objective deltas, parameter ranges,
rho, uncertified artifact hash, and maximum successive prediction changes.
A failed certificate ends the path before final artifact creation or persistence.

## Verified local result (2026-09-04)

Initial HEAD, fetched origin/main and direct remote main were all `dab3b973ce02539f5fdfdc91aeb7dad32f3440f3`.
Snapshot: 2,646 total / 1,832 eligible / 814 excluded; fingerprint
`86dc4ad651f559a41b7c7089affa7a97a23c022f02753160ee7aa743ee9221ef`.

Two independent runs refitted all 78 development folds for all nine approved
candidates (702 fits per run). All nine historical B3 fold losses, mean losses
and counts exactly reproduce the immutable M6 report. The final strict reports
are identical, including holdout metrics and every matched fixture identity:
`376b34609709b9da9950a436247740c869afca2ec6d4970c973ce67bcdf6e221`.
The report finalizer separates the within-B3 choice from the family comparison;
normalizing the independently computed reports does not refit or alter scores.

Legacy fallback affects 229 development fold/fixture pairs (HOME 54 / AWAY 57 /
BOTH 118), across 25 competitions. Another 85 development rows have unseen
competitions. Numerical availability also differs between B3 candidates in
46 of 78 folds. Strict matching retains 1,315 observations for every compared
candidate and family. Exact identities are retained in the report and in local
`development-fallback-fixtures.csv` / `holdout-fallback-fixtures.csv` exports.

Primary metric below is the unweighted mean fold 1X2 log loss, preserving the
legacy selection rule. B2/B3 columns use the frozen 30-day/L2=1 configuration.

| Model | Historical loss | Historical n | Strict matched loss | Strict n |
| --- | ---: | ---: | ---: | ---: |
| B0_COMPETITION_PRIOR | 1.105743291 | 1647 | 1.105377879 | 1315 |
| B1_ELO | 1.076773190 | 1647 | 1.081472533 | 1315 |
| B2_INDEPENDENT_POISSON | 1.152087662 | 1647 | 1.116401506 | 1315 |
| B3_DIXON_COLES | 1.156270668 | 1643 | 1.119938714 | 1315 |

**LEGACY_SELECTION_STILL_VALID**, specifically for the actual historical
within-B3 hyperparameter choice: 30 days / L2=1. Family rank remains
B1 > B0 > B2 > B3 before and after matching. This is not a claim that B3
won model-family selection or merits promotion. The approved grid was not expanded.

The holdout contains 40 rows, including six unseen-team rows (three HOME /
three AWAY; five K League 1 and one Ligue 2). The strict subset has 34 rows.
Holdout 1X2 log loss (different denominators are intentionally labelled):

| Model | Historical n=40 | Strict n=34 |
| --- | ---: | ---: |
| B0_COMPETITION_PRIOR | 1.096929149 | 1.092134457 |
| B1_ELO | 1.087375639 | 1.082738341 |
| B2_INDEPENDENT_POISSON | 1.121291889 | 1.072573292 |
| B3_DIXON_COLES | 1.122266165 | 1.072073930 |

### Unchanged optimizer trace

| Iterations | Objective | Last objective delta | Next update max | Last parameter delta | Mean dual gap |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 600 | 433.302202194072 | -1.6045752e-06 | 0.00071500905 | 0.00071607403 | 1.4276365e-05 |
| 1200 | 433.301607306658 | -6.3047651e-07 | 0.00037917431 | 0.00037946982 | 1.0544395e-05 |
| 2400 | 433.301148912460 | -2.3828062e-07 | 0.00019650064 | 0.00019657927 | 7.668713e-06 |
| 4800 | 433.300806692716 | -8.7876799e-08 | 0.00010042765 | 0.00010044807 | 5.5218379e-06 |

All checkpoints use 1,832 samples, 485 fitted teams, 28 competitions, rho=0.
The 600-iteration fitted parameters exactly reproduce the M13.28 provisional
fit. All four checkpoint artifacts independently reproduce exactly. Checkpoint
hashes below identify RESEARCH_ONLY diagnostics, never a certified final artifact.

| Iterations | Attack range | Defence range | Checkpoint artifact hash |
| ---: | --- | --- | --- |
| 600 | [-0.8278076882039614, 0.9531146930821965] | [-0.7572781670363855, 0.8875992141313054] | `f5d039306ea6dfed2c0036dbed655d9afff1a54c221813cf1cb3c25f61526af4` |
| 1200 | [-0.8278040707031605, 0.9531191706138378] | [-0.7572816648079044, 0.8875887887543626] | `5cd81f7813f0e296a32500ac919b1616bc3c8da1846527ba299054ea8f79d70e` |
| 2400 | [-0.8278050983928772, 0.9531180094597398] | [-0.75728056584096, 0.8875899727411749] | `62e80e30640dd30842d2fdbd59b1678798a1211cb17cd23b941fb07df2886957` |
| 4800 | [-0.8278058177767859, 0.9531171971510196] | [-0.7572797984171915, 0.8875912880601525] | `df7d2855be4da99a48ed5d4c1b4631a18c54efea5b57df5508ea8c9e8cbed625` |

The 82 deterministic probes use first/middle/last eligible fixture per
competition. Maximum absolute successive prediction changes:

| Checkpoints | Lambda H | Lambda A | H | D | A | BTTS | Over 2.5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 600 to 1200 | 0.004160461 | 0.008187330 | 0.004520996 | 0.001426962 | 0.003094035 | 0.004952883 | 0.000750693 |
| 1200 to 2400 | 0.003202412 | 0.006329932 | 0.003494665 | 0.001119309 | 0.002375356 | 0.003874586 | 0.000581002 |
| 2400 to 4800 | 0.002388971 | 0.004737468 | 0.002615165 | 0.000846974 | 0.001768191 | 0.002925783 | 0.000435110 |

These are not negligible across the entire probe set. At 4,800 iterations,
projected gradient L2 is 0.000621892267; the largest component is 0.000440509209.
Finite team effects remain modest, but the League One intercept moves from
-3.453639880 to -4.402050010 and its home advantage from 3.435299559 to
4.395006167. A shrinking learning-rate-scaled update masks boundary drift.

### Certification decision: STOP

League One has one eligible fixture, score 1-0:
`21b8d6b3-5ab6-4bed-a4bc-4d4b8f855e09` (competition
`97a5a604-1a49-434a-8731-58921a567838`). Its zero-away-goal channel proves
nonattainment under the unchanged model. At 4,800, applying the analytical
direction with k=1 reduces the objective from 433.30080669271626 to
433.30025177550294 without changing home intensities or team penalty.

The certificate FAILS finite-minimizer and objective-error-budget gates;
its mean dual gap is 5.521837852e-6 versus the fixed 1e-8 budget. Independent
repeat, centring, temporal integrity and finite diagnostics pass. All-combination
probability certification is not run after this blocking prerequisite (count 0);
the 82 probes do not substitute for it. No final strict artifact is created.
Changing penalties, pseudocounts, or eligible competition scope requires a
separate governed model decision. More iterations or a looser tolerance cannot
produce a finite optimum for the current scope.

Local evidence: `data/research/m13_29/final-evidence.json`, final-a/final-b
report directories, `trace-final/convergence-trace.json`,
`nonattainment-proof.json`, and `legacy-grid-parity.json`.
Production Neon queries 0; provider calls 0; market calls 0; production writes 0;
cost GBP 0.00. Persistence GO/STOP: **STOP**.

Verification: research tests 28 passed; model tests 14 passed; certificate
regression tests 5 passed; full verify 268 passed / 34 deselected; TypeScript
check, production build, lint and diff whitespace checks passed.
