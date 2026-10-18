# M14.5 Statistics Cardinality Qualification

## Scope and starting authority

Local implementation only. HEAD, cached origin/main, direct remote main and canonical
READY Production matched `87fa21f41c7f3f9b360774830af1a9e87ed36da6` before editing.
Deployment: `dpl_4mQ6BvjSVAGNZuEDgEJ4CLQ1ifvw`.
No Production activation, mutation, provider request, scheduler invocation or terminal
recovery was performed. Pre-existing untracked files and protected audit scripts were
preserved.

## Repair and finite bounds

The M14.2 validator rejected more than 32 statistics per team, and post-commit
availability publication rejected more than 64 rows per fixture. Genuine retained
responses have 38–40 entries/team and normalize to 76–80 rows/fixture.

Shared finite work limits now are:

- `MAX_STATISTICS_PER_TEAM = 64`;
- `MAX_UNPUBLISHED_STATISTICS_ROWS = 128`, derived from two teams;
- publication query limit is 129: one overflow sentinel, never a truncated success.

These are application safety bounds, not a claim that the provider has a universal
64-field maximum. The official contract documents an array of numeric `value` and
string `displayName` entries without publishing a maximum cardinality:
https://highlightly.net/football-api/documentation/statistics/

The observed maximum is 40/team, including a historical 38/team response already
retained in August. 64 gives finite headroom beyond those samples. The existing
16,384-byte decoded statistics response cap remains independently enforced. No
transport, scheduler, quota, retry, feature, quality or model limits were raised.

Canonical rows have no schema cardinality limit; their NUMERIC(18,6), identity,
content-hash uniqueness and immutable availability/observation contracts are
unchanged. Normalizer, methodology, acquisition schema and feature-policy versions
remain unchanged because their transformations and timestamp semantics did not
change. Both publication transactions remain intact: observations commit first;
all availability rows for one fixture then commit atomically with a truthful
post-commit availability timestamp. An overflow or transaction failure publishes
no availability prefix.

## Genuine replay provenance

One bounded projected SELECT (LIMIT 8, exact fixture IDs, attempt 1, bounded Oct
15–16 timestamps) read exact immutable fingerprint/hash versions through the
existing authenticated Neon production SQL editor. Authority:
`frosty-meadow-86426142 / br-late-field-za45nub7 / neondb`.
The export includes the seven rejected responses and Neman's partial response.
Every payload was verified using the existing acquisition `response_hash` function.
Provider bodies were not edited, truncated or generated. Replays used only
LocalTransport and clean disposable PostgreSQL 17. Fixture scaffolding uses a local
control competition and surrogate canonical UUIDs; provider match IDs and actual
response team identities are preserved. This is local integration qualification,
not evidence of a new genuine Production acquisition.

Raw LOCAL_EPHEMERAL payloads are deliberately outside Git at
`/private/tmp/ev-m14-5/retained.json`. The manifest records only immutable references
and expected row counts. Reproducing genuine replay requires the authorized retained
export; the tests explicitly skip those cases if it is unavailable, rather than
substituting synthetic responses. All cases were enabled during this qualification.

| Genuine fixture | Provider match | Inserted/published rows | Result |
|---|---|---:|---|
| Rizespor–Fenerbahce | 1348349012 | 80 | COMPLETE |
| Inter–Parma | 1319170775 | 78 | COMPLETE |
| Rosenborg–Sandefjord | 1272056862 | 76 | COMPLETE |
| Śląsk Wrocław–Lech Poznan | 1321764623 | 76 | COMPLETE |
| Mjällby–Degerfors | 1271646680 | 76 | COMPLETE |
| Vicenza–Pisa | 1362918983 | 76 | COMPLETE |
| Lille–Le Havre | 1321413160 | 78 | COMPLETE |
| Neman–Baranovichi | 1298624231 | 20 | PARTIAL |

Seven previously rejected responses: 14 team groups, 540 observations and 540
availability rows, no silently dropped raw labels. Re-ingestion inserted zero rows,
kept deterministic hashes and preserved first availability. Neman still lacks key
passes; possession and shots on target remain real evidence, not fabricated zeros.

## Safety and downstream interpretation

Executable cases cover 32/38/39/40/64 entries, 65-entry rejection without insertion,
130-row publication overflow with zero availability rows, malformed/unmapped and
duplicate teams, invalid labels and numeric types, partial/missing fields,
idempotency, quota/call/application/runtime refusal, and legacy preservation.

A forced failure after inserting observations rolls their entire transaction back.
A forced failure on availability row 70 leaves all 80 observations committed but
zero published availability rows. Governed crash/restart reuses the retained
response, observes cooldown and publishes all 80 without another provider call.
Unpublished rows cannot enter either cutoff-safe feature reader. Availability
records remain immutable; pre-acquisition feature hashes remain unchanged.

A single genuine match remains below the unchanged minimum effective sample size:
its newly eligible statistics do not alone create TeamProcess quality or FEQ uplift.
The bounded supporting-history inspection found no two qualifying earlier matches
per team for these seven pairs; this repair does not claim that Production history
is already sufficient.

