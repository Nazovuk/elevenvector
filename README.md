# ElevenVector

**Football Intelligence, Quantified.**

ElevenVector is a private, personal football decision-support system for analysing matches, team context, player availability, scheduling pressure, and probabilistic outcomes.

## Project status

**M0 FOUNDATION.** The repository now contains only the minimal local tooling,
versioning and package/workspace scaffolding required before application work.
No football model, database schema, provider integration, UI, authentication,
AI feature or deployment has been implemented.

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
