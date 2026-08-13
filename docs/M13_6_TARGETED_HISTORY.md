# M13.6 Targeted Historical Coverage Expansion

## Decision

`READY_FOR_MODEL_SELECTION_RESEARCH`

The production historical training set now overlaps the competitions and most
teams ElevenVector is forecasting. A bounded, result-only Highlightly wave
added 80 canonical completed fixtures from the 2025 seasons of Championship,
2. Bundesliga and Ligue 2. M6 eligibility increased from 76/140 to 120/220,
and strict current-fixture B2/B3 team coverage projects from 0/12 to 6/12.

No model artifact, calibration artifact, prediction, prospective observation
or champion assignment was created or changed.

## Baseline and gap map

- Initial repository HEAD and `origin/main`:
  `09b36ccf1a4a66864e534986846dd993727235a2`.
- Research rows: 140; eligible: 76.
- Eligible distribution: Eliteserien 63; K League 1 13.
- Exclusions: 52 `TEAM_HISTORY_UNAVAILABLE`; 12
  `COMPETITION_PRIOR_UNAVAILABLE`.
- Upcoming-team overlap: 0/24; strict fixture coverage: 0/12.

Before acquisition, each Ligue 2 and 2. Bundesliga upcoming team had one
admissible current-season result and needed two additional prior matches for
the M4 effective-sample threshold. Their competitions already had nine prior
results. Each Championship team had zero prior results and needed three; the
competition itself needed one prior result.

| Competition | Upcoming fixture | Initial team priors | Minimum additional | Competition prior |
| --- | --- | ---: | ---: | --- |
| Ligue 2 | Reims–Dunkerque | 1 / 1 | 2 / 2 | 9; exists |
| Ligue 2 | Red Star–Sochaux | 1 / 1 | 2 / 2 | 9; exists |
| Ligue 2 | Annecy–Rodez | 1 / 1 | 2 / 2 | 9; exists |
| Ligue 2 | Grenoble–Metz | 1 / 1 | 2 / 2 | 9; exists |
| Ligue 2 | Nancy–Montpellier | 1 / 1 | 2 / 2 | 9; exists |
| Ligue 2 | Saint-Étienne–Clermont | 1 / 1 | 2 / 2 | 9; exists |
| Ligue 2 | Guingamp–Boulogne | 1 / 1 | 2 / 2 | 9; exists |
| Ligue 2 | Laval–Nantes | 1 / 1 | 2 / 2 | 9; exists |
| Ligue 2 | Dijon–Pau | 1 / 1 | 2 / 2 | 9; exists |
| Championship | Wolves–Blackburn | 0 / 0 | 3 / 3 | 0; needs 1 |
| 2. Bundesliga | Kaiserslautern–Karlsruhe | 1 / 1 | 2 / 2 | 9; exists |
| Championship | Cardiff–Wrexham | 0 / 0 | 3 / 3 | 0; needs 1 |

## Targeted plan and cost gate

The governed plan issued one batched `matches` request for each exact active
competition, all with `season=2025`, `limit=100`, `offset=0`. It then removed
already-ingested provider fixture IDs and selected a deterministic one-minimal
subset prioritising newly covered upcoming teams, newly eligible M6 rows and
direct upcoming-team overlap. It stopped at the canonical 120-row threshold.

| Provider | Operation | Requests | Units | Allowance after | Reserve | Max returned | Max DB growth | Cost |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Highlightly | Championship results | 1 | 1 | 56 after this call | 20 | 100 | 1.2 MB | £0.00 |
| Highlightly | 2. Bundesliga results | 1 | 1 | 55 after this call | 20 | 100 | 1.2 MB | £0.00 |
| Highlightly | Ligue 2 results | 1 | 1 | 54 after this call | 20 | 100 | 1.2 MB | £0.00 |

Initial Highlightly use was 43/100 units. The dry-run had zero cache hits and
proved three live requests, three expected units, 54 units remaining, a
20-unit protected reserve, no overage path and £0.00 expected monetary cost.
The responses returned 100/100/100 fixtures, of which 98/100/100 were
completed. The selector persisted 12 Championship, 8 2. Bundesliga and 60
Ligue 2 results. No statistics, lineups, player boxes, odds or other rich
domains were requested.

Actual acquisition was exactly three Highlightly network requests, three
units, zero cache hits during the wave and £0.00. The provider ledger moved
from 87 to 90 network request rows and from 96 to 99 usage rows. Today's
Highlightly ledger moved from 48 records / 43 units / 5 cache hits to 51 / 46 /
5. Odds providers were untouched.

## Temporal and persistence integrity

All 80 result records were ingested at the truthful M2 response timestamps,
from `2026-08-13T19:30:40.991120Z` through
`2026-08-13T19:30:41.767476Z`. None was backdated. Every result has one
append-only M13.3 availability row using
`DERIVED_COMPLETED_FIXTURE_SETTLEMENT`; no result is model-available at or
before its own kickoff.

M4 reconstruction still enforces `kickoff < cutoff` and
`model_available_at <= cutoff`. Simultaneous fixtures remain batch-safe. The
target and future fixtures therefore cannot enter their own predictors.
Historical snapshots were rebuilt append-only for only the three changed
competitions; existing snapshots were not overwritten.

## Result

