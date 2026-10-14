# M14.2 bounded process statistics qualification

Status: `M14_2_STATISTICS_SCHEDULER = PASS`. LOCAL ONLY.
Starting authority: `ee201fb016d4abb0cb12c60dde6272850aabb4cd`.
HEAD, origin/main and direct remote main matched; Vercel was READY at the same SHA
(`dpl_JEAQfvSo49aiGFChECdfLBupEsQp`). No release action was performed.

## Change and governance

The existing statistics path belonged to product refresh rather than the canonical
hourly scheduler. Its legacy first-observation availability used kickoff + eight
hours, which cannot describe late forward acquisition. The new statistics phase
reuses HighlightlyAdapter, AcquisitionService/PostgresAcquisitionStore,
normalize_highlightly_statistics, HistoricalIngestionService and existing feature
aggregation. No normalization, FEQ/BAQ threshold, forecast window, certified team
scope, research, champion or decision policy was changed.

Migration: `0035_m14_2_process_statistics.sql`.
SHA256: `f23e0301bdb335c7faaa922d6ce48d6e6a489ba764c9d8ccd1c3c12f64c66542`.
Canonical runner application, checksum verification and repeat application were
qualified on disposable PostgreSQL 17.11. No Production migration was applied.

## Forward boundary and immutable availability

Migration-controlled activation uses the database clock under a fixture-table
lock. It captures pre-activation COMPLETED fixture IDs and adds work only on real
completion transitions. Existing unfinished fixtures can qualify; newly imported
historical fixtures with pre-boundary kickoff do not. No historical completed
backlog is scanned into acquisition work. Completed work remains idempotent even
if a fixture is reopened. All qualification time adjustments belong to synthetic
disposable fixtures, never Production.

New observations commit canonical statistics and their immutable marker first.
A separate publication records a measured post-commit database timestamp, which
can conservatively lag the original commit. Both feature readers exclude marked
rows until immutable availability is published. Availability never uses kickoff
+ eight hours for this path. Legacy rows and availability remain unchanged.
Cutoffs before acquisition/publication retain their old hash; later NEW snapshots
expose TeamProcess and recalculate FEQ. Improved FEQ is not an actionable decision.

## Admission, failures and recovery

- At most three work units/run; at most four total provider calls/run.
- 60 statistics calls/day sub-cap within the existing 100/day Highlightly budget
  and protected reserve of 20. No quota is preallocated to statistics.
- 420,000-byte conservative per-unit preflight; 750,000 total application bytes
  including SQL, result framing, retention, raw and decoded entity allocations.
- Raw and decoded statistics entities each capped at 16,384 bytes. Historical
  M14.1 retained JSON sizes were 1,029–4,097 bytes; those are not wire/latency proof.
- Two team rows, at most 32 statistic entries/team; required numeric coverage is
  shots_on_target, possession and key_passes for both canonical teams. False/True
  is invalid numeric schema; missing/NA stays unavailable. Team mapping reads
  use a 129-row overflow sentinel, never silent truncation.
- Existing 3s connect / 7s read allowance, 13s pre-unit runtime admission and the
  unchanged 45s execution budget. Production latency remains unmeasured;
  resource refusal preserves continuation rather than increasing limits.
- Complete work is closed. Partial, empty, 404 and transient failures retry after
  six elapsed UTC hours, at most three logical attempts. Invalid schema and
  terminal provider failures close without false completion. HTTP 404 is the
  specific exception to shared non-2xx stop-loss; other errors stop later network
  work. DST does not shorten cooldown.
- Intent commits before acquisition. Exact immutable response versions recover
  expired/missing cache pointers and repeated crashes without another acquisition.
  Provisional response references survive canonicalization/publication failure.
- An uncertain intent consumes one conservative quota unit until a matching HTTP
  audit exists. Its possible-send interval is counted across UTC midnight. The
  current reserved intent is excluded from its own pre-send guard, allowing the
  final safe unit without double reservation. Unknown actual charges stay NULL.

