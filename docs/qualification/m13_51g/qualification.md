# M13.51G cache-hit observation-time integrity

This milestone qualifies local source and a disposable repair rehearsal only.
Production remains on `bb80f3692da15dc714713d58ac4ee49995d7cb72` / READY.
No push, production repair, scheduler run, provider call, secret change or hourly activation
is included. The exhausted M13.51F two-run authority is not reusable.

## Defect and global semantics

M13.51F Run2 (`3df4b7ce-98ec-42f0-8a62-c9ea82548bc8`) replayed the response
retained by Run1 (`d5930843-40a8-483f-a26b-81d01d298ee8`). Six new result rows
used `2026-09-06 15:32:30.915893+00:00` instead of original acquisition time
`2026-09-06 15:27:39.205143+00:00` (291.710750 seconds later).

`AcquisitionService._cache_result` returned `now` in the evidence envelope.
Four parametrized modes reproduced the defect before the fix. The global boundary
now returns `entry.observed_at`; `UsageRecord.occurred_at` still records cache access.
Cache payload/hash, provider-updated time, original TTL and request fingerprint remain
unchanged. Old v1.0 cache entries remain readable; v1.1 envelopes document the corrected
semantics, without reacquisition or fingerprint invalidation.

Two consumers also replaced the supplied timestamp: exact-ID reconciliation and the
retained-page canonical ingestor. Both now pass the original observation through.
This is a code-only temporal correction, not history acquisition or research execution.
Result availability records separately store actual ingestion time; effective/model
availability still follows the existing settlement/correction policy. Provider update
metadata is not invented or substituted for acquisition time.

## Production impact, bounded capture

A read-only capture at 2026-09-06 15:59:27 UTC confirmed the exact six preimages,
original receipt/hash, retained 100-row response and exact canonical mappings. There
were three historical scheduler rows, none RUNNING; Highlightly usage 11/100;
DB size 56,385,536 bytes. One metadata query used an incorrect outcome column name;
it failed read-only, was corrected from the existing migration, and the bounded
capture was repeated. Both transfers are accounted: 155,859 estimated application
bytes. No quota/transfer error or production mutation occurred.

The six corresponding availability rows inherited the replay time in `ingested_at`.
Their `model_available_at` and `event_effective_at` remain the original conservative
kickoff+8h values. No feature, prediction, prospective observation, outcome, decision
or model artifact was created after original source observation time in this capture.
The six results have no prospective outcomes. Counts remained: features 2,896,
predictions 654, prospective observations 216, decisions 5,106, model artifacts 12,
outcomes 13. Existing immutable local research snapshots/artifacts are not regenerated.

Impact: future target reads would expose the wrong `target_observed_at`; future feature
provenance would expose the wrong latest-result observation even where existing model
availability keeps football inputs unchanged. Old snapshots remain immutable. The
creation-time research target selector now filters both result and replacement versions
at `canonical_created_before`, so a later repair cannot remove an old snapshot target.
Only that target projection is tested; no research dataset build, refit or evaluation ran.

The six fixture lifecycle provenance records contain `source_observed_at=NULL`, with
actual operational `recorded_at`; they do not contain the corrupted timestamp.
Existing ingestion/checkpoint audit timestamps and F's scheduler receipts remain as
recorded. The repair does not rewrite those operational histories, fixture statuses,
discovery offset300, lifecycle offset200, or the features→near→far continuation.

## Frozen manifest and governed mechanism

Manifest: [production-repair-manifest.json](production-repair-manifest.json).
Canonical SHA-256 (UTC-normalized JSON via `result_observation_repair.digest`):
`c6fecea778bf71e5501e5793b168be2ce7eabbead1b14768df5c4be2650fb6d0`.
The `.sha256` file stores this canonical digest, not the pretty-printed file byte hash.

| Old result ID | Canonical fixture ID | Highlightly fixture ID | Deterministic replacement ID |
|---|---|---|---|
| 009f3b4c-db1c-4881-a862-6c0c1b86a6b4 | 9e5ff6e6-6487-4f6a-a18d-ad298489c4aa | 1270639096 | 8698f3ba-84a8-51f5-a055-93af9f251923 |
| 0af9797f-5b94-494d-8168-e3e96e3e6d33 | 636238f9-4e8b-4d01-a0b0-2b867a366bec | 1362889198 | 6d6d5a70-4fd1-52a8-9893-4e2afdf3da42 |
| 59954791-f744-4147-bbcf-e82cc26f2437 | 0fa96644-b57b-44f6-980d-11d149effc38 | 1273046575 | 46f9a131-64d9-5b21-a9b6-ec576a0dc5fc |
| 602d237f-7c16-44b8-96b8-b78374524d84 | e1572fc6-b862-4f03-b9cd-4903dc0f27f7 | 1326839136 | de69e7fc-567f-5a24-9700-9839771deca1 |
| 7c36f6ba-1cc3-4e66-9b14-dfa4b94054e2 | 89a6ca72-e63d-4ec7-bd0d-11fc41579e00 | 1348322631 | 54b6c671-2777-58f5-9740-2d97dbd93d21 |
| edf0eca2-d53c-4500-88d8-c1b61952f8f5 | 187a04e3-f621-4f1a-ab31-344de95b5507 | 1321150201 | 1f4ccada-1da3-52aa-bcbc-16f3069c8b13 |