| Measure | Before | After | Change |
| --- | ---: | ---: | ---: |
| Canonical fixtures | 152 | 232 | +80 |
| Completed results | 140 | 220 | +80 |
| Research samples | 140 | 220 | +80 |
| Eligible samples | 76 | 120 | +44 |
| Upcoming teams in eligible set | 0/24 | 18/24 | +18 |
| Strict B2/B3 projected fixture coverage | 0/12 | 6/12 | +6 |
| Database size | 19,038,208 B | 20,594,688 B | +1,556,480 B |

Exclusions changed from 52 team-history and 12 competition-prior failures to
90 team-history and 10 competition-prior failures. The excluded count rises
because all 80 real fixtures become research rows; early rows in each newly
introduced season correctly remain ineligible while their competition/team
priors accumulate.

| Competition | Completed history | Eligible history | Upcoming fixtures | Upcoming teams covered |
| --- | ---: | ---: | ---: | ---: |
| Ligue 2 | 69 | 40 | 9 | 14/18 |
| Championship | 12 | 2 | 2 | 2/4 |
| 2. Bundesliga | 17 | 2 | 1 | 2/2 |
| Eliteserien | 89 | 63 | 0 | n/a |
| K League 1 | 33 | 13 | 0 | n/a |

| Fixture | Team eligible appearances | Forecast eligible | Strict B2/B3 scope |
| --- | ---: | --- | --- |
| Reims–Dunkerque | 8 / 7 | yes | yes |
| Red Star–Sochaux | 5 / 0 | no | no |
| Annecy–Rodez | 2 / 5 | yes | yes |
| Grenoble–Metz | 7 / 0 | no | no |
| Nancy–Montpellier | 8 / 5 | yes | yes |
| Saint-Étienne–Clermont | 4 / 6 | yes | yes |
| Guingamp–Boulogne | 5 / 5 | yes | yes |
| Laval–Nantes | 8 / 0 | no | no |
| Dijon–Pau | 0 / 5 | no | no |
| Wolves–Blackburn | 0 / 1 | no | no |
| Kaiserslautern–Karlsruhe | 1 / 1 | yes | yes |
| Cardiff–Wrexham | 0 / 1 | no | no |

Remaining unseen teams are Sochaux, Metz, Nantes and Dijon (two additional
admissible priors each), plus Wolves and Cardiff (three each). They are the
next minimal team-overlap wave if later evidence justifies more acquisition;
they do not block M6 research now.

## M6 research rerun

The canonical run produced report
`bfec36df90e3f80711c53515fb17783c6ed8993d851d2eb01254c71c80a1970d`,
status `OK`, with one chronological 60-train/20-validation fold and an isolated
40-row final holdout. The selected development setting was 30-day half-life,
L2 1.0; its fold log loss was 1.175067 over 18 matched predictions.

Final matched research metrics (not production promotion evidence):

| Family | Samples | 1X2 log loss | Brier | RPS | BTTS log loss | O/U log loss | Score NLL |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B0 competition prior | 27 | 1.078046 | 0.661179 | 0.516637 | 0.747781 | 0.667805 | n/a |
| B1 Elo | 27 | 1.005960 | 0.607720 | 0.463178 | 0.747781 | 0.667805 | n/a |
| B2 independent Poisson | 27 | 0.943304 | 0.560211 | 0.405608 | 0.836971 | 0.795902 | 3.279063 |
| B3 Dixon–Coles | 26 | 0.924888 | 0.546756 | 0.377497 | 0.807300 | 0.821062 | 3.209259 |

The harness made zero provider/network/AI calls and cost £0.00. Its calibration
candidates remain research-only; no calibration artifact was registered.

## Efficiency and storage

- Requests per newly eligible sample: `3 / 44 = 0.068182`.
- Units per newly eligible sample: `3 / 44 = 0.068182`.
- Requests per newly covered upcoming team: `3 / 18 = 0.166667`.
- Neon storage remains 20,594,688 bytes, 4.12% of the 500 MB budget.
- Largest table growth was `feature_snapshots`, from 1,417,216 to 2,744,320
  bytes (`+1,327,104`), due to the required append-only reconstruction.

## Governance state

- Model artifacts: 2, unchanged.
- Calibration artifacts: 0, unchanged.
- Prediction snapshots: 10, unchanged.
- Prospective observations: 10, unchanged.
- Prospective evaluations: 0, unchanged.
- Champion assignments: 0, unchanged (`NO_CHAMPION`).
- External monetary cost: £0.00.
- `.env.local` remained local-only and unchanged.
- The three protected audit scripts remained untracked and unchanged.

## Verification

- `make ingestion-test PYTHON=.venv/bin/python`: 5 passed.
- `make feature-test PYTHON=.venv/bin/python`: 2 passed.
- `make research-test PYTHON=.venv/bin/python`: 22 passed.
- `make shadow-test PYTHON=.venv/bin/python`: 10 passed.
- `make db-test PYTHON=.venv/bin/python`: 27 passed, 186 deselected.
- `make verify PYTHON=.venv/bin/python`: 186 passed, 27 deselected; repository
  sanity, secret guard, Ruff, formatting and typecheck passed.
- `npm run typecheck`: passed.
- `npm run build`: passed.
- `git diff --check`: passed.
