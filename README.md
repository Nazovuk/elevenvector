# ElevenVector

**Football Intelligence, Quantified.**

ElevenVector is a private, personal football decision-support system for analysing matches, team context, player availability, scheduling pressure, and probabilistic outcomes.

## Project status

**M2 PROVIDER ACQUISITION LAYER.** The repository contains M0/M1 foundations
plus one Python acquisition boundary for future provider access. Provider
adapters preserve provider-shaped evidence and can only execute through
cache-first, mode-gated transport, quota/reserve, retry and ledger controls.
M3 canonical football-history ingestion has not started.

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
credential is required for automated verification. `make verify` and
`make acquisition-test` use fake transport/frozen JSON only, so they make zero
provider requests and have £0.00 external cost.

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
