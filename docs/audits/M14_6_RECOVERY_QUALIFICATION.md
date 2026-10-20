# M14.6 retained statistics recovery qualification

M14_6_RECOVERY_IMPLEMENTATION = PASS

Starting authority: HEAD, origin/main and direct remote main matched
`ffba7fb7406dcf68596e7d7c9cb7b6b1f8a4aa41`; canonical alias was READY on
`dpl_HiYfQW5U9X99nVbcuHdHEkGm3FmA`. Tracked starting worktree clean.
Pre-existing `.agents/`, `skills-lock.json` and three protected audit scripts
were excluded from all changes. No Production recovery was authorized or executed.

## Executor and provenance

`statistics_recovery.recover_fixture` accepts one repository-allowlisted fixture
per operation. The canonical manifest is SHA256-pinned. Exact original
INVALID_SCHEMA attempt, terminal work count, provider match ID, request fingerprint,
retained response hash/timestamp and verified team orientation are required.
The current strict 64/team validator and unchanged normalizer are reused. No
acquisition service, provider adapter, HTTP transport, scheduler or downstream
materializer is constructed or invoked. Hosted execution is explicitly blocked.
The legacy broad recovery command remains unchanged and is not used.

Migration 0036 adds a dedicated immutable receipt table. Provider attempt numbering
and retry accounting are not overloaded with recovery events. This avoids changing
original attempts or resetting terminal markers. Each receipt links the original
attempt, exact retained response, executor version, stable recovery SHA256 identity,
all inserted observation UUIDs, row count, outcome and recovery/publication clocks.
Existing canonical content-hash identities remain unchanged; observation UUIDs are
created once and verified on repeat. Receipt UPDATE and DELETE are rejected.

Migration SHA256:
`ae7ebcef901515327401ba99a545dd050c3fbdcc5a73c4a082cff8008137d4ac`.
Applied only to disposable PostgreSQL 17; no Production migration.

## Atomic availability and concurrency

One fixture transaction contains statistics, observation markers, availability,
ingestion-state upsert and receipt. Any validation, SQL, byte/runtime or receipt
failure rolls back all of that fixture. Availability uses a fresh database clock
after ingestion inside this atomic publication transaction, later than the exact
previously committed retained acquisition. No kickoff+8h or original retained time
is used as publication time. This is an atomic recovery publication path; it does
not call the forward scheduler's separate post-commit publisher. Earlier cutoffs
exclude the new observations, and existing availability is never rewritten.

Fixture-level transaction advisory lock plus terminal work row NOWAIT locking
serializes competing recoveries. No global scheduler lock is acquired. Canonical
statistics acquisition excludes TERMINAL work, so recovery and live scheduling
have disjoint fixture admission. Tests hold the real scheduler lock in another
session while recovery succeeds and verify the terminal selector exclusion.
The shared budget cursor now avoids probing the volatile transaction-lock call
twice. This one-line accounting change does not alter resource limits or policies.

Seven genuine exact retained responses were replayed without modification:

| Fixture | Entries/team | Canonical rows | Receipt |
|---|---:|---:|---:|
| Rizespor–Fenerbahce | 40/40 | 80 | 1 |
| Inter–Parma | 39/39 | 78 | 1 |
| Rosenborg–Sandefjord | 38/38 | 76 | 1 |
| Śląsk Wrocław–Lech Poznan | 38/38 | 76 | 1 |
| Mjällby–Degerfors | 38/38 | 76 | 1 |
| Vicenza–Pisa | 38/38 | 76 | 1 |
| Lille–Le Havre | 39/39 | 78 | 1 |

Total: 540 canonical rows, 14 exact team groups, 540 availability records, 7 immutable
receipts. Repeat: 0 inserted rows and identical receipt/availability identities.
All original terminal attempts/work markers unchanged. Provider requests: 0.
Genuine retained payloads remain ephemeral outside Git; the opt-in qualification
uses ELEVENVECTOR_RECOVERY_REPLAY_PATH. Exact canonical result context for these
seven fixtures was obtained with one bounded projected read-only Production query.
It is used only as disposable feature context; no result or payload was invented.

