# M13.54 rollover-safe discovery qualification

## Defect and semantics

`build_fixture_population_plan()` selects checkpoints only inside the current London D0-D7
window. `adopt_retained_fixture_checkpoints()` applies the same date filter. A retained page
without an ingestion receipt therefore stopped being selectable as soon as its date left that
window. The existing model distinguished cache retention from the immutable page receipt, but
had no durable page-level `INGESTION_PENDING` state or transactional row cursor.

Fetch completion is ownership of exact retained provider evidence. Ingestion completion requires
every page row to have a terminal canonicalized, excluded or unresolved outcome plus the immutable
page receipt. Date rollover changes planning priority only; it never completes or discards debt.

## State and priority policy

The page path is `FETCHED/RETAINED -> PENDING -> TERMINAL`. While pending, a deterministic row
cursor advances only in the same transaction as immutable row outcomes. A terminal page may
contain `CANONICALIZED`, `EXCLUDED` and explicit `UNRESOLVED` outcomes. No current transition uses
`SUPERSEDED`; authoritative retained evidence remains immutable.

Scheduler v1.2 orders work as retained debt, D0/D+1 discovery, due feature/B3 materialization,
recent lifecycle, then farther D2-D7 discovery. Older exact provenance remains bounded inside the
lifecycle phase. A pending backlog is offered one chunk first on every cycle, while feature,
lifecycle and horizon queues retain one bounded opportunity in that cycle.

## Chunk and budget proof

A chunk contains at most 20 governed rows and includes intervening non-governed rows up to the
100-row page bound. This bounds expensive identity persistence while cheaply terminalizing
excluded rows. The disposable two-page simulation used 200 provider rows: 49 safely canonicalized,
150 excluded and one intentionally malformed row recorded as unresolved. Its two automatic debt
cycles consumed 384,610 and 140,162 application bytes. The idempotent no-work repeat consumed
6,823 bytes. No run exceeded 750,000 bytes and no provider transport was called.

The retained empty-page horizon simulation progressed complete checkpoints from 0 to 8 in nine
cycles with bytes `[32604, 33908, 46566, 48096, 43383, 31765, 30731, 29697, 27329]`.
Feature and lifecycle phases received an opportunity in every cycle. Rollover debt remained
eligible outside the planner horizon, checkpoint counts advanced monotonically, and exact repeats
created no duplicate outcome, receipt, fixture or result writes.

## Production handoff

Production reconciliation is frozen in
`docs/qualification/m13_54/production-reconciliation-manifest.json`. It seeds only the two exact
legacy retained pages into the generic debt table after all preconditions match. Normal genuine
scheduled execution consumes them without provider refetch. Production mutation and deployment
remain outside this qualification.