A separate local qualification case uses two explicitly synthetic canonical-history
controls (provider `qualification-control`, not invented provider responses), then
publishes ONE unmodified genuine Rizespor–Fenerbahce response. With unchanged
thresholds and weights, this proves contributions to `process.shots_on_target_for`,
`process.possession_share`, `process.key_passes_for`, TeamProcess quality and FEQ.
The controlled FEQ rises from approximately 24.34 to 66.45. This is conditional
pipeline proof, not a Production quality score, model promotion or actionability
claim. No historical feature snapshot is rewritten.

## Terminal recovery: specification only, NOT authorized/executed

The normal scheduler still excludes TERMINAL work. Deploying this change alone
will NOT recover the seven existing INVALID_SCHEMA fixtures or reset their markers.
`M14_5_TERMINAL_RECOVERY_MANIFEST.json` identifies the exact seven fixtures,
fingerprints, response hashes, team mappings and expected 540-row reconciliation.
Neman is excluded from that terminal manifest.

A separate one-time authorization and reviewed operation would be required to:

1. Verify deployed repair authority, original immutable attempt 1, TERMINAL state,
   exact fixture/team mappings, retained-version availability/retention permission,
   hash and absence of conflicting completed reconciliation.
2. Load only each manifest's exact retained response; make zero provider calls.
3. Validate and append missing canonical observations idempotently, then atomically
   publish their availability AFTER the new durable commit. Never backdate to the
   original fetch or historical kickoff; never rewrite old feature snapshots.
4. Append a distinct immutable recovery receipt referencing original attempt 1 and
   the exact retained hash. Any completion-state transition requires that separate
   authorization; do not rewrite the terminal attempt, silently reset work, or
   introduce an automatic historical reacquisition path.
5. Reconcile expected per-fixture counts, immutable hashes, post-commit cutoffs and
   audit receipts. Abort on mapping/hash/authority drift or resource refusal.

This manifest is not an executable recovery tool. No migration or automatic recovery
mechanism is included in this patch. Future forward-only completion work can use the
repair only after a separately authorized Production activation.

## Qualification results

Final verdict: **M14_5_STATISTICS_CARDINALITY = PASS** (local qualification only).

- Clean disposable PostgreSQL 17 full suite: **874 passed, 1 established intentional skip**
  (`test_result_observation_repair_database.py:177`, unavailable old local result
  capture; unrelated to the eight enabled statistics replays). No new skips.
- All **69** focused cardinality/statistics cases were included and passed.
- `make verify PYTHON=.venv/bin/python`: PASS; **568 passed**, database cases
  deselected as prescribed, Ruff lint/format and TypeScript typecheck PASS.
- Production build, explicit format check, secret guard, diff check: PASS.
- Seven genuine rich responses: **540 inserted and published rows**. Neman: 20
  partial rows. Genuine service maximum: 263,274 application bytes.
- New maximum bound exercised: **128 publication rows**, 404,406
  application bytes for that single unit. Maximum measured publication-method
  duration across the bound cases: **0.029953s**, including commit.
- Maximum-cardinality 104-completion backlog: 8 local scheduler cycles; first
  statistics service cycle 2; 5 fixtures completed; statistics attempts/run
  [0, 1, 1, 0, 1, 1, 0, 1]. Feature progress, 16-decision batches,
  market persistence, lifecycle continuation and weekly COMPLETE assertions passed.
- Maximum scheduler application bytes **711,131**; runtime
  **0.173951s**; maximum provider calls/run **4**; minimum Highlightly
  reserve **92**. These are local measurements, not Production latency promises.
- Work cap remains 3 statistics units/run; provider calls <=4, application bytes
  <=750,000, runtime <=45s, protected reserve >=20. Rich units yielded through
  existing fairness/budget continuation rather than exceeding those limits.
- Controlled downstream FEQ: `CONTROLLED_FEQ 24.340876 66.446139`. Genuine single-match replays alone
  retained their insufficient-sample state, as required.

Reproduction (fresh migrated local PostgreSQL 17 database; use a new database for
each full run because some existing tests intentionally commit fixtures):

```sh
cd python
ELEVENVECTOR_DATABASE_URL=postgresql://postgres@127.0.0.1:54340/qualification_final \
ELEVENVECTOR_STATISTICS_REPLAY_PATH=/private/tmp/ev-m14-5/retained.json \
../.venv/bin/python -m pytest -o addopts='' tests -q -s -rs
```

The final command completed from the prescribed `python/` directory on a newly
created database. Earlier invocations exposed a repository-root working-directory
assumption in one source-inspection test and then six data-contamination failures
when its database was reused. Correcting the invocation and using a fresh database
resolved them without application/test assertion changes or exclusions.

Files changed: `ingestion.py`, `process_statistics.py`, new `statistics_contract.py`,
`test_statistics_cardinality.py`, `test_statistics_cardinality_database.py`, this
qualification report and the terminal recovery manifest. No migration required.
Raw captures and full logs remain in `/private/tmp/ev-m14-5/`.

Push=no; deployment=no; Production mutations=0; manual Production provider/scheduler
calls=0; QStash changes=0; model/research changes=0. Protected script hashes unchanged.
External incremental cost=$0/£0. Separate authorization is required for Production
activation and any terminal-fixture reconciliation.

Across both standard and maximum-cardinality capacity replays, the combined
maxima were 711,211 application bytes, 0.180338s runtime, 4 provider calls/run;
minimum reserve 87. The maximum-cardinality-only figures above remain separate.