Den Bosch is not allowlisted; calling this executor for it fails closed. Its last
read-only state was RETRY/INTERRUPTED with 48 canonical/0 published rows, exact
retained evidence and natural continuation after 2026-10-20T09:23:04.280428Z.
No manual completion/reset or new observation monitor was performed.

## Cutoff and FEQ result

Recovered observations are absent before the new availability cutoff and present
after it. The genuine result plus recovered statistics enters the future target's
process feature history with `sample_count=1`. Existing minimum effective sample
requirements correctly keep the process features unavailable and TeamProcess FEQ
at 0 for this one-match-per-team cohort. This proves cutoff-safe ingestion into the
feature/FEQ path, not an immediate numerical FEQ uplift or FEQ>=70. No sample
threshold, B3 scope or model policy changed. An earlier feature snapshot remains
hash-identical; no historical prediction, market or decision is rebuilt. Champion
assignments remain empty in qualification.

## Capacity (local measurements, not hosted guarantees)

- Batch: 1 fixture, 76–80 rows; hard publication bound 128.
- All seven transaction durations combined: 1.185244 seconds.
- Slowest transaction: 0.176494 seconds.
- Maximum complete SQL application bytes per operation: 245,736.
- Peak traced Python allocations during seven-fixture replay: 280,482 bytes.
- Focused pytest process peak RSS:67,010,560 bytes (includes pytest and all 16 tests).
- Focused process wall clock: 9.01 seconds; 16 tests passed in 8.73 seconds.
- Existing limits remain 45 seconds/750,000 bytes per operation; provider calls 0;
  Highlightly reserve floor 20 and scheduler four-call limit unchanged.

The byte measurement includes SQL text, serialized parameters, sizing probes and
libpq result bytes via SchedulerCursor, not merely the4KB retained payload.
Operations must not be combined into an unbudgeted multi-fixture scheduler run.

## Validation

Focused 16 tests PASS: seven real responses, possession/numeric/hash validation,
immutable receipts, duplicate replay, invalid allowlist/corrupted JSON, unsafe
mapping/terminal state, existing evidence conflict, resource refusal, hosted and
Den Bosch exclusion; injected failures after canonical ingestion, mid-publication
and receipt insertion; real backend termination, reconnect and idempotent restart;
fixture-lock contention and scheduler-lock coexistence; temporal feature/FEQ path.

Full PostgreSQL 17 suite: 881 passed, 10 existing opt-in capture skips, 0 failures.
The skips are 9 pre-existing retained-cardinality capture cases without their old
complete export and 1 pre-existing result-repair capture case. All 16 new recovery
cases ran with genuine retained evidence; no new qualification test was skipped.

`make verify`, lint/format and TypeScript typecheck passed. Next.js Production build
passed. Final staged secret guard and diff checks are recorded before local commit.
The first cluster used SQL_ASCII templates; it was discarded and reinitialized
UTF8. A root-directory test invocation was discarded because an established test
requires cwd=python. Final qualification uses a fresh migrated UTF8 PostgreSQL 17
database and the canonical python working directory. No tests were weakened.

## Execution boundary

Proposed exact execution manifest:
`docs/audits/M14_6_RECOVERY_EXECUTION_MANIFEST.json`.
It contains exact response/request/original-attempt identities, expected rows,
stable receipt identities, transaction/rollback/concurrency conditions and the
complete expected mutation list. execution_authorized=false; hosted entry point
remains blocked pending separate explicit activation authority and qualification.

Production recovery authorized=NO; Production mutations=0; manual Production
provider/scheduler calls=0; QStash/secrets/research/model changes=0; push/deploy=NO.
Protected scripts retain their original SHA256 fingerprints. External incremental
cost=$0/GBP0. Local-only commit is created after all mandatory checks pass.
