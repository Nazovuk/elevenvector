# Market gzip transport release qualification

Scope: local qualification on base `36da7271245847e5116f955467d44161b0cdfc1d`.
No Production activation, migration, provider call or scheduler invocation.

## Transport repair preserved

`http.client.HTTPResponse.read()` supplies compressed entity bytes. The acquisition
boundary now validates identity/gzip, performs bounded gzip decoding before UTF-8
and JSON, and uses an explicit already-decoded flag to avoid double decoding.
Unsupported encodings and corrupt, truncated or oversized entities retain governed
failure outcomes without retaining failed payloads. Schema validation and market
eligibility are unchanged. Safe diagnostics distinguish raw and decoded byte counts.

Raw/decoded entity caps are 750,000 bytes, with one rejection-probe byte. Scheduler
decoding additionally respects remaining application allowance and the existing
180,000-byte retention allowance. Gzip wire and decoded output are charged; identity
and already-decoded allocations are charged once. SQL persistence remains counted.
The existing 32,000-byte finalization reserve and 750,000-byte/45-second/four-call
run ceilings remain unchanged, as does the Highlightly reserve floor of 20.

## Clock blockers and corrections

Both failures reproduced with the original tests frozen at 2026-10-10 23:30 UTC:

- `test_checkpoint_adoption_does_not_equate_fetched_with_ingested`: the fixture
  used UTC October 10 noon while the injected adoption instant was London October
  11. Canonical London D0-D7 correctly excluded the prior date. The test now supplies
  consistent fixed fixture, observation and adoption instants, retaining its exact
  PARTIAL_RESUMABLE/offset-zero assertion.
- `test_missing_evidence_fixture_inserts_components_and_daily_repeat_is_noop`:
  adding an hour at 23:30 UTC crosses the UTC decision day. The test now uses a fixed
  noon instant, retaining all component, snapshot, daily-run and byte assertions.

These are test clock defects, not demonstrated Production time defects. No time
policy or Production time-handling source was changed. The two corrected tests
pass under the same frozen 23:30 UTC test clock.

Deterministic regressions cover BST and GMT London midnight, spring/fall DST
transitions, retained-checkpoint date rollover and immutable response identity,
UTC midnight, same-day decision no-op, next-day decision service and preservation
of earlier snapshots. Clock qualification: **23 passed**.

## Evidence

- Focused decoding, acquisition/persistence, fairness and lifecycle: **91 passed**.
- Gzip/identity, no double decoding, bounded live reads, corrupt/truncated gzip,
  decompression bombs, UTF-8/JSON failures and safe unsupported encoding: PASS.
- Documented synthetic Odds-API event/William Hill ML schema: matched event,
  three immutable quotes, normalized fair probabilities, market intelligence,
  component-aware BAQ and three decisions: PASS. This is not live provider evidence.
- Durable retry failures, restart and crash after atomic commit: PASS; no false
  completion or duplicate completed acquisition.
- Local built Shadow UI rechecked: model H/D/A 48.1/27.1/24.9%, WH fair
  45.0/29.5/25.5%, odds 2.10/3.20/3.70, FEQ 89, BAQ 99, truthful PASS decision,
  and Why model parity verified. No Production champion or actionable claim.
- `make verify`: PASS; 554 non-database tests passed, 252 database tests deselected.
- Typecheck, build, diff check and secret guard: PASS.
- Complete clean disposable PostgreSQL 17.11 suite: **805 passed, 1 intentional skip**,
  zero failures. The optional retained Production capture is unavailable locally;
  its synthetic CI case still runs.

Reproduction logs and command receipts are in
`/private/tmp/ev-gzip-release-qualification/`. Full-suite command:
`ELEVENVECTOR_DATABASE_URL=<fresh localhost PostgreSQL 17 URL> pytest -o addopts='-q' -rs`
from `python/`, after local migrations. The established skip is the optional exact
retained Production capture in `test_result_observation_repair_database.py`;
its synthetic CI case runs, and the final receipt records the skip reason.

Migration required: no. Protected audit scripts and unrelated untracked files
remain untouched. Push/deployment/Production mutations/QStash changes: zero.
External incremental cost: $0 / £0.

## Files in the local release commit

- `python/src/elevenvector_quantitative/acquisition.py`
- `python/src/elevenvector_quantitative/football_scheduler.py`
- `python/tests/test_acquisition.py`
- `python/tests/test_football_scheduler.py`
- `python/tests/test_market_provider_contract_database.py`
- `python/tests/test_gzip_market_database.py`
- `python/tests/test_http_content_decoding.py`
- `python/tests/test_discovery_identity_database.py`
- `python/tests/test_scheduler_decision_materialization_database.py`
- `python/tests/test_universe_population.py`
- `docs/qualification/MARKET_GZIP_RELEASE_QUALIFICATION.md`
