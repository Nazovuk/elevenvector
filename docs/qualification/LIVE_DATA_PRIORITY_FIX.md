# Live data retained-debt priority qualification

## Operational defect

Retained discovery debt was selected only by `source_observed_at`, `query_date`, and
`page_offset`. With the production-shaped 18–24 September backlog, the current 21
September page therefore waited behind three older pages even though its immutable
Highlightly response was already retained and contained seven governed fixtures.

## Selection contract

The retained-debt phase now selects one page for the entire admitted phase:

1. If D0 debt is pending and the preceding completed debt opportunity was not D0,
   select the oldest D0 page.
2. If D0 and historical debt are both pending and the preceding completed debt
   opportunity was D0, select historical FIFO debt.
3. If D0 is absent, preserve the original global FIFO order.

This is a two-state deterministic alternation derived from existing immutable scheduler
run evidence. It adds no schema and writes no scheduling state. A newly pending D0 page
waits at most two admitted debt-service opportunities; when the preceding opportunity was
not D0 it is selected immediately. While both classes remain pending, historical FIFO debt
receives at least every second admitted debt-service opportunity.

The governed scheduler policy version is `football-scheduler-v1.7.0`.

The selected class is pinned for all atomic subchunks in the phase. The existing
three-governed-row / twelve-provider-row atomic unit, cursor transaction, immutable response
version, page terminalization, orphan quarantine, 100-row phase ceiling, runtime guards,
application accounting, provider-call prohibition, and cross-phase fairness policy are
unchanged.

## Production-shaped disposable evidence

A fresh PostgreSQL 17 database was seeded with seven retained pages equivalent to the
production backlog: D-3 at cursor 59/100 with 10 canonicalized rows, D-2 and D-1 pending,
D0 at 0/100 with seven governed rows, and D+1 through D+3 pending. The first admitted debt
phase selected D0, terminalized its retained page with zero provider calls, inserted seven
canonical fixtures, and made all seven visible through the current governed-horizon read
predicate. The following debt opportunity returned to the D-3 cursor and terminalized the
remaining historical rows.

A continuous-arrival rehearsal inserted further D0 pages while two historical pages were
pending. Selection was `CURRENT → HISTORICAL → CURRENT → HISTORICAL → CURRENT`; every page
terminalized, the pending count reached zero, and no provider request occurred.

The exact Sep7 `ORPHANED_RETAINED_PAYLOAD / EXACT_RESPONSE_VERSION_MISSING` behavior remains
unchanged. Existing cursor/restart, rollback injection, application-budget, runtime admission,
cross-phase fairness, decision-phase, and full disposable database tests cover the unchanged
mechanics.

## Release properties

- Migration: none.
- Production data repair: none.
- Provider refetch: none.
- Scheduler cadence and phase ordering: unchanged.
- Model fitting, calibration, champion policy, QStash credentials, and billing: unchanged.