Apply exactly six new `fixture_results` versions, each superseding its listed old row,
and six new `historical_evidence_availability` rows. **No UPDATE, DELETE, migration,
ACL change or trigger disabling.** Existing immutable evidence remains byte-for-byte.
The normal score hash intentionally omits acquisition time, so ordinary re-ingestion
would suppress these corrections. Repair versions use a separate deterministic digest
of policy, old ID/hash, original observation, request fingerprint and retained response
hash; their normalizer identity and football fields remain unchanged.

New result `observed_at` is the attested source time, not a fabricated/backdated receipt.
New result `created_at` and availability `ingested_at`/`created_at` are actual repair
transaction time. New availability preserves existing model/effective/source eligibility
and records old availability ID, manifest hash and correction evidence in its derivation.
Current-result readers select one replacement per fixture. Future ordinary identical
re-ingestion remains a no-op. No historical feature/prediction/prospective/decision is
rewritten and no historical model eligibility is manufactured.

`result_observation_repair.plan` is read-only. `apply` has no CLI, environment loading,
network client, scheduler hook or automatic call site. The authorized operator must
supply a trusted independently approved digest and explicit connection. Each plan
checks full result/availability preimages, exact identity, scores, unique source row,
full retained-response hash, original provider receipt, current-result lineage, and
absence of downstream work since original observation. Any drift fails closed.
Expired retained evidence is usable for this explicitly authorized reconciliation;
it is not treated as fresh and no provider refresh is attempted.

Apply uses one transaction with a short result-table writer lock, 3s lock timeout,
10s statement timeout, prevalidates all six rows, and appends atomically. PLAN read
projections are explicit and bounded (six rows, one <=100KB/100-row retained response,
singletons/2-row ambiguity sentinels, fixed downstream existence probes). Production
purpose/frequency: one activation preflight and one post-repair idempotent PLAN, only
under separate approval. No retries on quota/transfer errors or ambiguous authority.

## Disposable qualification

Fresh PostgreSQL17 final release database: **111 database tests passed**; **384 unit
tests passed**. Acquisition17, ingestion6, feature3, registry14, shadow11, make verify,
ruff, secret guard, repository sanity, typecheck, build and diff checks passed.
Exact production preimages and full retained response were seeded only into a disposable
database. CI uses the same six preimages with a synthetic response; exact local capture
is selected explicitly with `M1351G_CAPTURE` and its original manifest digest asserted.

Rehearsal proves:
- read-only PLAN leaves every fingerprint unchanged;
- injected real SQL failure on the fourth append rolls back all prior batch writes;
- successful full-batch transaction rollback restores PRE data/schema/ACL fingerprints;
- COMMIT then a new connection sees six replacements and six availability rows;
- repeat PLAN/APPLY is ALREADY_APPLIED for all six with no new rows;
- 63 other table/schema-ACL fingerprints remain unchanged;
- original six result and availability full preimages remain unchanged;
- canonical current selection is singular; scores and historical eligibility are stable;
- earlier creation-time target snapshots stay identical;
- post-repair identical provider result ingestion cannot undo the correction;
- digest/preimage/receipt/identity/scope/downstream drift blocks all writes.

Rollback proof is transactional failure/full-batch rollback before COMMIT. It does not
authorize or install a generic post-COMMIT immutable-delete facility. A later rollback
of an applied correction would itself require separately governed append-only evidence.
Task-owned disposable databases and cluster must be destroyed after qualification.

The full synthetic scheduler starts from the F continuation shape and separately from
the legacy failure shape. Frozen synthetic B3 parameters are used without fitting.
It reaches discovery, feature, B3 prediction, prospective observation and lifecycle
through committed runs/new connections; 24 unique features and 22 compatible unique
predictions/prospective observations; existing hashes preserved. Final F-shape run
bytes: **638,866 / 19,041 / 594,952 / 438,039**. Legacy peak **674,750**. All include
accounted finalization and remain <=750,000. No budget increase or evidence truncation.
These local runs are not additional production runs and do not prove automatic Cron.

```sh
make acquisition-test ingestion-test feature-test registry-test shadow-test verify PYTHON=.venv/bin/python
ELEVENVECTOR_DATABASE_URL=postgresql://postgres@127.0.0.1:55452/elevenvector_m1351g_final \
  M1351G_CAPTURE=/absolute/path/to/ignored/capture.json \
  .venv/bin/python -m pytest -c python/pyproject.toml python/tests -m database -s
npm run typecheck
npm run build
git diff --check
```

## Separate activation request

After the narrow qualified commit, request its exact SHA for a normal FF push and
exact READY deployment. Migration required: **no**. Request only this six-row manifest
(6 result + 6 availability appends), with fresh authority/downstream/receipt checks.
Recommended subsequent qualification ceiling: **one** canonical scheduler run, **four**
scheduler-owned Highlightly calls maximum, 20-unit reserve, unchanged750KB budget.
This is a requested ceiling, not authority granted in M13.51G; do not run it now.
No hourly activation, source changes during activation, M6/refit/pooled/market/history
acquisition, champion promotion or external monetary spend is requested.

**M13.51G PASS — CACHE OBSERVATION TIME INTEGRITY REPAIRED** applies to local source
and disposable qualification only. The six production rows remain unrepaired until
separate activation approval and verification.
