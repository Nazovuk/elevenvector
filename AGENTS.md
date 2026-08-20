# ElevenVector Agent Governance

ElevenVector is a cost-first football prediction and betting-decision system. Treat the repository as a governed product, not an experimental scratchpad.

## Canonical priorities

1. Prediction quality and calibration.
2. Data integrity and timestamp safety.
3. Cost efficiency and free-tier sustainability.
4. Reproducibility and auditability.
5. Operational reliability.
6. UI clarity and speed.

When two approaches are statistically equivalent, choose the cheaper, simpler and more maintainable one.

## Before implementation

Read the relevant canonical docs before changing code. At minimum for model/data work read:
- `docs/CANONICAL_DATA_CONTRACT.md`
- `docs/V1_FEATURE_DICTIONARY.md`
- `docs/V1_GOAL_MODEL_MATHEMATICS.md`
- `docs/MODEL_TRAINING_CALIBRATION_BACKTESTING.md`
- `docs/COST_EFFICIENCY_ARCHITECTURE.md`
- `docs/IDENTITY_CONFLICT_RESOLUTION.md`
- `docs/FRESHNESS_AND_QUALITY_SCORING.md`

For market/decision work also read:
- `docs/MARKET_INTELLIGENCE_EDGE_ENGINE.md`
- `docs/DECISION_RANKING_ENGINE.md`
- `docs/V1_ACTIONABILITY_POLICY_DEVELOPMENT.md`

## Non-negotiable engineering rules

- No API key, token or credential in Git, logs, fixtures or screenshots.
- `.env.local` remains local-only.
- No paid/metered action without cost-policy preflight.
- Deterministic mathematics runs locally/server-side; never spend AI tokens on arithmetic/model inference.
- Historical prediction features must satisfy `observed_at <= prediction_timestamp`.
- Never convert missing evidence into zero.
- Never silently average conflicting providers.
- Never use target William Hill odds inside the intrinsic edge model.
- Never optimise or promote a model on final holdout ROI alone.
- Never overwrite historical prediction/quote snapshots.
- Never refetch immutable historical evidence during normal page views.
- Prefer cache, local derivation, batching and progressive enrichment before external calls.
- Treat hosted Neon as a canonical persistence plane, never as an M6 research workspace.
- Run historical research from immutable local snapshots; hosted research reads require an
  explicitly bounded export command and are not a recurring workflow.
- Every production read must have an explicit projection, positive row bound, purpose,
  frequency, and environment. New `SELECT *` queries are prohibited.
- On a quota or transfer error, stop retries and escalation. Do not upgrade Neon, reacquire
  provider data, or fall back to an unbounded query.

## Architecture direction

V1 is deliberately split into:
- Python quantitative/model core;
- provider adapters and ingestion jobs;
- canonical persistence layer;
- TypeScript web/API application;
- immutable model artifacts and prediction snapshots.

The persistence contract is Postgres-compatible. Deployment provider is not a model dependency and should remain replaceable.

## V1 scope discipline

V1 CORE includes only mechanisms already justified by the canonical design and empirically available data. Advanced Bayesian state-space models, full RAPM, heavy lineup Monte Carlo, learned ranking and paid feeds remain challengers until they prove incremental value.

Do not add sophistication for appearance.

## Change discipline

Any change affecting model probabilities, calibration, FEQ/BAQ, freshness, identity mapping, de-vig, actionability or cost routing must be versioned and regression-tested.

Any new external provider must document:
- purpose;
- free/paid economics;
- quota behaviour;
- licensing/retention status;
- fallback/degradation behaviour;
- fields it uniquely contributes.

## Required proof

Implementation tasks must include executable verification. Prefer deterministic unit tests, frozen fixtures and audit scripts over narrative claims.

A model or module is not considered working because code executes. It must pass the relevant mathematical, leakage, identity, cost and reproducibility checks.
