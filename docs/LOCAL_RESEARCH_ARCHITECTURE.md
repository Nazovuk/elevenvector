# Local Research Architecture

## Purpose

M6 research is an offline analytical workload. It must run from an immutable,
narrow local snapshot rather than repeatedly scanning the hosted canonical
database. A snapshot contains only the leakage-safe `ResearchSample` fields
needed by M6: fixture and team identities, timestamps, feature hash, M5 goal
input, outcome targets, data class, schema versions, status, and reason.

It deliberately excludes provider responses, credentials, market snapshots,
raw JSON, UI payloads, and database connection metadata.

## Snapshot contract

- Schema: `research-snapshot-v1.0.0`.
- Storage: `data/research/snapshots/<sha256>/snapshot.json`.
- Identity: SHA-256 of canonical JSON content; the file is immutable.
- High-water marks: sample count, maximum target observation time, and maximum
  kickoff time.
- Merge rule: a fixture may be added once; a changed existing fixture is a
  hard error.
- Compatibility: feature, data-contract, and goal-model versions are checked
  on load.

The implementation is in
`python/src/elevenvector_quantitative/research_snapshot.py`.

## Local workflow

Use a local PostgreSQL instance for the one-time canonical export, then keep
all M6 fitting and comparison local:

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.research \
  --database-url postgresql://postgres@127.0.0.1:54329/elevenvector \
  --export-snapshot data/research/snapshots

PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.research \
  --snapshot data/research/snapshots/<fingerprint>/snapshot.json \
  --dry-run

PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.research \
  --snapshot data/research/snapshots/<fingerprint>/snapshot.json
```

For a future incremental export, select a bounded date or competition cohort
and merge it into the existing snapshot:

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.research \
  --database-url postgresql://postgres@127.0.0.1:54329/elevenvector \
  --from-date 2026-08-01T00:00:00+00:00 \
  --export-snapshot data/research/snapshots \
  --base-snapshot data/research/snapshots/<fingerprint>/snapshot.json
```

The hosted-database escape hatch (`--allow-production-read` together with
`--export-snapshot`) exists for a separately authorised, one-time migration.
It is not permitted in M13.25 and must not be used as a recurring research
workflow. Hosted reads fail closed without both explicit flags.

## Incremental refresh and materialisation

1. Export only completed fixtures after the stored high-water mark.
2. Validate identity, cutoff ordering, target observation time, and schema
   versions locally.
3. Merge additions by fixture ID; reject changed historical rows.
4. Fit and compare models from the merged local snapshot.
5. Persist only the final artifact and bounded prospective product rows in a
   short, explicit transaction when a later milestone authorises it.

Feature refreshes and product materialisation are separate from M6 fitting.
They must use bounded competition/date/fixture cohorts, reuse immutable feature
snapshots, batch writes, and never open a long idle transaction around model
compute.

## Verification boundary

Local snapshot tests are zero-provider and zero-Neon. A successful local M6
run is evidence of reproducible research computation; it is not evidence that
production persistence, deployment, or provider acquisition succeeded.
