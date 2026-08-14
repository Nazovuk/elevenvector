# Acquisition Efficiency

Status: M13.19.1 acquisition-efficiency audit
Audit cutoff: 2026-08-14 21:51:25 UTC
Policy changes: `product-refresh-v1.7.0`, `hosted-bootstrap-v1.3.0-free-only`
Execution mode: read-only production database audit and deterministic plan simulation
Live provider calls: 0
Monetary cost: £0.00

## Decision

ElevenVector already has the right architectural primitives for database-first acquisition:
durable canonical rows, immutable snapshots, provider mappings, domain completion states,
date/page checkpoints, response cache, request history and usage ledger. The main confirmed
waste was in the market path: every OddsAPI.io refresh rediscovered events even when every
target fixture already had one unambiguous active `VERIFIED` provider-event mapping.

M13.19.1 fixes that P0. A mapped fixture now goes directly to the batched odds endpoint.
Discovery is retained only when at least one target is unmapped or has ambiguous durable
mapping evidence. The production plan at the audit cutoff changed from two OddsAPI.io requests
(one discovery plus one batch) to one batch; all 10 targets were already safely mapped.

**Highlightly Pro decision: NOT YET PROVEN.** The current Free allowance is under pressure,
but the pressure combines one-time catalogue/schedule population, historical enrichment and an
aggressive schedule-reconciliation cadence. A database-first steady state can fit the protected
80-unit executable envelope on the observed universe. A paid plan should be considered only
after a representative seven-day ledger proves that the optimized cadence cannot preserve
coverage and the 20-unit reserve.

## Evidence at the cutoff

The production database was 32,301,056 bytes. The audit made no database writes and no HTTP
requests. Provider usage before and after the audit was identical:

| Provider | Ledger rows | Network units | Cache-hit rows | Cost |
|---|---:|---:|---:|---:|
| Highlightly | 273 | 181 | 92 | £0.00 |
| OddsAPI.io | 31 | 20 | 8 | £0.00 |
| The Odds API | 2 | 2 | 0 | £0.00 |

Network units by UTC day were 40/61/80 for Highlightly on 12/13/14 August, 0/3/17 for
OddsAPI.io, and 2 month-to-date for The Odds API. At the cutoff, the daily Highlightly ledger
was already at 80 units, exactly the executable allowance after the protected 20-unit reserve.
The read-only product plan therefore correctly returned `BLOCKED_RESERVE`.

Durable evidence was present and internally consistent:

- 30 active verified OddsAPI.io fixture mappings; no duplicate active provider identity and no
  fixture with multiple active verified OddsAPI.io mappings.
- 290 active Highlightly fixture mappings, 113 team mappings, 48 competition-season mappings
  and 42 competition mappings.
- 242 completed result domains, 35 completed team-stat domains, 20 completed player-box
  domains, and 16 complete plus four partial lineup domains.
- The catalogue checkpoint remains `DEFERRED_BY_DEVELOPMENT_QUOTA` at offset 100 of 551.
- Fixture discovery remains complete for six dates and resumable at offset 500 for both
  2026-08-15 (703 total) and 2026-08-16 (510 total). M13.19 checkpoint state was not reset,
  replayed or advanced by this audit.

All response-cache entries had expired by the cutoff. This is not data loss: normalized
canonical rows, mappings, completion states and checkpoints are the durable system of record.
The cache is a short-lived transport optimization, not the reason finished evidence is safe
from refetch.

## Acquisition lifecycle classes

The audit uses four lifecycle classes:

- **A — terminal/immutable:** acquire once after finalization; reacquire only for an explicit
  correction, conflict or versioned repair.
- **B — slowly changing:** refresh on a documented cadence until terminal, then become A.
- **C — append-only/growing:** persist a high-water mark and request only unseen pages, seasons
  or entities.
- **D — volatile:** refresh only while decision-relevant, with time-to-kickoff freshness and
  quota routing.

## Complete network-capable operation inventory

Every HTTP-capable operation is built in `adapters.py` and can execute only through the governed
M2 acquisition service. Product pages and the Vercel shadow cron route are database-only; the
cron reports `providerCalls: 0`.

