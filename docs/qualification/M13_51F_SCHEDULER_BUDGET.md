# M13.51F scheduler budget repair

Policy: `football-scheduler-v1.1.0`. Application ceiling remains **750,000 bytes**;
provider caps remain four per run, two discovery/two lifecycle, with a 20-unit reserve.
Hourly scheduling remains opt-in and disabled. No migration or secret change.

## Cause and measurement contract

The previous connection counted `json.dumps((query,params), default=str)` at execute
and JSON-serialized fetched rows at fetch time. Repeated closed-component feature
loads sent the same historical component for every target. This is bounded M4
operational replay, not a whole-research export, but a row bound per fixture was
not a bound on aggregate run transfer. Features were followed by a redundant
readiness persistence call: `FeatureEngine.persist` already persists readiness in
its transaction. The next fixture could cross 750k after transferring its rows;
the resulting 503 hid earlier legitimate committed work from the success path.

The old counter also truncated `Jsonb` through its string representation, excluded
initial authority and final audit work, and counted Python JSON field names that
are not repeated in PostgreSQL DataRow payloads. The production E receipt contains
only the total **799,353**, not a per-query ledger. An exact retrospective phase
allocation is unavailable; do not invent it from a synthetic replay.

The repaired meter counts SQL UTF-8 plus complete JSON-serialized parameter values
as a conservative request estimate. It measures libpq result-column payload bytes
plus DataRow framing once at execute, including rows the caller never fetches.
Fetch/fetchall do not charge again. JSONB content is never truncated. Size probes,
failed SQL requests, normal writes, authority and finalization are counted.
Local component/statistics cache hits transfer zero bytes; original cache-fill reads
remain counted. This is an application measure, not a TLS/Neon billing meter;
connection setup, protocol metadata and transaction-control framing are not included.
Provider HTTP traffic remains separately quota-governed.

Read preflight returns only two scalar size/count values for the original bounded
projection. It reserves a conservative payload estimate before downloading it.
The probe adds database work and request bytes (both included), in exchange for
refusing oversized payloads before transfer. Unexpected response growth between
probe and execution remains an invariant failure, not ordinary partial success.
No claim of a universal wire-byte cap under arbitrary concurrent schema/data changes
is made. A fixture/component too large for a fresh run is not truncated to fit.

## Resumption and integrity

- Reuse only a fully closed opponent component containing both target teams and
  the complete target competition, at the exact same cutoff. Statistics share the
  same cutoff and exact fixture-ID set. The cache is local to one materialization
  invocation; no persistent feature/history cache is introduced.
- Retain exact identity, result supersession/conflict, finite component bounds,
  mathematical feature construction, artifact validation and timestamp checks.
- Preflight each phase and fixture chunk, reserving 32,000 of the existing 750,000
  bytes for durable finalization. Before provider transport, reserve retention work.
- Refusal before a chunk is `PARTIAL` with `result=PARTIAL_FORWARD_PROGRESS` (HTTP
  200). A transaction interrupted by a preflight refusal rolls back only that
  uncommitted fixture. Already committed fixtures and predictions remain unchanged.
- Store the remaining ordered phase queue in existing `football_scheduler_runs.detail`.
  Store intent before work and update it after work. Discovery/lifecycle retain their
  canonical page checkpoints. Features select remaining eligible work using durable
  materialization attempts; the optional fixture marker documents the next item.
- A new connection resumes the recorded queue. Legacy failed near/features receipts
  retain the original lifecycle-first fairness rule. Actual invariant failures remain
  FAILED/503. Ordinary resource deferrals do not install a six-hour retry penalty;
  the legacy `EVIDENCE_READ_BUDGET_EXCEEDED` attempt is immediately eligible if its
  fixture remains prospectively due. Existing successful attempts remain suppressed.

## Executable qualification

`python/tests/test_scheduler_budget_database.py` creates and drops a separate local
PostgreSQL database per test. It uses 320 immutable synthetic results, 32 teams, 24
prospectively due fixtures, a full 100-row discovery page, and an exact stale fixture.
Its starting state reproduces four features, two predictions/prospective rows, a
failed fifth budget attempt, a FAILED/features receipt, and discovery offset 300.
All acquisition transport is synthetic and local. No production evidence is refitted.

One test compares eight uncached versus cached inputs using the **same** repaired
meter, so differences in the old counter cannot manufacture the reduction. Snapshot
objects are exactly equal. Another runs the real discovery, feature/B3 and lifecycle
code through multiple committed runs and new connections, checks every run <=750k,
verifies the persisted total against the full ledger including finalization, preserves
initial snapshot IDs/hashes, and proves no duplicate materialization. Incompatible
teams remain unavailable. The preferred 600k headroom is not achieved by every run.

Other focused tests cover full JSONB measurement, unread-row/no-double-counting,
oversized scalar reads and writes refused before payload/mutation, exact cutoff and
identity cache isolation, HTTP 200 partial mapping, provider reserve/global cap,
real identity conflicts, component bounds and transaction failure rollback.

Run with an explicitly local disposable database:

```sh
ELEVENVECTOR_DATABASE_URL=postgresql://postgres@127.0.0.1:55451/elevenvector_m1351f \
  .venv/bin/python -m pytest -c python/pyproject.toml python/tests -m database
make acquisition-test ingestion-test feature-test registry-test shadow-test verify PYTHON=.venv/bin/python
npm run typecheck
npm run build
git diff --check
```

## Activation boundary

No production scheduler run, migration, secret rotation, push or deployment is part
of this local repair qualification. Exact new-commit production activation requires
separate approval: at most two canonical runs/eight provider calls, fresh usage and
20-unit reserve checks, hourly workflow disabled. Local synthetic qualification is
not production or automatic-cron proof. Original production E progress is preserved.

Final local qualification (2026-09-06): same-meter eight-fixture inputs fell from
1,528,832 to 216,283 bytes (85.853% reduction). The full committed resume chain
used 675,760 / 19,040 / 595,987 / 413,839 bytes, with states PARTIAL / COMPLETE /
PARTIAL / COMPLETE. All 24 fixtures received exactly one feature snapshot; the
22 compatible fixtures received exactly one prediction/prospective observation.
Initial four feature/two prediction hashes were preserved. Fresh PostgreSQL suite:
100 passed; unit suite: 380 passed; required focused suites, typecheck/build/diff
checks passed. These measurements are local qualification, not production E replay.
