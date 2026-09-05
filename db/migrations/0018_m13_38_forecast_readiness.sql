-- Compact immutable feature facts. Owned local snapshots need not upload full payloads.
CREATE TABLE fixture_feature_readiness (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    kickoff_at TIMESTAMPTZ NOT NULL,
    competition_id UUID NOT NULL REFERENCES competitions(id),
    home_team_id UUID NOT NULL REFERENCES teams(id),
    away_team_id UUID NOT NULL REFERENCES teams(id),
    prediction_stage TEXT NOT NULL,
    evidence_cutoff TIMESTAMPTZ NOT NULL,
    feature_hash TEXT NOT NULL CHECK (length(feature_hash) = 64),
    source_snapshot_hash TEXT,
    policy_version TEXT NOT NULL CHECK (policy_version = 'forecast-readiness-v1.0.0'),
    data_class TEXT NOT NULL,
    home_history_count INTEGER CHECK (home_history_count >= 0),
    away_history_count INTEGER CHECK (away_history_count >= 0),
    core_ready BOOLEAN NOT NULL,
    priors_ready BOOLEAN NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (evidence_cutoff < kickoff_at),
    CHECK (evidence_cutoff <= created_at),
    UNIQUE (fixture_id, prediction_stage, feature_hash, kickoff_at)
);
CREATE INDEX fixture_readiness_current ON fixture_feature_readiness
    (fixture_id, prediction_stage, evidence_cutoff DESC, created_at DESC);
CREATE TRIGGER fixture_readiness_immutable BEFORE UPDATE OR DELETE
    ON fixture_feature_readiness FOR EACH ROW EXECUTE FUNCTION prevent_feature_snapshot_mutation();

-- Forecast presence and registry mode are handled before this unavailable-only classifier.
-- Finite exclusion precedes generic scope rejection so its precise cause is reachable.
CREATE FUNCTION forecast_blocker_v1(
    stage_open BOOLEAN, feature_present BOOLEAN, home_count INTEGER, away_count INTEGER,
    core_ready BOOLEAN, data_class TEXT, priors_ready BOOLEAN,
    artifact_present BOOLEAN, finite_excluded BOOLEAN, competition_member BOOLEAN,
    home_member BOOLEAN, away_member BOOLEAN
) RETURNS TEXT LANGUAGE SQL IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE
        WHEN NOT stage_open THEN 'STAGE_WINDOW_CLOSED'
        WHEN NOT feature_present THEN 'FEATURE_SNAPSHOT_UNAVAILABLE'
        WHEN home_count = 0 AND away_count = 0 THEN 'TEAM_HISTORY_UNAVAILABLE_BOTH'
        WHEN home_count = 0 THEN 'TEAM_HISTORY_UNAVAILABLE_HOME'
        WHEN away_count = 0 THEN 'TEAM_HISTORY_UNAVAILABLE_AWAY'
        WHEN home_count IS NULL OR away_count IS NULL THEN 'HISTORY_STATE_UNAVAILABLE'
        WHEN NOT core_ready THEN 'TEAM_HISTORY_INSUFFICIENT'
        WHEN data_class = 'MODEL_DEGRADED' THEN 'MODEL_DEGRADED'
        WHEN NOT priors_ready THEN 'COMPETITION_PRIOR_UNAVAILABLE'
        WHEN NOT artifact_present THEN 'NO_COMPATIBLE_SHADOW_ARTIFACT'
        WHEN finite_excluded THEN 'FINITE_SUPPORT_COMPETITION_EXCLUDED'
        WHEN NOT competition_member THEN 'ARTIFACT_COMPETITION_SCOPE_INCOMPATIBLE'
        WHEN NOT home_member OR NOT away_member THEN 'ARTIFACT_TEAM_SCOPE_INCOMPATIBLE'
        ELSE 'FORECAST_NOT_CAPTURED'
    END
$$;