| Provider / operation | Lifecycle | Batch or page shape | Transport cache | Durable reuse and active caller |
|---|---|---|---|---|
| Highlightly `leagues` | C, then A for a closed season catalogue | `limit`/`offset`, 100 in population flow | 30m | Catalogue page, entry and high-water checkpoint tables; population/bootstrap only |
| Highlightly `matches` by date | B; completed fixture result becomes A | Global date pages, limit 100 | 30m | Fixture date checkpoint, canonical fixture/result and mapping; population, bootstrap, outcome collection |
| Highlightly `matches` by league/season | C for historical discovery | League/date pages | 30m | Canonical result and ingestion-domain state; manual targeted-history/closure paths |
| Highlightly `match_detail` | B/A | One fixture | 30m | No production caller; must remain disabled until a durable consumer is justified |
| Highlightly `lineups` | A after final | One fixture | 30m | Lineup snapshots plus `LINEUP` completion state; legacy rich bootstrap only |
| Highlightly `statistics` | A after final | One fixture | 30m | Team match statistics plus `TEAM_STATS` state; narrow product history and bootstrap |
| Highlightly `box_score` | A after final | One fixture | 30m | Player match statistics plus `PLAYER_BOX` state; legacy rich bootstrap only |
| Highlightly `team_last_five` | C response, but locally derivable | One team | 30m | One historical diagnostic caller; production should derive last-five from canonical results |
| Highlightly `player_summary` | B | One player | 30m | No production caller |
| Highlightly `player_statistics` | C | One player | 30m | No production caller |
| Highlightly `head_to_head` | C response, locally derivable | Team pair | 30m | No production caller; derive from canonical fixtures/results |
| Highlightly `team_statistics` | C response, locally derivable | One team plus from-date | 30m | No production caller; derive from canonical team-match statistics |
| OddsAPI.io `william_hill_event_discovery` | B until a fixture mapping is verified | Date window | 30m | Active verified fixture mapping is now the primary guard; bootstrap/product refresh only for unmapped targets |
| OddsAPI.io `william_hill_moneyline` | D | Up to 10 event IDs | 30m | Immutable quote/market snapshots; decision-value market refresh |
| The Odds API `supported_sports` | B | Whole sports catalogue | 15m | No production caller |
| The Odds API `william_hill_odds` | D | One governed competition | 15m | Verified fixture mapping and immutable snapshots; selective fallback route |
| The Odds API `william_hill_event_odds` | D | One event | 15m | No production caller |

The provider ledger corroborates this inventory. Highlightly network requests comprised 101
`matches`, 35 `statistics`, 20 `lineups`, 20 `box_score`, four `leagues` and one
`team_last_five`. OddsAPI.io had nine event-discovery attempts over only four distinct
fingerprints: six succeeded and three failed. It also had 14 moneyline calls. The repeated
discovery pattern was the confirmed P0, rather than a hypothetical optimization.

## Current refresh simulations

The simulations call `build_product_refresh_plan` only. They read the database and never execute
the plan.

| Simulated time | Fixture work | History | OddsAPI.io targets / mapped | Market requests after fix | Interpretation |
|---|---:|---:|---:|---:|---|
| cutoff | 13 max across 3 dates | 0 | 10 / 10 | 1 | One moneyline batch; discovery eliminated |
| +5 minutes | 13 max across 3 dates | 0 | 10 / 10 | 1 | Identical plan; no five-minute amplification |
| +1 day | 22 max across 4 dates | 0 | 10 / 6 | 2 | One discovery remains justified for four unmapped targets, plus one batch |
| +1 week | 73 max across 8 missing/stale dates | 0 | 0 / 0 | 0 | Counterfactual without intervening refreshes exposes schedule catch-up, not market calls |

The `+1 day` and `+1 week` cases intentionally hold the database frozen. They are stress tests,
not forecasts of a normally operating scheduler. The usage function is based on the database's
current day/month ledger, so future quota fields in these frozen simulations are conservative
and should not be read as future usage predictions.

Outcome collection found 12 prospective candidates on one query date. It planned at most one
Highlightly request, but correctly blocked it because the protected reserve would be breached.
There is no page-render acquisition path and no hidden cron provider path.

## Database-first request model

The required order for every acquisition decision is:

1. Read canonical normalized evidence and terminal/domain state.
2. Read durable provider identity mapping and high-water/date checkpoint.
3. Determine whether the evidence is absent, stale under its lifecycle policy, conflicted, or
   explicitly retryable.
