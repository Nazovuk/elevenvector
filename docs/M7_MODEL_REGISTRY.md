# M7 Calibration Artifacts, Model Registry & Champion Governance

## Scope and current production state

M7 implements the local PostgreSQL registry and immutable intrinsic prediction
snapshots. It does not implement markets, odds, de-vig, edge, EV, decisions,
providers, AI, deployment or scheduled training. M8 remains unstarted.

The canonical M6 conclusion remains
`INSUFFICIENT_REAL_HISTORY_FOR_MODEL_SELECTION`. The production champion is
therefore intentionally `NO_CHAMPION` with reason `INSUFFICIENT_EVIDENCE`.
M13.1 permits a narrower `SHADOW_ELIGIBLE` artifact so real prospective
evidence can begin accumulating. This is a collection permission, not a
performance conclusion or production-promotion permission. Frozen tests may
exercise production mechanics; they do not constitute model-performance
evidence.

## Artifact lifecycle

`model-artifact-v1.0.0` is an immutable JSON-compatible fitted artifact. Its
content records the M5 specification and variant, training cutoff and dataset
fingerprint, exact feature/data versions, data class and prediction stage,
fitting configuration, hyperparameters, fitted parameters, source M6 report,
code commit and eligibility classification. Python pickle is not used.

`calibration-artifact-v1.0.0` stores only M6-supported temperature scaling for
multiclass 1X2 and Platt scaling for binary BTTS/O-U 2.5. It records the exact
source model artifact, probability semantics, route, OOF fingerprint, fitted
parameters, sample count and evidence state. Isotonic is not operationalized.

Artifact IDs are UUIDv5 values derived from SHA-256 canonical JSON. Wall-clock
`created_at` is excluded. Re-registering equal content resolves idempotently;
different data, parameters, configuration or compatibility content creates a
different identity. PostgreSQL blocks UPDATE and DELETE for model artifacts,
calibration artifacts, promotion records, champion events and predictions.

`model_artifact_version` and `calibration_version` remain `UNASSIGNED` in the
release manifest because no fitted production champion/calibrator was
promoted. Separate executable schema versions describe the new contracts.

## M6 bridges and compatibility

M13.13 adds one versioned compatibility rule for the unchanged M5 input
contract. A `MODEL_BASIC` `goal-model-v1.0.0` artifact may serve a
`MODEL_BROAD` feature snapshot because Broad-only process fields affect FEQ but
do not enter that model's fitted input vector. The prediction remains
`MODEL_BROAD`, and diagnostics must distinguish model inputs from supporting
evidence. All other class pairs remain exact and fail closed. See
`M13_13_BROAD_EVIDENCE_ROUTING.md`.

The model bridge validates M6 report identity, feature/data/model versions,
selected hyperparameters, dataset fingerprint and final-holdout sufficiency.
An ordinary insufficient report may create only `RESEARCH_ONLY` artifacts. A
governed M13.1 activation report may additionally create a
`SHADOW_ELIGIBLE` artifact only when it declares `SHADOW_ONLY`, retains
`INSUFFICIENT_EVIDENCE_FOR_PRODUCTION`, uses the fixed provisional candidate,
has no calibrator, rejects unseen fitted scope, makes no performance claim and
explicitly forbids production promotion. The production eligibility gate is
unchanged. The calibration bridge requires a serialized OOF fitting-sample
fingerprint and couples every calibrator to one raw model artifact.

Inference defaults to exact compatibility for feature schema, data contract,
data class, prediction stage, model specification and fitted fixture scope.
Calibration additionally checks model artifact, variant, domain and raw
probability semantics. PostgreSQL repeats the cross-row checks at insertion.
Incompatibility is an explicit error; it never triggers a silent fallback.

## Probability and snapshot boundary

The deterministic pipeline is:

```text
compatible feature snapshot + fitted artifact
  -> raw M5 probability distribution
  -> compatible calibrator(s), if present
  -> coherence checks
  -> immutable prediction snapshot
```

Raw 1X2, BTTS, O/U and lambdas are always retained. Calibrated probabilities
are a separate nullable payload with `UNAVAILABLE`, `PARTIAL`, `CALIBRATED` or
`FAILED` state. A failed calibration preserves raw output and an explicit
diagnostic. Multiclass results must remain on the simplex; binary results store
complementary Yes/No probabilities.

Prediction identity includes feature snapshot/hash, artifact and calibrator
IDs, timestamp, stage, role and configuration. `created_at` is excluded. Rows
are append-only and contain no odds, market, edge, EV or decision fields.
`CHALLENGER` remains explicit and cannot replace a champion. A `CHAMPION`
snapshot is persisted only when its artifact matches the governed pointer at
that prediction time.

## Champion, promotion and rollback

`registry-policy-v1.0.0` routes by canonical data class and prediction stage,
with an optional competition dimension. It does not fabricate four champions.
The active pointer is the latest immutable `champion_assignments` event, so
promotion, clear/demotion and rollback are append-only operations.

`promotion-policy-v1.0.0` records a structured decision rather than a boolean.
It checks report/artifact linkage, history sufficiency, final holdout, data
integrity, proper scoring, calibration, subgroup warnings and operational
cost/complexity. Tradeoffs require explicit approval. Any
`INSUFFICIENT_REAL_HISTORY_FOR_MODEL_SELECTION` evidence is rejected even when
an approver is supplied. Rollback appends a new event pointing to a previous
immutable artifact; it never deletes the displaced artifact or rewrites prior
predictions.

## Local verification

Focused network-free unit tests:

```sh
make registry-test PYTHON=.venv/bin/python
```

The existing database suite applies the clean M1 through M7 migration chain
and proves registration, database triggers, promotion history, rollback and
snapshot persistence. The existing CI workflow already runs both the canonical
unit verifier and all local-Postgres tests, so no new workflow is required.

Tiny synthetic smoke (transaction rolled back after proof):

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.registry \
  --database-url postgresql://postgres@127.0.0.1:54329/elevenvector
```

The smoke registers research-only model/calibration artifacts, persists a
raw-plus-calibrated research snapshot, rejects production promotion for
insufficient evidence, reports `NO_CHAMPION`, performs no provider/network/AI
operation and costs £0.00.

Governed real-history shadow activation (dry-run first):

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.registry \
  --database-url "$ELEVENVECTOR_DATABASE_URL" --activate-shadow --dry-run
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.registry \
  --database-url "$ELEVENVECTOR_DATABASE_URL" --activate-shadow
```

The activation fits the existing independent-Poisson M5 model to canonical
completed fixture results with fixed conservative hyperparameters. It writes
an immutable M6 source report and registers through `RegistryService`; it does
not write a champion assignment or calibration artifact and performs zero
provider, network or AI calls.
