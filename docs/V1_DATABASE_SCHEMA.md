# ElevenVector V1 Canonical Database Schema

**Status:** Implementation blueprint

## Objective

Define the minimum canonical relational schema required for identity integrity, historical reproducibility, local-first features, immutable predictions, market snapshots and cost observability.

This is a logical Postgres-compatible schema. Exact SQL migrations may refine names/indexes but must preserve semantics.

## 1. Identity tables

### competitions
- `id` UUID/ULID
- canonical name
- country/association
- tier/type
- coverage status
- created_at/updated_at

### competition_seasons
- `id`
- `competition_id`
- season label/year
- start/end dates
- format metadata JSON

### teams
- `id`
- canonical name
- country
- team class (`SENIOR_MEN`, `WOMEN`, `RESERVE`, `YOUTH`, etc.)
- active flag

### players
- `id`
- canonical full name
- date_of_birth nullable
- nationality nullable
- primary role nullable

### fixtures
- `id`
- `competition_season_id`
- home_team_id
- away_team_id
- kickoff_at
- fixture status
- round/stage
- venue_id nullable
- reschedule lineage fields

### provider_entity_mappings
- `id`
- provider
- entity_type
- provider_entity_id
- canonical_entity_id
- mapping_state
- confidence
- mapping_version
- evidence JSON
- valid_from/valid_to

Unique constraints prevent one active provider identity mapping to conflicting canonical entities.

## 2. Raw/acquisition evidence

### provider_requests
- `id`
- provider
- endpoint/request fingerprint
- requested_at
- completed_at
- HTTP/result state
- quota headers JSON
- usage ledger ID nullable
- response hash
- raw payload retention reference nullable

### canonical_observations
Generic versioned observation envelope:
- `id`
- entity_type/entity_id
- feature_key
- observed_for_at nullable
- value JSONB
- state
- provider/source
- provider_updated_at nullable
- observed_at
- authority_class
- freshness_class
- identity_integrity
- schema_version
- raw_reference nullable

Use specialised typed tables for high-volume domains while preserving this observation model semantically.

## 3. Match history tables

### fixture_results
- fixture_id
- home_score
- away_score
- result_status
- provider/source metadata
- observed_at/version

### team_match_statistics
- fixture_id
- team_id
- stat_key
- numeric_value nullable
- display/raw value nullable
- provider/source
- observed_at
- methodology/version nullable

Index by `(team_id, fixture_id, stat_key)`.

### fixture_lineups
- fixture_id
- team_id
- formation nullable
- lineup_status (`PROJECTED`, `CONFIRMED`)
- observed_at
- source/provider

### fixture_lineup_players
- lineup_id
- player_id
- role/position
- shirt number nullable
- starter flag
- row/order metadata nullable

### player_match_statistics
- fixture_id
- team_id
- player_id
- minutes
- position
- starter/substitute flags
- rating nullable
- metric JSONB or typed high-value metrics
- provider/source
- observed_at

## 4. Player/squad state

### team_player_memberships
- team_id
- player_id
- valid_from/valid_to
- membership/registration state
- source metadata

### player_availability_observations
- player_id
- fixture_id nullable
- team_id
- availability state
- reason/type nullable
- from/to dates nullable
- suspension/injury/context metadata
- source/provider
- observed_at
- confidence

### player_market_value_observations
Optional modelling/context evidence with date/source; never direct probability.

## 5. Market tables

### bookmaker_events
Maps canonical fixture to provider bookmaker event IDs.

### market_quote_snapshots
- `id`
- fixture_id
- bookmaker
- market key
- line nullable
- outcome key
- decimal_odds
- provider
- provider_event_id
- provider_updated_at nullable
- observed_at
- quote_freshness_state
- identity_integrity

Unique/dedupe fingerprint should allow multiple timestamps but prevent duplicate identical snapshots.

### market_assessments
- quote_snapshot_id
- prediction_snapshot_id
- de-vig version/method
- raw implied probability
- fair market probability
- point edge
- conservative edge nullable
- EV
- conservative EV nullable
- BAQ
- blockers/warnings
- policy version

## 6. Feature layer

