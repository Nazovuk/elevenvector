# M13.20 Analysis Coverage Closure

## Outcome

M13.20 expanded the fixed 214-fixture analysis cohort from 20 to 28 forecasts without making a provider request. The work reused retained, exact Highlightly league-season result payloads, rebuilt only affected research features, registered a broader B3 shadow artifact, and rematerialized forecasts. No market provider was called, no production champion was promoted, and no decision threshold or model mathematics changed.

The controlled acquisition decision was therefore to stop before network Wave 1: the existing-cache package dominated every positive-quota package on cost and produced a measurable conversion gain.

## Fixed-cohort conversion matrix

| State | Before | After | Delta |
| --- | ---: | ---: | ---: |
| Forecast available | 20 | 28 | +8 |
| Team-specific route | 14 | 24 | +10 |
| Pooled route | 6 | 4 | -2 |
| Unavailable | 194 | 186 | -8 |
| `CURRENT_STAGE_NOT_OPEN` | 104 | 106 | +2 |
| `TEAM_HISTORY_UNAVAILABLE_BOTH` | 88 | 78 | -10 |
| `TEAM_HISTORY_UNAVAILABLE_HOME` | 2 | 1 | -1 |
| `TEAM_HISTORY_UNAVAILABLE_AWAY` | 0 | 1 | +1 |

The root-cause movements include the passage of kickoff time and route reclassification during the run; they are not a claim that every state transition maps one-for-one to the eight new forecasts.

## Final competition matrix

| Competition | Fixtures | Forecasts |
| --- | ---: | ---: |
| 2. Bundesliga | 7 | 7 |
| Championship | 22 | 9 |
| Eliteserien | 6 | 6 |
| K League 1 | 10 | 6 |
| Allsvenskan | 2 | 0 |
| Belarusian Premier League | 6 | 0 |
| Brazil Serie A | 4 | 0 |
| Bulgarian First League | 2 | 0 |
| Bulgarian Second League | 10 | 0 |
| Challenger Pro League | 5 | 0 |
| Chinese Super League | 10 | 0 |
| Danish 1st Division | 4 | 0 |
| Eerste Divisie | 2 | 0 |
| Ekstraklasa | 5 | 0 |
| Eredivisie | 6 | 0 |
| I Liga | 6 | 0 |
| Icelandic 1. Deild | 5 | 0 |
| J1 League | 16 | 0 |
| Jupiler Pro League | 6 | 0 |
| La Liga | 3 | 0 |
| Liga Portugal 2 | 5 | 0 |
| Liga Profesional Argentina | 7 | 0 |
| Ligue 1 | 1 | 0 |
| Ligue 2 | 7 | 0 |
| Norwegian First Division | 4 | 0 |
| Pershaya Liga | 10 | 0 |
| Premier League | 5 | 0 |
| Primeira Liga | 5 | 0 |
| Scottish Championship | 4 | 0 |
| Scottish Premiership | 6 | 0 |
| Segunda Division | 7 | 0 |
| Serie A | 2 | 0 |
| Serie B | 2 | 0 |
| Super Lig | 6 | 0 |
| Superettan | 5 | 0 |
| Urvalsdeild | 1 | 0 |
| **Total** | **214** | **28** |

## Region and date matrices

| Region / tier | Fixtures | Forecasts |
| --- | ---: | ---: |
| Europe tier 1 | 62 | 6 |
| Europe tier 2 | 105 | 16 |
| South America tier 1 | 11 | 0 |
| Japan | 16 | 0 |
| Korea | 10 | 6 |
| China | 10 | 0 |

| Date | Fixtures | Forecasts |
| --- | ---: | ---: |
| 2026-08-15 | 94 | 14 |
| 2026-08-16 | 15 | 13 |
| 2026-08-17 | 1 | 1 |
| 2026-08-18 through 2026-08-20 | 0 | 0 |
| 2026-08-21 | 5 | 0 |
| 2026-08-22 | 99 | 0 |

## Evidence recovery and model route

Five retained league-season batches yielded 404 new canonical final results: Championship 86, Ligue 2 40, Ligue 1 93, Premier League 93, and 2. Bundesliga 92. Research samples increased from 252 to 656 and eligible samples from 133 to 434. Re-running the plan after persistence found zero recoverable results, proving idempotence through canonical high-water state.

The expanded B3 shadow artifact is `59231d2b-7d8d-57b8-9731-5488d4b56575`, with content hash `8048856c4e07f0cadaaeb522a373d4fa561d6b3c8a7fa837d1320236440a5aee`. It covers 8 competitions and 129 teams, remains `SHADOW_ELIGIBLE`, and produced no production prediction, decision, or champion promotion during registration.

## Provider and storage accounting

| Provider | Requests before | Requests after | Unit delta | Cost delta |
| --- | ---: | ---: | ---: | ---: |
| Highlightly | 299 | 299 | 0 | GBP 0.00 |
| Odds-API.io | 31 | 31 | 0 | GBP 0.00 |
| The Odds API | 2 | 2 | 0 | GBP 0.00 |

Neon storage changed from 33,046,528 to 38,797,312 bytes, a 5,750,784-byte increase. This includes append-only canonical results, rebuilt feature snapshots, the shadow artifact, evaluations, and forecast materialization. Eight forecasts were gained at zero provider requests and units, so requests/new forecast and units/new forecast are both zero; the inverse forecasts/provider-unit ratio is undefined.

## Deferred positive-quota candidates

The next theoretical single-request packages by immediate stage-open upper bound were J1 League (7 immediate, 16 horizon), Liga Profesional Argentina (6 immediate, 7 horizon), then Chinese Super League, Pershaya Liga, and Superettan (5 immediate each). These are upper bounds, not guaranteed conversions: actual yield depends on exact returned team history, canonical ingestion, and another governed shadow refit.

No positive-quota package was executed because retained evidence produced the lower-cost gain. Highlightly remained at 26 of 100 daily units, preserving the 20-unit reserve.

## Governance

- Historical provider observation timestamps were preserved; no evidence was backdated.
- Expired transport-cache freshness did not trigger a refetch of immutable completed results.
- Canonical M13.19 verification now applies the existing artifact cutoff to canonical fixture/result creation as well as feature snapshots, preventing later-ingested evidence from altering the frozen cohort.
- The result-recovery command cannot construct a provider adapter and reports zero provider, network, market, AI, and monetary cost.
- Model mathematics, thresholds, market acquisition, production promotion, and manual deployment remained out of scope.
