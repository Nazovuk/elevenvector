# ElevenVector Versioning Convention

**Status:** Pre-freeze canonical design

## Objective

Make every prediction reproducible by identifying the exact data contract, features, model, calibration, decision policy, cost policy and code state that produced it.

## 1. Independent version domains

Use separate semantic/version identifiers for:
- `data_contract_version`;
- `feature_schema_version`;
- `model_version`;
- `model_artifact_version`;
- `calibration_version`;
- `quality_policy_version`;
- `devig_version`;
- `decision_policy_version`;
- `cost_policy_version`;
- `provider_mapping_version`;
- `ai_extraction_schema_version` where applicable.

Do not use one global app version as a substitute.

## 2. Naming

Human-readable examples:
- `data-v1.0.0`
- `features-v1.0.0`
- `dc-v1.0.0`
- `ensemble-v1.0.0`
- `cal-1x2-v1.0.0`
- `decision-v1.0.0`

Model artifacts additionally include training cutoff/fingerprint rather than encoding all metadata into the name.

## 3. Semantic meaning

MAJOR: incompatible interpretation/schema/model-policy change requiring explicit migration/re-evaluation.

MINOR: backward-compatible new feature/capability or materially retrained specification requiring evaluation.

PATCH: bug fix or implementation correction that preserves intended semantics; predictions may still change and require audit.

## 4. Prediction snapshot fingerprint

Every immutable prediction stores at minimum:
- all version domains relevant to it;
- model artifact ID;
- training cutoff;
- training-data fingerprint;
- feature snapshot ID/hash;
- prediction stage/time;
- code commit SHA;
- acquisition mode;
- provider evidence snapshot references.

## 5. Artifact immutability

A published model artifact is immutable. Retraining creates a new artifact even if architecture/model_version is unchanged.

## 6. Champion pointer

Production references a versioned champion pointer by model/data class. Updating champion is a governed promotion event and must be reversible.

## 7. Calibration coupling

Calibration is coupled to the raw model/artifact and prediction stage/data class for which it was trained. Do not silently reuse a calibrator after material model/feature changes without validation.

## 8. Decision-policy independence

Changing edge thresholds/ranking policy does not rewrite historical football probabilities. It creates a new decision-policy version applied to frozen prediction/market snapshots in research or future decisions.

## 9. Provider mapping version

Identity mapping corrections are versioned. Historical predictions retain the mapping state they used; corrected mappings can mark historical records for audit without mutating original snapshots.

## 10. Cost policy version

Spend caps, EVI thresholds and provider routing are versioned independently from prediction mathematics so cost optimisation can change without pretending the football model changed.

## 11. Release manifest

Every promoted release should eventually include a machine-readable manifest containing all canonical versions, champion artifacts, code commit and evaluation-report references.

## 12. No unversioned magic constants

Any constant affecting prediction, calibration, quality scoring, freshness, de-vig, actionability or cost routing belongs to a versioned configuration/specification and must not exist as unexplained inline magic number.
