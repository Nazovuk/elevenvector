# M13.56 Runtime-Bounded Retained-Debt Qualification

## Authority and scope

- Baseline: `2f957b07d417887b3bc4f7fde3104724f243ef48`
- Scope: local source and disposable PostgreSQL only
- Provider calls, retained-page refetches, production writes, and production scheduler runs: `0`
- Migration: none; migration `0023` already provides the required durable cursor and outcomes

## Runtime semantics

The Vercel function allowance is 60 seconds. The scheduler owns 45 seconds and keeps a
2-second internal safety margin, so ordinary scheduler work stops at 43 seconds. Byte and
time refusal are now distinct:

- `APPLICATION_BUDGET_CONTINUATION`: the next estimated request would exceed the existing
  750,000-byte run ceiling, including the finalization reserve.
- `RUNTIME_BUDGET_CONTINUATION`: the scheduler is at its internal time boundary, or fewer
  than 10 seconds remain before a retained-ingestion transaction.

The retained payload and active-registry set are read before the runtime decision. A
transaction starts only with at least 10 seconds of scheduler headroom. Once admitted, the
structurally bounded unit owns the transaction through commit; ordinary scheduler-time
checks cannot interrupt it mid-transaction. Application-byte accounting, database errors,
and the canonical route's 5-second statement timeout and 1-second lock timeout remain
active. Both database timeouts are below the 10-second admission reserve.

Every committed unit atomically contains its canonical writes, immutable row outcomes,
debt counters, cursor, and page receipt/checkpoint when terminal. A rollback advances none
of them. Retained evidence and `source_observed_at` remain unchanged.

## Production-shaped failure reproduction

The disposable fixture contains 100 retained rows with 23 governed and 77 excluded rows.
Its first 63 rows contain the 20 governed rows attempted by the production failure. With
the legacy 20-governed/100-provider-row policy and an explicit 2.2-second governed-row
latency model, the scheduler reaches 44.0 seconds inside the transaction. The runtime yield
rolls the complete transaction back to cursor 0 with zero row outcomes. This reproduces
`TRANSACTIONAL_WORK_UNIT_EXCEEDS_RUNTIME_WINDOW`; it does not reproduce production network
latency or claim latency equivalence.

The binding production profile was 63 retained rows, 347 registry reads, 96 persistence
operations, and 196,665 application bytes before rollback. The disposable reproduction
accounted 376,191 application bytes before rollback, leaving the same conclusion: bytes
were not the limiting gate.

## Candidate governed ceilings

Candidates were isolated with the provider scan ceiling temporarily set to 100. Local
times measure disposable PostgreSQL only. The safety model is `1.0 + 2.15 * governed_rows`
seconds, derived conservatively from the production 43-second boundary crossed by 20
governed rows.

| Governed ceiling | Model seconds | Under 10s | Local max seconds | Max bytes | Max reads | Max writes | Runs/100 rows |
|---:|---:|:---:|---:|---:|---:|---:|---:|
| 1 | 3.15 | yes | 0.030 | 34,892 | 57 | 25 | 23 |
| 2 | 5.30 | yes | 0.054 | 58,199 | 90 | 42 | 12 |
| 3 | 7.45 | yes | 0.075 | 70,498 | 130 | 43 | 8 |
| 5 | 11.75 | no | 0.120 | 100,382 | 210 | 60 | 5 |
| 8 | 18.20 | no | 0.170 | 158,566 | 330 | 99 | 3 |
| 10 | 22.50 | no | 0.213 | 193,280 | 410 | 104 | 3 |

The selected largest robust ceiling is 3 governed rows. The independent provider-row scan
ceiling is 12. This lets cheap exclusions advance in the same transaction without allowing
an unbounded retained-page scan.

The operation profile covers active registry selection, per-row registry membership,
provider fixture mapping, home and away team mappings, competition and season identity,
fixture existence, final-result existence, provenance, canonical fixture/result writes,
immutable row outcomes, debt counters/cursor, and terminal receipt/checkpoint writes.

## Failure injection

| Boundary | Result |
|---|---|
| Before first domain write | Full rollback; cursor and outcomes unchanged |
| Mid-row after domain persistence begins | Full rollback; no partial fixture/provenance state |
| After outcomes, before cursor update | Triggered database failure; outcomes and cursor both rollback |
| Before commit during terminal receipt | Receipt failure; page writes and cursor both rollback |
| After commit | Committed cursor and outcomes survive |
| Scheduler yield before next subchunk | Admission refused; prior cursor remains the resume point |

An idempotent repeat after both pages are terminal adds zero outcomes and zero canonical
fixtures.

## Sep 6 equivalent convergence

The selected 3/12 policy converged 100 rows with 23 governed and 77 excluded rows in nine
automatic-style cycles. All timings are local wall-clock measurements.

| Cycle | Cursor | Governed | Excluded | Bytes | Seconds |
|---:|:---:|---:|---:|---:|---:|
| 1 | 0-12 | 3 | 9 | 76,274 | 0.095 |
| 2 | 12-24 | 3 | 9 | 76,883 | 0.107 |
| 3 | 24-36 | 3 | 9 | 76,884 | 0.100 |
| 4 | 36-48 | 3 | 9 | 76,992 | 0.108 |
| 5 | 48-60 | 2 | 10 | 59,023 | 0.085 |
| 6 | 60-72 | 3 | 9 | 77,045 | 0.090 |
| 7 | 72-84 | 3 | 9 | 77,045 | 0.105 |
| 8 | 84-96 | 3 | 9 | 77,045 | 0.093 |
| 9 | 96-100 | 0 | 4 | 21,129 | 0.019 |

## Sep 7 equivalent convergence

The selected policy converged 100 rows with 27 governed and 73 excluded rows in nine more
automatic-style cycles.

| Cycle | Cursor | Governed | Excluded | Bytes | Seconds |
|---:|:---:|---:|---:|---:|---:|
| 10 | 0-11 | 3 | 8 | 76,138 | 0.081 |
| 11 | 11-22 | 3 | 8 | 76,166 | 0.080 |
| 12 | 22-33 | 3 | 8 | 76,166 | 0.087 |
| 13 | 33-44 | 3 | 8 | 76,272 | 0.080 |
| 14 | 44-55 | 3 | 8 | 76,325 | 0.075 |
| 15 | 55-66 | 3 | 8 | 76,325 | 0.083 |
| 16 | 66-77 | 3 | 8 | 76,325 | 0.079 |
| 17 | 77-88 | 3 | 8 | 76,325 | 0.077 |
| 18 | 88-100 | 3 | 9 | 80,641 | 0.079 |

Both cursors were strictly monotonic, all 200 outcomes were written exactly once, and the
final distribution was 50 canonicalized, 150 excluded, and 0 unresolved. Provider calls
and refetches remained zero. Every cycle gave near discovery, feature/B3, lifecycle, and
far discovery one opportunity, for a maximum opportunity gap of one cycle. The maximum
application transfer was 80,641 bytes, below the unchanged 750,000-byte ceiling.

## Regression map

`test_scheduler_budget.py` proves distinct byte/time refusal, the 10-second pre-transaction
gate, and that the atomic section defers only ordinary scheduler-time yields.
`test_discovery_rollover_database.py` proves the legacy failure, selected-unit commit,
governed and provider ceilings, all six failure boundaries, cursor/outcome atomicity,
excluded-row terminalization, both 100-row convergences, zero refetch, monotonic automatic-
style progress, zero-progress loop elimination, four-queue fairness, the 750 KB limit,
observation-time preservation, and duplicate suppression.
