# ElevenVector V1 Application Architecture

**Status:** Implementation blueprint

## Objective

Translate the frozen mathematical/data design into a low-cost production architecture that keeps provider-specific schemas, prediction mathematics and UI concerns separated.

## 1. V1 architectural shape

```text
External free-tier providers
        |
        v
Provider adapters / ingestion jobs
        |
        v
Canonical observations + identity mappings
        |
        +--> feature materialisation
        |        |
        |        v
        |    Python model core
        |        |
        |        v
        |   model artifacts / predictions
        |
        +--> market snapshots / FEQ / BAQ
                 |
                 v
         TypeScript application API
                 |
                 v
             Web UI
```

## 2. Technology split

### Python quantitative core

Owns:
- mathematical feature transforms;
- Elo/team-state updates;
- Poisson/Dixon-Coles score model;
- calibration tooling;
- walk-forward research;
- model artifact generation;
- deterministic prediction inference;
- simulation/backtest tooling.

Reason: Python has the strongest scientific/statistical ecosystem and keeps model research straightforward.

### TypeScript application layer

Owns:
- UI;
- application/API orchestration;
- user selections;
- daily match cards;
- settings/cost controls;
- read models for predictions/market state;
- safe triggering of ingestion/prediction jobs.

### Persistence

Use a Postgres-compatible canonical schema. Do not bind the domain model to one hosting provider.

Local development may run against local Postgres/containerised Postgres. Hosted provider selection remains an infrastructure decision and must preserve portability.

## 3. Repository target structure

```text
/apps
  /web                 # TypeScript web app
/packages
  /contracts           # shared schemas/enums/generated types
  /domain              # provider-neutral application/domain helpers
/python
  /elevenvector
    /features
    /models
    /calibration
    /prediction
    /backtest
    /quality
    /identity
  /tests
/ingestion
  /providers
  /jobs
  /normalizers
/db
  /migrations
  /seeds
  /queries
/tools
  /audit
  /research
/docs
```

V1 may introduce these incrementally; do not scaffold unused complexity.

## 4. Service boundaries

### Provider adapter

Input: provider credentials/config + request.
Output: raw provider response with acquisition metadata.

Adapters do not calculate canonical football features.

### Normalizer

Converts provider-specific fields into canonical observations. It never silently resolves identity conflicts.

### Identity resolver

Owns canonical/provider mapping according to `IDENTITY_CONFLICT_RESOLUTION.md`.

### Feature builder

Reads canonical historical observations and materialises V1 feature snapshots. No external calls.

### Model core

Consumes a versioned feature snapshot and frozen model artifact. Produces raw probabilities/score matrix and diagnostics.

### Calibration layer

Transforms raw probability vectors using a compatible frozen calibrator.

### Market intelligence

Joins calibrated intrinsic prediction with timestamp-compatible William Hill quote snapshot. Calculates de-vig, EV and edge.

### Decision engine

Applies versioned FEQ/BAQ/confidence/actionability policy and daily ranking.

### UI/API

Reads persisted results; page loads must not trigger uncontrolled provider fan-out.

## 5. Execution modes

### Scheduled ingestion

Updates fixtures/current evidence according to freshness policy and quota budget.

### Daily screen

Runs S0/S1 using cached/local state for all eligible William Hill fixtures.

### Deep enrichment

Runs only for shortlisted/user-selected fixtures.

### Near-kickoff refresh

Runs only for WATCH/CANDIDATE/ACTIONABLE/user-selected fixtures.

### Offline research

Trains/evaluates models from frozen historical snapshots. Never executes in a page request.

## 6. No microservice requirement in V1

Logical boundaries do not require separate deployed services.

V1 should prefer a small number of processes/packages and clear interfaces. Split into separately deployed services only when latency, scaling, isolation or operational evidence justifies it.

## 7. Model artifact interface

Prediction runtime receives:

```text
PredictionInput {
  fixture_id
  prediction_timestamp
  stage
  feature_schema_version
  feature_snapshot
  model_artifact_id
}
```

Returns:

```text
RawPrediction {
  score_matrix
  lambda_home
  lambda_away
  p_home
  p_draw
  p_away
  p_btts_yes
  p_over_2_5
  diagnostics
}
```

Calibration and market/actionability are separate downstream records.

## 8. Shared contracts

Cross-language schemas must be explicit and versioned. Prefer JSON-schema/Pydantic-compatible canonical contracts that can generate or validate TypeScript representations.

Do not rely on two hand-maintained definitions drifting silently.

## 9. Background jobs

A job record should include:
- job type;
- requested fixture/date scope;
- acquisition mode;
- quota/cost policy version;
- started/completed timestamps;
- provider call ledger references;
- success/partial/failure state;
- retry reason.

Jobs must be idempotent where practical.

## 10. Failure isolation

A failed provider must not make the app unusable.

Degrade in order:
- cached canonical state;
- local model remains available;
- market/actionability may become stale/PASS;
- provider retry is queued according to policy;
- no fabricated freshness.

## 11. Cost architecture

No app route may call a paid provider directly.

All external acquisition passes through a budget-aware acquisition service that checks:
- cache;
- TTL/freshness;
- request deduplication;
- provider quota;
- spend mode;
- EVI gate for expensive enrichment.

## 12. Security

- Provider credentials server-only.
- No secrets in browser bundle.
- No raw `.env` exposure.
- Logs redact auth headers/query parameters.
- Cost ledger stores service name/usage, never credentials.

## 13. Observability

Minimum V1 operational metrics:
- provider requests by endpoint;
- cache hit rate;
- quota remaining when observable;
- ingestion failures/retries;
- feature/prediction runtime;
- FEQ/BAQ distributions;
- shortlist/deep-enrichment counts;
- daily cost estimate/actual;
- model artifact/version in use.

## 14. Deployment principle

Local-first implementation must run without a paid cloud dependency. Hosted deployment is selected later according to measured database/storage/job/runtime needs and current free-tier economics.

The domain/model code must remain portable across deployment vendors.