Persistent FIFO phase debt includes statistics. Maximum eligible phase wait is
now eight opportunities, conditional on resource/quota admission. Active
statistics work keeps other canonical phases in resumed queues. A zero-execution
feature-local resource refusal now preserves feature debt; it is not serviced by
an empty return. Empty statistics work does not require a network reservation.

## Production-shaped local capacity

The executable workload contains 104 newly completed fixtures, one real lifecycle
obligation, a dense 310-future-fixture feature/decision universe, a market-serviceable
fixture, retained history and a COMPLETE weekly bulletin. Provider replies are
synthetic local transports, not genuine Production deliveries.

| Metric | Result |
| --- | --- |
| Runs | 8 |
| First statistics service | cycle 2 |
| Statistics provider attempts/run | [0, 1, 3, 0, 3, 0, 3, 0] |
| Complete statistics observations | 10 fixtures / 60 canonical rows |
| First feature services/run | [6, 3, 0, 7, 0, 7, 0, 7] |
| Decision fixture attempts/run | [16, None, 16, None, 16, None, 16, None] |
| Peak application bytes | 711,136 |
| Peak provider calls/run | 4 |
| Peak local mocked-transport runtime | 0.184450s |
| Minimum local runtime headroom | 44.815550s |
| Minimum protected quota reserve | 87 |

Lifecycle FINAL persistence, William Hill snapshot persistence, sustained feature
progress, 16-fixture decision batches and COMPLETE bulletin/discovery inactivity
were asserted. The metadata and quota refusals are counted; no provider body was
fabricated for Production.

Capacity ceiling is min(3 × 168, 60 × 7) = 420 statistics requests/week before
other resource constraints. This eight-run saturated startup window completed
10/8 = 1.25 fixtures/run: 210/week if extrapolated, not a Production SLA. The prior
M14.1 observed 133 forward completions/week would fit a single-attempt workload.
Retry mix and live transport latency are unmeasured. CAPACITY_INSUFFICIENT applies
if actual statistics demand exceeds 420 requests/week or the achievable admitted
cadence; three attempts for 210 completions would require 630 requests/week and
cannot fit. No unconditional retry-heavy capacity claim or limit increase is made.

## Executable proof and scope

Tests cover no work; missing/unverified/invalid/zero identity; partial/empty/404;
malformed JSON/schema; transport and terminal failure; raw/decoded bounds;
quota/application/runtime/call refusal; uncertain sent intent and midnight;
crash/restart including missing cache pointer; duplicate work; cooldown/limit;
activation/existing-history preservation; unpublished and late cutoff safety;
new FEQ snapshots; overlapping scheduler exclusion; phase fairness and sustained
feature/market/decision/lifecycle progress. Existing full-suite regressions cover
Shadow/prospective evidence, gzip, owner identity, Watchlist, BAQ and QStash auth.

Final verification: clean PostgreSQL 17.11 complete suite **841 passed, 1
established intentional skip**. The skipped exact retained Production capture is
local-only; its synthetic CI regression runs. `make verify` passed (554 default
unit tests), Ruff lint/format passed, TypeScript typecheck passed, Next production
build passed, `git diff --check` passed and secret guard passed.

Changed files:
- db/migrations/0035_m14_2_process_statistics.sql
- python/src/elevenvector_quantitative/process_statistics.py
- python/src/elevenvector_quantitative/football_scheduler.py
- python/src/elevenvector_quantitative/scheduler_budget.py
- python/src/elevenvector_quantitative/ingestion.py
- python/src/elevenvector_quantitative/features.py
- python/src/elevenvector_quantitative/operational_features.py
- python/tests/test_process_statistics_database.py
- python/tests/test_football_scheduler.py
- python/tests/test_scheduler_budget_database.py
- python/tests/test_scheduler_fairness_database.py
- docs/M14_2_PROCESS_STATISTICS_QUALIFICATION.md

Evidence logs are local under `/private/tmp/ev-m14-2-*.log`; executable tests and
this report travel in the one local commit. There is no Production acceptance or
activation claim. Separate Production migration/deployment authorization is required.

Push/deploy/Production mutations/manual Production provider or scheduler calls /
QStash/secret/model/research changes: 0. Protected audit scripts and existing
untracked skill exceptions are untouched. External incremental cost: $0 / £0.
