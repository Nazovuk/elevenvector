# ElevenVector

**Football Intelligence, Quantified.**

ElevenVector is a private, personal football decision-support system for analysing matches, team context, player availability, scheduling pressure, and probabilistic outcomes.

## Architecture

```mermaid
flowchart LR
  Cron["GitHub Actions Cron (guarded)"] --> Route["/api/cron/football"]
  Route --> Acq["M2 AcquisitionService"]
  Acq --> Ing["M3 HistoricalIngestionService"]
  Ing --> PG["PostgreSQL (canonical evidence)"]
  PG --> Feat["M4 Feature Engine (cutoff-safe)"]
```

## Project status

**M4 V1 FEATURE ENGINE.** The repository contains canonical M0–M3 evidence
layers plus local-only, timestamp-safe, immutable feature snapshots. M4
reconstructs past canonical evidence at a prediction cutoff and never fetches a
provider, reads market data or calculates score-model probabilities.

The project continues to follow a strict sequence:

1. Complete and freeze the relevant product, data, prediction, UX, system and
   implementation design.
2. Implement the approved milestone only.

See `docs/PROJECT_CHARTER.md` for the governing rules and `docs/PRODUCT_DEFINITION.md` for the initial product definition.

## Local setup

Prerequisites: Python 3.13+ and Node.js 22+.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e "python[dev]"
npm ci
make verify PYTHON=.venv/bin/python
```

`make verify` is the canonical local and CI validation command. It runs only
local package tests, static checks, workspace type checks, repository sanity and
secret-safety checks; it makes no provider, AI, paid-service or network calls.

Provider credentials belong only in an ignored local environment file such as
`.env.local`. Copy `.env.example` for the supported variable names; no provider
credential is required for automated verification. `make verify`,
`make acquisition-test`, `make ingestion-test` and `make feature-test` use fake transport/frozen
JSON only, so they make zero provider requests and have £0.00 external cost.

## M2 acquisition boundary

Future external football/odds code must call an M2 provider adapter, which in
turn calls `AcquisitionService`; no UI/model code may use a provider transport
directly. The service fingerprints non-secret request semantics, checks an
in-flight operation and durable cache first, records actual attempts and usage,
and permits network activity only in `FREE_ONLY` or explicit `LIVE_ALLOWED`
mode. It never permits automatic paid overage.

The optional smoke command is separate from tests and CI. It prints only safe
readiness/cost state by default and performs no request unless `--live` is
given; do not use it for routine verification:

```sh
cd python
../.venv/bin/python -m elevenvector_quantitative.smoke --provider odds_api_io
../.venv/bin/python -m elevenvector_quantitative.smoke --provider odds_api_io --live
```

## Local PostgreSQL workflow

M1 uses an optional, pinned PostgreSQL Docker service because it exercises real
PostgreSQL semantics without a hosted database. Native PostgreSQL may be used
by supplying `DB_URL`; no cloud database is required.

```sh
make db-up
make db-wait
make db-migrate PYTHON=.venv/bin/python
make db-test PYTHON=.venv/bin/python
make db-reset PYTHON=.venv/bin/python
make db-down
```

`make db-test` performs a disposable local database reset, applies the ordered
SQL migrations and runs database integration tests. It makes no provider or AI
request; Docker may download the free PostgreSQL image when it is not already
available locally.

## M3 historical ingestion

`HistoricalIngestionService` accepts only payloads already acquired through M2.
It requires an existing safe provider-fixture mapping, records completed-match
evidence transactionally, and never creates a fixture from a guessed name
match. Highlightly-shaped normalisers preserve absent metrics as `NULL`, retain
unrecognised provider stat names separately, flatten nested confirmed lineup
rows, and create a provider-scoped player identity rather than merging players
by name.

Run the focused, network-free normaliser tests with:

```sh
make ingestion-test PYTHON=.venv/bin/python
```

## M4 feature engine

The M4 engine reads canonical PostgreSQL evidence through one cutoff-safe
boundary, enforces the V1 feature allow-list, and produces immutable feature
snapshots with explicit missingness, provenance and deterministic hashes. See
[`docs/M4_FEATURE_ENGINE.md`](docs/M4_FEATURE_ENGINE.md) for its scope and
deferred domains.

## Self-Hosting / Bring Your Own Keys

This repository includes no shared database, API quota, or hosted credentials. To run live ingestion or optional integrations, copy `.env.example` to `.env.local` and supply your own PostgreSQL `DB_URL`, provider API keys (`HIGHLIGHTLY_API_KEY`, `ODDS_API_IO_KEY`, `THE_ODDS_API_KEY`), and optional AI/OAuth credentials. The scheduled workflow in `.github/workflows/football.yml` is guarded to `Nazovuk/elevenvector` so forks do not trigger upstream cron calls.

## License

MIT — see [LICENSE](./LICENSE).
