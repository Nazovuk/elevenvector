# Market phase admission repair — local only

Production source examined: `c7419693dc43bfb0b66a69e13b69f28a53448bc4`.
Evidence capture: 2026-10-09 09:08:24 UTC, bounded read-only PostgreSQL transaction.
Evidence directory: `/private/tmp/ev-market-admission-repair`.

## Forensic findings

Named natural runs:

- `06d9ecd2-de30-4289-b469-730c5728e67b`, 2026-10-08 22:23 UTC.
- `505a6388-7a0d-483e-aad6-b8b45bcb7a17`, 2026-10-08 23:23 UTC.

Both receipts have `resumed_from.phases` and `continuation.phases` equal to
`[decision, features]`. Both have empty fairness admissions, deferrals, owed-before
and owed-after. Market was omitted, not selected/admitted/resource-deferred.
The immediately preceding 21:23 run persisted the same continuation.
Current persisted service-debt table has no rows.

Market `wait_cycles` before and after both runs is **not tracked / no debt row**,
not a measured zero-cycle wait. The physical missed opportunities are two.
The advertised seven-phase fairness bound applies to recorded resource debt;
it does not enroll absent phases or enforce a wall-clock deadline. No finite
market opportunity bound existed for this queue. This is proven by the
continuation state machine and reproduced with ongoing backlogs, not inferred
from only two absent market executions.

Market phase estimate is 180,000 application bytes. Network phase runtime
headroom is 13 seconds (3 connect + 7 read + 5 network-finalization allowance
minus the existing 2-second runtime safety margin). Each actual request retains
its additional byte, timeout and quota checks.

There was no market consideration point, so there is no exact market-time
available-budget receipt. Recorded final usage is 680,369 and 565,785 bytes;
nominal unspent bytes are 69,631 and 184,215; after the unchanged 32,000-byte
finalization reserve, 37,631 and 152,215 remain. These are final-receipt
reconstructions, not measurements at an unexecuted market admission.
Features consumed 608,484 / 489,984 phase bytes. No market reservation existed
to consume. The execution times were 8.578077 / 12.185998 seconds, comfortably
below 45 seconds; no precise monotonic market runtime snapshot exists.

Nancy–Guingamp, fixture `395b7a1f-d71c-45c1-94f2-3de791bd2ba1`, remains
SCHEDULED, governed, market/model eligible, inside 48 hours, with compatible B3
Shadow prediction and valid prospective observation. Kickoff is 2026-10-09
18:00 UTC (19:00 London). At capture it had no market attempt, snapshot, William
Hill evidence or mapping. Its PASS_MARKET decision says MARKET_INCOMPLETE.

Market requires the existing governed supported competition, future/48h window,
B3 challenger prediction, no same-day attempt and non-fresh market evidence.
It does not require a decision snapshot or a market/provider mapping beforehand.
No unnecessary admission dependency was found. The defect is orchestration:
unfinished phase continuation was treated as the entire live opportunity set.

## Minimal repair

Restore an omitted market opportunity on resumed queues, including legacy
continuations. Preserve the original resumed queue in the audit receipt.
The existing bounded market selector is shared between scheduler admission and
acquisition (unchanged SQL, 24 candidates, at most two selected fixtures).
No-due work returns NO_DUE_MARKET without reserving provider work or creating
phantom resource debt when the bounded probe fits. Serviceable work retains the
180,000-byte / 13-second checks. A resource refusal creates the existing durable
FIFO market debt; the next resource-eligible run prioritizes it. If a selector
probe itself cannot fit, the inability to inspect is retained as resource debt,
not asserted to be proof of serviceable work.

Execution version: football-scheduler-v1.13.0-market-admission. Eligibility,
feature, model, quality, actionability, quota and immutable evidence policies
are unchanged; no schema migration.

The repaired single-market/backlog reproduction uses 180 window fixtures and
310 retained weekly fixtures, real dense feature inputs, real inference,
Shadow/prospective persistence and real 16-fixture decision batches. The weekly
bulletin is COMPLETE. Quotes/events are in-memory fake transport responses;
there are zero external requests. The pre-repair sequence repeatedly progressed
features/decisions without ever entering market. Repaired run 1 creates market
resource debt after feature work; run 2 services market first and still progresses
features and decisions. Existing FIFO bound remains seven resource-eligible
phase opportunities in the general case, conditional on required runtime,
application bytes and provider quota. No promise is made while those resources
remain unavailable. Single pending market is serviced on the next such run.

Observed first-feature services were 8 then 5; both runs attempted 16 decision
fixtures and inserted 48 decision snapshots. Application usage was 690,462 then
646,774 bytes. Market debt started with wait_cycles=0 and was cleared by run 2.
The valid-quote case persisted one William Hill snapshot; the no-quote case
persisted none. Repeating either case made no additional fake provider requests
and did not duplicate snapshots. The four-call, 750,000-byte, 45-second limits
and minimum 20-call daily Highlightly reserve remain unchanged.

## Verification and limitations

Tests cover dense ongoing backlogs; no serviceable market; real low-byte and
low-runtime admission refusal; provider reserve exhaustion; no quote; valid
William Hill quote with fair probability simplex; same-day idempotency; and a
real subprocess exit after persisted admission intent, then restart from durable
debt. Existing provider reserve exhaustion remains fail-closed (FAILED before
sending any request); this patch does not change provider policy.

The complete PostgreSQL suite has one existing failure:
`test_two_canonical_runs_progress_discovery_features_and_lifecycle`.
An unchanged-source c741 comparison reproduces the identical failure: the weekly
acquisition fixture consumes four calls and lifecycle tries another, causing the
existing FOOTBALL_NETWORK_BUDGET_EXHAUSTED hard stop. This is independent of market
admission; the existing test mocks market as NO_DUE_MARKET. No unrelated runtime
or quota repair is included. Therefore full local release qualification cannot
be called PASS while that required suite remains red.

Focused repair tests: 8 passed. Complete PostgreSQL suite on a fresh disposable
database: 210 passed, 1 skipped, 1 failed (the baseline lifecycle failure above).
An intermediate rerun on reused database data had six additional contamination
failures; the fresh-database rerun removed them. `make verify`: PASS, including
527 non-database tests. Standalone typecheck, production build, formatting,
repository sanity, secret guard and `git diff --check`: PASS.

Local commit identity is recorded in the final response. No push, deployment, Production mutation, manual
scheduler/provider call, QStash operation, model/research work or protected-script
change. External cost is $0 / £0.
