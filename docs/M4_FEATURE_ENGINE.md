# M4 Feature Engine

## Scope

M4 transforms persisted canonical evidence into immutable, local-only feature
snapshots. It does not fetch providers, access the M2 cache, use markets or AI,
or calculate football probabilities. Poisson/Dixon-Coles inference remains M5.

## Snapshot contract

Each `feature_snapshots` row records its canonical fixture, prediction cutoff,
stage, feature/data-contract/configuration versions, routed data class, feature
observations, missingness, compact provenance, partial FEQ inputs and a
deterministic content hash. Database triggers reject updates and deletes.

The hash covers only deterministic snapshot content. `created_at` is retained
for audit but is intentionally outside the content identity.

## Cutoff and evidence semantics

`CutoffSafeEvidenceStore` is the sole M4 historical-reader boundary. It accepts
only final result observations known at `observed_at <= prediction_timestamp`.
A correction replaces an earlier result only from the correction's own observed
time; it cannot rewrite an earlier reconstruction. Same-kickoff results are
replayed as a batch, so no fixture in the batch sees another's result.

Statistics use canonical keys only. A feature aggregate is unavailable when
the required value is missing or competing methodology versions would be mixed.
Missingness is represented explicitly; it is never zero-filled.

## Implemented feature groups

- competition goal environment and draw base rate from past completed matches;
- deterministic Elo state with versioned initial K/home-advantage defaults;
- recency-weighted result and goals residuals plus effective sample size;
- baseline attack (higher is stronger) and defence suppression (higher is
  stronger) states, clearly labelled as M4 baselines rather than M5 parameters;
- shrunk home/away goal deltas;
- canonical process/xG/xA aggregate channels where safely observed;
- official cross-competition rest, next-fixture and 14-day fixture-count data;
- `MODEL_RICH`, `MODEL_BROAD`, `MODEL_BASIC`, or `MODEL_DEGRADED` routing;
- partial historical FEQ inputs: history, process, advanced and schedule.

Lineup, availability, player, weather, context and market/BAQ inputs are
explicitly `NOT_APPLICABLE` in M4. M10/M11/M8 own them.

## Configuration and verification

`FeatureConfiguration` centralises all M4 defaults under
`feature-config-v1.1.0`; M6 will search/tune candidates. Version 1.1 adds only
exact, reconciled pass-completion and successful-tackle consumption from
canonical team statistics; it does not change FEQ weights or thresholds. The V1 dictionary is
enforced by `validate_feature_allowlist`, which rejects market, H2H and any
undeclared production key.

Run the focused provider-offline verification with:

```sh
make feature-test PYTHON=.venv/bin/python
```