### feature_snapshots
- `id`
- fixture_id
- prediction_timestamp
- prediction_stage
- feature_schema_version
- data_contract_version
- acquisition mode
- FEQ
- feature payload JSONB or normalised materialisation reference
- content hash
- created_at

Immutable once used by a prediction.

### team_state_snapshots
Materialised state for efficient inference:
- team_id
- competition/context key
- state_at
- model/feature version
- Elo/result strength
- attack latent
- defence latent
- home/away components
- uncertainty/sample metadata

## 7. Model/training tables

### model_artifacts
- `id`
- model_version
- artifact URI/path
- training_cutoff
- training_data_fingerprint
- hyperparameters JSONB
- code_commit_sha
- created_at
- state (`RESEARCH`, `CHALLENGER`, `CHAMPION`, `RETIRED`)

### calibration_artifacts
- `id`
- calibration_version
- compatible model artifact/version
- market/stage/data class
- artifact reference
- training/evaluation metadata

### champion_registry
- model/data class/market scope
- model_artifact_id
- calibration_artifact_id
- promoted_at
- evaluation report reference

## 8. Prediction tables

### prediction_snapshots
- `id`
- fixture_id
- feature_snapshot_id
- model_artifact_id
- calibration_artifact_id nullable
- prediction_timestamp
- stage
- raw probabilities JSONB
- calibrated probabilities JSONB
- lambda_home/lambda_away nullable
- score_matrix reference/compact representation
- model confidence
- FEQ
- diagnostics JSONB
- code_commit_sha
- all relevant version IDs

Immutable.

### decision_snapshots
- `id`
- fixture_id
- prediction_snapshot_id
- market_assessment_id nullable
- decision state (`WATCH`, `CANDIDATE`, `ACTIONABLE`, `PASS`, etc.)
- reason codes
- ranking features
- decision_policy_version
- created_at

### daily_rankings
- date
- ranking version
- ordered decision snapshot IDs
- generated_at

## 9. Cost/usage tables

### cost_catalogue
Versioned price/credit definitions described in cost architecture.

### usage_ledger
- operation ID
- fixture ID nullable
- provider/service/model
- endpoint/reason
- cache status
- estimated units/cost
- actual units/cost nullable
- currency
- pricing version
- quota before/after JSON
- approval mode
- timestamp

### quota_state
Optional cached provider quota snapshots where observable.

## 10. Job tables

### jobs
- id
- job type
- scope JSONB
- state
- requested_at/started_at/completed_at
- acquisition mode
- cost policy version
- error summary

### job_operations
Links jobs to provider requests, feature/prediction outputs and usage ledger.

## 11. Shadow evaluation

### evaluation_outcomes
- fixture_id
- final result
- settlement-compatible market outcomes
- joined_at

Historical prediction snapshots are never mutated when outcome arrives.

### evaluation_metrics
Versioned aggregate reports may be persisted or generated from immutable snapshots.

## 12. Indexing priorities

High-value indexes include:
- fixtures by kickoff/date/competition;
- fixtures by team + kickoff;
- provider mappings by provider/entity/provider ID;
- observations by entity/feature/observed_at;
- statistics by team/player + fixture/date;
- quotes by fixture/market/bookmaker/observed_at;
- feature/prediction snapshots by fixture/stage/timestamp;
- usage ledger by provider/date.

## 13. Data integrity constraints

- home team != away team;
- probability values within [0,1];
- calibrated 1X2 sums approximately 1 at application validation layer;
- decimal odds > 1 where valid market convention applies;
- prediction snapshot references compatible model/calibration versions;
- no active duplicate provider mapping conflicts;
- immutable snapshot rows changed only by explicit corrective lineage, never ordinary updates.

## 14. Storage economy

Do not persist large duplicated score matrices if they can be compactly encoded/reconstructed from a frozen prediction artifact; however preserve enough information for exact reproduction/audit.

Raw provider payload retention follows licensing policy and should not be duplicated across relational tables.

## 15. Migration sequence

Recommended first migrations:
1. canonical identity + provider mappings;
2. fixtures/results/statistics/lineups;
3. quotes/provider requests/usage ledger;
4. feature/model/prediction snapshots;
5. decisions/rankings/jobs;
6. player/availability depth as implementation reaches those modules.
