# M13.11 Decision Evidence Coverage Closure

## Scope and immutable baseline

M13.11 improves the evidence path for the existing 43-fixture product universe.
It does not change model mathematics, B3 parameters, calibration, M9 thresholds,
ranking, the approved UX, or Production champion state.

The complete 43-row read-only production matrix was captured at
`2026-08-14T10:01:18.799308Z`, before any provider operation. Each row included
fixture/date/competition, forecast route and unavailable reason, FEQ and its
persisted components, WH state/freshness, BAQ components and blockers,
comparison state, Last-5 counts, schedule/context/XI state, and latest decision
reason. The same row schema is persisted in every product refresh's
`coverage_metrics.fixtures` evidence.

Baseline summary:

| Evidence | Count |
| --- | ---: |
| Governed fixtures | 43 |
| B3 team-specific forecasts | 24 |
| Pooled forecasts | 9 |
| Forecast unavailable | 10 |
| WH Fresh / Aging / Stale / Unavailable | 4 / 1 / 11 / 27 |
| Admissible WH | 5 |
| Model-market comparisons | 16 |
| Last-5 home / away / both | 23 / 19 / 18 |
| Schedule / context / XI | 43 / 43 / 0 |
| Decision-ready packages | 0 |
| Latest decisions | 43 `PASS_DATA` fixtures |

The FEQ component gap distribution was history 36, team process 43, schedule
39. The latest decision reason distribution was 33 `FEATURE_QUALITY_LOW` and
10 `PREDICTION_INCOMPATIBLE`. Missing market evidence produced the canonical
BAQ blocks; no numeric component was invented.

## Forecast gap closure decision

The ten forecast gaps are nine `TEAM_HISTORY_UNAVAILABLE` and one
`ARTIFACT_SCOPE_INCOMPATIBLE` (Sheffield United–Birmingham). The nine degraded
fixtures need one result for each currently unseen side (13 team priors in
total), but every one of the ten fixtures also contains at least one team absent
from every current B3 and pooled artifact parameter map. Result acquisition
therefore cannot create a legitimate forecast under the current artifacts.

The minimum legitimate fix for all ten is
`NO_LEGITIMATE_FIX_UNDER_CURRENT_ARTIFACTS`. M13.11 makes zero result-history
requests and does not refit, expand, tune, or replace an artifact.

## Targeted football evidence

The existing M9 FEQ floor remains 70. Existing completed results were exhausted
first. The only targeted Highlightly history work is the team-statistics domain
for already canonical completed fixtures. It requests no results, lineups, or
player boxes and cannot alter a completed result.

The bounded selector requires three completed process-stat priors for both
teams, projects FEQ using the existing history/team-process/schedule formula,
maximises fixtures clearing the unchanged FEQ floor, deduplicates shared
historical fixtures, and stops before the protected reserve.

The production preflight selected five Ligue 2 fixtures from 15 deduplicated
statistics requests: Reims–Dunkerque, Red Star–Sochaux,
Nancy–Montpellier, Saint-Étienne–Clermont, and Guingamp–Boulogne. Projected FEQ
values were 88.81, 78.85, 93.54, 82.40, and 88.27. These are maximum expected
gains, not fabricated evidence; an empty/incomplete provider response remains
explicit.

## William Hill reconciliation

The baseline 27 missing snapshots decomposed into:

- 14 provider events present in the stored discovery response but blocked by
  exact team aliases;
- 13 unsupported fixtures in K League 1 or Eliteserien under the current
  Odds-API.io competition route.

The exact observed aliases are versioned as
`hosted-bootstrap-identity-v1.2.0`. No fuzzy matching was added. The selective
refresh targets 14 known missing events, 11 stale snapshots, and one aging
snapshot. Four fresh snapshots receive no request. The existing batch cap
requires at most one discovery plus three moneyline calls (four units).

## Decision package and orchestration

The cumulative product funnel is:

1. fixture;
2. fixture + current forecast;
3. forecast + both Last-5 histories;
4. forecast + admissible WH;
5. forecast + WH + comparison;
6. forecast + FEQ at least 70 + admissible BAQ + comparison.

XI is not required by this current evidence-package definition because the
existing EARLY policy does not require it. Every fixture remains visible at
every stage.

`product-refresh-v1.1.0` executes fixture refresh, targeted completed-match
evidence, local feature/context rebuild, forecast routing, selective WH
refresh, comparison/decision materialisation, then prospective capture. The
plan exposes exact targets, units, current use, reserve, expected gains, and
£0.00 cost before live execution. Repeated runs recalculate gaps and issue no
statistics or WH request once evidence is complete and fresh.

## Invariants

- no provider call from Today, drawer, or any page render;
- no synthetic evidence and no timestamp backdating;
- no target WH odds in intrinsic probabilities;
- no threshold, ranking, model, calibration, or champion change;
- no AI, XI project, automatic betting, paid provider, or Vercel upgrade;
- external monetary cost remains £0.00.