4. Use an unexpired transport cache entry for the exact canonical request fingerprint.
5. Preflight free allowance and protected reserve.
6. Make the smallest batch/page request that can close the identified gap.
7. Append request/usage evidence, normalize and persist; never overwrite snapshots.

Cache expiry alone must never trigger a provider call for Class A or C data. Likewise, a page
view, local forecast, feature build, comparison, decision rerun or prospective capture must not
be interpreted as evidence staleness.

### Enforced invariants

- One unambiguous active `VERIFIED` OddsAPI.io fixture mapping suppresses event discovery and
  authorizes direct batched odds refresh for that same canonical fixture.
- Missing or ambiguous mapping evidence permits at most one event-discovery request per refresh
  plan; it never permits inference from team names alone.
- `COMPLETE` historical domains are not normally reacquired; `PARTIAL` and `UNAVAILABLE` remain
  explicit and only `RETRY_ELIGIBLE` reopens acquisition.
- Final canonical results and immutable quote snapshots are append-only.
- Catalogue and fixture pagination resume from durable offsets. A cache miss cannot rewind a
  checkpoint.
- Missing evidence is never converted to zero and conflicting providers are never averaged.
- Provider calls remain impossible from product reads, deterministic mathematics and shadow
  dispatch.
- Every network attempt and cache hit remains attributable through request history and the usage
  ledger, with £0 free-only routing.

The first two invariants have executable regression coverage at both planning and execution
boundaries.

## Horizon economics

The current seven-day product horizon represents eight London calendar dates (today through
today + 7). The frozen production checkpoint totals were 280, 703, 510, 126, 112, 215, 92 and
262 global matches. At 100 rows per page, a complete initial pass requires exactly 28
Highlightly pages.

No provider endpoint exposes a governed `updated-since` delta in the current adapter contract.
Extending the stored horizon therefore does not reduce later requests: it only acquires more
far-future pages earlier and then exposes them to schedule-change reconciliation.

| Horizon | Calendar dates represented | Initial global pages | Basis | Request-saving result |
|---|---:|---:|---|---|
| 7 days | 8 | 28 | Exact current checkpoint totals | Baseline and recommended |
| 14 days | 15 | about 53 | 28 / 8 = 3.5 pages/date extrapolation | No demonstrated saving |
| 30 days | 31 | about 109 | Same observed 3.5 pages/date extrapolation | No demonstrated saving; larger stale surface |

Keep the seven-day horizon. A 14-day low-frequency schedule preview may be tested only if a
product decision explicitly values it; it is not an acquisition-efficiency optimization.

## Provider budgets after the P0

### Highlightly

The hard daily allowance is 100 with 20 protected, leaving 80 executable units. The observed
initial seven-day schedule costs 28 units. Current one-time rich/history evidence cost 35 stats,
20 lineups and 20 player-box requests, while catalogue completion has five pages remaining after
offset 100 of 551. These costs must be treated as resumable acquisition debt, not repeated daily
load.

The present schedule TTLs (2h today, 6h tomorrow, 24h days 2–3, 72h thereafter) could consume
about 79 requests/day if a continuously invoked worker refreshed every eligible global page at
the observed page counts. There is no production-week evidence that this maximum is necessary.
The recommended steady cadence below reduces that modeled schedule load to about 39/day before
rare retries/outcomes, inside the 80-unit executable envelope.

### OddsAPI.io

The active product funnel targets at most 10 fixtures per run, so a fully mapped refresh costs
one batch rather than discovery plus batch. At two refreshes/day this is 14 units/week and about
61 units/month; at a four-refresh/day stress cadence it is 28/week and about 122/month. New or
unmapped cohorts add at most one discovery request to a run. Both cases are well inside the 500
daily allowance and 100-unit reserve.

### The Odds API

The route costs one unit per selected governed competition, not per fixture. Only two units were
used month-to-date. The existing 500 monthly allowance and 250 reserve remain adequate; changing
to event-specific calls is not justified without evidence that it reduces billed credits or
material response cost.

## Finished acquisition cadence

