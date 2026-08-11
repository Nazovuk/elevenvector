# ElevenVector

**Football Intelligence, Quantified.**

ElevenVector is a private, personal football decision-support system for analysing matches, team context, player availability, scheduling pressure, and probabilistic outcomes.

## Project status

**M1 CANONICAL IDENTITY + PERSISTENCE.** The repository contains the M0
tooling foundation plus local PostgreSQL migrations, canonical identity tables,
provider mapping/ledger foundations and deterministic identity-resolution
primitives. It contains no provider integration, ingestion, model, UI,
authentication, AI feature or deployment.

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
credential is required for M0 verification.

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
