# M13.68 retained-debt service capacity qualification

## Scope and authority

- Baseline: `2be8f9d37823500d123a9d0e37af200c4c90bde9`
- Scope: local source and fresh disposable PostgreSQL 17 only
- Production writes, scheduler runs, provider calls, pushes and deployments: `0`
- Migration: none

## Root cause

The scheduler admitted `debt` once and called `ingest_next_discovery_debt()` once. That
function intentionally commits one M13.56 atomic subchunk: at most 12 provider rows and at
most three governed rows. A second safe subchunk therefore required another scheduler run.
The atomic unit was sound, but the phase orchestration limited service below the observed
bounded 100-row discovery arrival.

## Bounded service contract

Scheduler policy `football-scheduler-v1.4.0` keeps the existing oldest-first debt selector
and atomic transaction unchanged. One admitted phase may commit several atomic subchunks
for the same oldest page. The phase stops on the first of:

- no runnable normal debt;
- terminal or quarantined current debt;
- application admission refusal;
- less than the existing 10-second atomic headroom, plus 10 seconds when a downstream
  phase is owed service;
- the next owed phase's application reserve would be consumed;
- 100 provider rows serviced in the phase;
- 12 atomic subchunks attempted;
- a governed defer/failure result.

Before every additional subchunk the scheduler reserves 100,000 application bytes. This is
the existing 300,000-byte debt-phase estimate divided across the maximum three governed rows
in an atomic unit, and exceeds the prior disposable maximum of 80,641 bytes per selected
subchunk. The accounting primitive still reserves 32,000 bytes for finalization. If an owed
phase follows, its existing phase estimate is reserved as well.

The phase does not rotate within a page. Terminalization ends the phase, so the next
oldest page receives the next debt opportunity. This preserves deterministic FIFO and avoids
letting one phase consume multiple debt-page opportunities.

## Disposable PostgreSQL 17 evidence

All 25 migrations were applied to a fresh PostgreSQL 17 cluster. Two production-shaped
100-row retained pages completed in one admitted phase each:

| Page | Atomic chunks | Governed | Excluded | Application bytes | Provider calls |
|---|---:|---:|---:|---:|---:|
| 1 | 9 | 23 | 77 | 547,422 | 0 |
| 2 | 9 | 27 | 73 | 611,547 | 0 |

Every chunk remained within 12 provider rows and three governed rows. Both exact retained
response versions and their original observation timestamps remained authoritative. The
repeat plan wrote zero row outcomes.

A 12-cycle production-cost simulation admitted continuous 100-row far-discovery arrivals
with near, feature/B3, lifecycle and persistent fairness work. Backlog followed
`100,0,100,0,100,0,100,0,100,0,100,0,100`: stable and bounded rather than growing. Each
competing phase received service on cycles `2,4,6,8,10,12`, within the five-cycle maximum.

Runtime injection committed multiple chunks, yielded before the next unsafe transaction,
and resumed at the exact durable cursor in a reconstructed budget context. A near-limit
test refused the next chunk while preserving the owed lifecycle reserve and the last
committed cursor. Existing failure-injection, process-restart, concurrency/claim,
immutable-version, orphan-quarantine and rollback tests remained green. The Sep 7 orphan
state and exact response hash policy were unchanged.

## Preserved limits

The 750,000-byte hard limit, 45/43/40-second runtime boundaries, 10-second debt transaction
headroom, 5-second statement timeout, 1-second lock timeout, five-cycle fairness limit,
32 KB finalization reserve, four-call global provider ceiling and 20-unit Highlightly
reserve are unchanged. The change performs no retained-debt provider request and adds no
query or schema migration.