| Data class | Recommended cadence | Stop/reopen condition |
|---|---|---|
| Season competition catalogue (C→A) | Once per season; resume missing pages; monthly check only during season rollover | Stop at complete high-water plus resolved review queue; reopen on new season/manual conflict |
| Competition, season and team identity (A/C) | On unseen provider entity only | Reopen only on identity conflict or explicit versioned correction |
| Today schedule (B) | Every 6h, plus explicit postponed/status anomaly | Stop at terminal fixture; do not couple to page views |
| Tomorrow schedule (B) | Every 12h | Move into today cadence |
| Days 2–3 schedule (B) | Every 24h | Move into nearer tier |
| Days 4–7 schedule (B) | Every 72h; append the new far-end date once | Move into nearer tier |
| Final result (B→A) | Query only missing prospective/historical finals after plausibility delay; one T+24h reconciliation | Stop on `FINAL`; reopen only for conflict/provisional correction evidence |
| Team stats, final lineup, player box (A) | Once per explicitly selected completed fixture and only for missing domain | Stop on `COMPLETE`; retry only from `RETRY_ELIGIBLE` or versioned repair |
| Last-five, H2H and aggregate team stats (C/local) | Derive from canonical database; no normal provider cadence | Provider call requires a separately approved evidence gap |
| Event mapping (B→A for fixture identity) | Discover only while a selected fixture lacks one verified unambiguous mapping | Stop on verified mapping; reopen on explicit conflict/invalidated mapping |
| Market quotes (D) | FEQ/freshness funnel only; direct mapped batch; increase near kickoff only while decision-relevant | Stop after kickoff or when fixture leaves decision funnel |
| Future lineup/availability (D) | No broad sweep; only near kickoff for an approved actionability gap | Stop at confirmed lineup/kickoff; no historical refetch |
| Prospective outcome (B→A) | Group missing candidates by date; daily after plausibility delay, subject to backoff/reserve | Stop on final or terminal non-final state |

The schedule cadence is a recommendation from the acquisition audit, not a P0 code change. It
should be validated against a week of actual schedule corrections before altering the existing
freshness policy.

## Top ten waste risks

| Rank | Risk | Priority | Disposition |
|---:|---|---|---|
| 1 | Event discovery repeated after durable fixture-event mapping | P0 | Fixed and regression-tested in M13.19.1 |
| 2 | Current 2h/6h global schedule cadence can consume most of the daily free allowance | P1 | Measure corrections for seven days, then adopt the recommended 6h/12h tiers if supported |
| 3 | No semantic negative-cache/backoff beyond short success-empty transport TTL | P1 | Add reasoned expiry by lifecycle; never make absence permanent |
| 4 | Prospective outcome candidates can repeat the same date query daily while no final row appears | P1 | Persist per-fixture/date next-eligible time with bounded backoff |
| 5 | All Highlightly adapter operations use 30m TTL even for effectively immutable evidence | P1 | Safe only because canonical/domain guards exist; require guards for any new caller |
| 6 | Legacy bootstrap schedule suppression relies on recent request history rather than canonical date checkpoints | P1 | Retire or route legacy execution through the population checkpoint planner |
| 7 | Legacy rich bootstrap acquires stats, lineup and box together; partial domain gaps are not independently targeted | P1 | Make missing-domain selection explicit before any further rich bootstrap |
| 8 | Manual targeted-history and coverage-closure paths can repeat league-page discovery after cache expiry | P1 | Require persisted high-water/manual run checkpoint before reactivation |
| 9 | Competition-wide The Odds API fallback can return more payload than a small target set needs | P2 | Keep until billing/payload evidence proves event calls cheaper |
| 10 | Dormant player, H2H and aggregate-team endpoints could bypass local derivation if casually activated | P2 | Keep without production callers; require provider justification and cost regression test |

## Remaining gates

M13.19.1 does not finish the five remaining catalogue pages or the fixture pages beyond offsets
500, because the audit forbids live provider acquisition and today's protected reserve is
already exhausted. It does not change market freshness thresholds, FEQ/BAQ, prediction inputs,
identity semantics, historical observations, quote snapshots, prospective evidence or model
promotion state.

Before purchasing Highlightly Pro, collect one complete week after the mapping-first fix and
report: daily units by operation, schedule corrections per refreshed page, cache-hit ratio,
negative/empty repeat rate, outcome backoff candidates, acquisition debt retired, reserve
breaches and decision-ready fixtures gained per provider unit. A paid plan is justified only if
that evidence shows necessary steady-state work cannot fit 80 units/day without reducing
canonical coverage or decision freshness.
