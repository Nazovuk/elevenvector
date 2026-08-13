CREATE TABLE fixture_context_observations (
    id UUID PRIMARY KEY,
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    observed_at TIMESTAMPTZ NOT NULL,
    evidence_state TEXT NOT NULL CHECK (evidence_state IN (
        'OBSERVED', 'DERIVED', 'CONFLICTED', 'STALE', 'MISSING_NOT_YET_AVAILABLE',
        'UNRESOLVED_IDENTITY'
    )),
    source_tier TEXT NOT NULL CHECK (source_tier IN (
        'A_PRIMARY_AUTHORITY', 'B_STRUCTURED_PROVIDER', 'C_REPUTABLE_SECONDARY',
        'D_LOW_ASSURANCE', 'LOCAL_DERIVATION'
    )),
    source_provider TEXT NOT NULL CHECK (btrim(source_provider) <> ''),
    source_record_id TEXT,
    competition_state TEXT CHECK (competition_state IS NULL OR competition_state IN (
        'REGULAR_LEAGUE', 'CUP', 'KNOCKOUT', 'FIRST_LEG', 'SECOND_LEG',
        'QUALIFICATION', 'FINAL', 'PLAYOFF', 'UNKNOWN'
    )),
    tie_id TEXT,
    leg_number SMALLINT CHECK (leg_number IS NULL OR leg_number IN (1, 2)),
    away_goals_rule BOOLEAN,
    neutral_venue_state TEXT NOT NULL DEFAULT 'UNKNOWN' CHECK (
        neutral_venue_state IN ('TRUE', 'FALSE', 'UNKNOWN')
    ),
    context_evidence_schema_version TEXT NOT NULL CHECK (
        btrim(context_evidence_schema_version) <> ''
    ),
    provenance JSONB NOT NULL,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT context_leg_requires_tie CHECK (
        leg_number IS NULL OR (tie_id IS NOT NULL AND btrim(tie_id) <> '')
    )
);

CREATE INDEX fixture_context_evidence_by_fixture_cutoff
    ON fixture_context_observations (fixture_id, observed_at DESC);
CREATE INDEX fixture_context_evidence_by_tie_cutoff
    ON fixture_context_observations (tie_id, leg_number, observed_at DESC)
    WHERE tie_id IS NOT NULL;

CREATE TABLE manager_regime_observations (
    id UUID PRIMARY KEY,
    team_id UUID NOT NULL REFERENCES teams(id),
    manager_key TEXT NOT NULL CHECK (btrim(manager_key) <> ''),
    effective_from TIMESTAMPTZ NOT NULL,
    effective_to TIMESTAMPTZ,
    observed_at TIMESTAMPTZ NOT NULL,
    evidence_state TEXT NOT NULL CHECK (evidence_state IN (
        'OBSERVED', 'DERIVED', 'CONFLICTED', 'STALE', 'UNRESOLVED_IDENTITY'
    )),
    source_tier TEXT NOT NULL CHECK (source_tier IN (
        'A_PRIMARY_AUTHORITY', 'B_STRUCTURED_PROVIDER', 'C_REPUTABLE_SECONDARY',
        'D_LOW_ASSURANCE', 'LOCAL_DERIVATION'
    )),
    source_provider TEXT NOT NULL CHECK (btrim(source_provider) <> ''),
    source_record_id TEXT,
    manager_regime_schema_version TEXT NOT NULL CHECK (
        btrim(manager_regime_schema_version) <> ''
    ),
    provenance JSONB NOT NULL,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT manager_regime_effective_dates_ordered CHECK (
        effective_to IS NULL OR effective_to > effective_from
    )
);

CREATE INDEX manager_regime_by_team_effective_cutoff
    ON manager_regime_observations (team_id, effective_from DESC, observed_at DESC);

CREATE TABLE fixture_weather_observations (
    id UUID PRIMARY KEY,
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    observed_at TIMESTAMPTZ NOT NULL,
    forecast_for TIMESTAMPTZ NOT NULL,
    temperature_c NUMERIC(8,3),
    precipitation_mm NUMERIC(10,3) CHECK (
        precipitation_mm IS NULL OR precipitation_mm >= 0
    ),
    wind_kph NUMERIC(10,3) CHECK (wind_kph IS NULL OR wind_kph >= 0),
    severe_weather_flag BOOLEAN,
    evidence_state TEXT NOT NULL CHECK (evidence_state IN (
        'OBSERVED', 'DERIVED', 'CONFLICTED', 'STALE', 'MISSING_NOT_YET_AVAILABLE',
        'UNRESOLVED_IDENTITY'
    )),
    source_tier TEXT NOT NULL CHECK (source_tier IN (
        'A_PRIMARY_AUTHORITY', 'B_STRUCTURED_PROVIDER', 'C_REPUTABLE_SECONDARY',
        'D_LOW_ASSURANCE', 'LOCAL_DERIVATION'
    )),
    source_provider TEXT NOT NULL CHECK (btrim(source_provider) <> ''),
    source_record_id TEXT,
    weather_schema_version TEXT NOT NULL CHECK (btrim(weather_schema_version) <> ''),
    provenance JSONB NOT NULL,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX fixture_weather_by_fixture_cutoff
    ON fixture_weather_observations (fixture_id, observed_at DESC);

CREATE TABLE fixture_context_snapshots (
    id UUID PRIMARY KEY,
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    prediction_timestamp TIMESTAMPTZ NOT NULL,
    prediction_stage TEXT NOT NULL CHECK (
        prediction_stage IN ('EARLY', 'PRE_XI', 'CONFIRMED_XI', 'FINAL_PRE_KICKOFF')
    ),
    context_schema_version TEXT NOT NULL CHECK (btrim(context_schema_version) <> ''),
    context_policy_version TEXT NOT NULL CHECK (btrim(context_policy_version) <> ''),
    competition_state TEXT NOT NULL CHECK (competition_state IN (
        'REGULAR_LEAGUE', 'CUP', 'KNOCKOUT', 'FIRST_LEG', 'SECOND_LEG',
        'QUALIFICATION', 'FINAL', 'PLAYOFF', 'UNKNOWN'
    )),
    leg_number SMALLINT CHECK (leg_number IS NULL OR leg_number IN (1, 2)),
    aggregate_state TEXT NOT NULL CHECK (aggregate_state IN (
        'NOT_APPLICABLE', 'FIRST_LEG', 'AVAILABLE', 'INCOMPLETE', 'UNKNOWN'
    )),
    aggregate_home_goals SMALLINT CHECK (
        aggregate_home_goals IS NULL OR aggregate_home_goals >= 0
    ),
    aggregate_away_goals SMALLINT CHECK (
        aggregate_away_goals IS NULL OR aggregate_away_goals >= 0
    ),
    aggregate_home_difference SMALLINT,
    aggregate_away_difference SMALLINT,
    away_goals_rule BOOLEAN,
    qualification_state TEXT NOT NULL CHECK (qualification_state IN (
        'HOME_LEADS', 'AWAY_LEADS', 'TIED', 'NOT_APPLICABLE', 'UNKNOWN'
    )),
    neutral_venue_state TEXT NOT NULL CHECK (
        neutral_venue_state IN ('TRUE', 'FALSE', 'UNKNOWN')
    ),
    rest_context JSONB NOT NULL,
    adjacent_fixture_pressure JSONB NOT NULL,
    home_manager_regime JSONB NOT NULL,
    away_manager_regime JSONB NOT NULL,
    weather_state JSONB NOT NULL,
    context_quality JSONB NOT NULL,
    missingness_metadata JSONB NOT NULL,
    provenance JSONB NOT NULL,
    evidence_cutoff TIMESTAMPTZ NOT NULL,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT context_snapshot_cutoff_matches_prediction CHECK (
        evidence_cutoff = prediction_timestamp
    ),
    CONSTRAINT aggregate_perspective_coherent CHECK (
        (aggregate_home_goals IS NULL AND aggregate_away_goals IS NULL
            AND aggregate_home_difference IS NULL AND aggregate_away_difference IS NULL)
        OR
        (aggregate_home_goals IS NOT NULL AND aggregate_away_goals IS NOT NULL
            AND aggregate_home_difference = aggregate_home_goals - aggregate_away_goals
            AND aggregate_away_difference = aggregate_away_goals - aggregate_home_goals)
    )
);

CREATE INDEX fixture_context_snapshots_by_fixture_cutoff
    ON fixture_context_snapshots (fixture_id, prediction_timestamp DESC, prediction_stage);

CREATE TABLE prediction_context_adjustments (
    id UUID PRIMARY KEY,
    prediction_snapshot_id UUID NOT NULL UNIQUE REFERENCES prediction_snapshots(id),
    baseline_prediction_snapshot_id UUID REFERENCES prediction_snapshots(id),
    context_snapshot_id UUID NOT NULL REFERENCES fixture_context_snapshots(id),
    context_adjustment_policy_version TEXT NOT NULL CHECK (
        btrim(context_adjustment_policy_version) <> ''
    ),
    baseline_lambdas JSONB NOT NULL,
    adjusted_lambdas JSONB NOT NULL,
    log_intensity_adjustments JSONB NOT NULL,
    ablation_eligibility TEXT NOT NULL CHECK (
        ablation_eligibility IN ('ELIGIBLE', 'INSUFFICIENT_EVIDENCE', 'TIMESTAMP_INELIGIBLE')
    ),
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT context_prediction_not_self_baseline CHECK (
        baseline_prediction_snapshot_id IS NULL
        OR baseline_prediction_snapshot_id <> prediction_snapshot_id
    )
);

CREATE FUNCTION prevent_m11_immutable_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fixture_context_observations_immutable
BEFORE UPDATE OR DELETE ON fixture_context_observations
FOR EACH ROW EXECUTE FUNCTION prevent_m11_immutable_mutation();
CREATE TRIGGER manager_regime_observations_immutable
BEFORE UPDATE OR DELETE ON manager_regime_observations
FOR EACH ROW EXECUTE FUNCTION prevent_m11_immutable_mutation();
CREATE TRIGGER fixture_weather_observations_immutable
BEFORE UPDATE OR DELETE ON fixture_weather_observations
FOR EACH ROW EXECUTE FUNCTION prevent_m11_immutable_mutation();
CREATE TRIGGER fixture_context_snapshots_immutable
BEFORE UPDATE OR DELETE ON fixture_context_snapshots
FOR EACH ROW EXECUTE FUNCTION prevent_m11_immutable_mutation();
CREATE TRIGGER prediction_context_adjustments_immutable
BEFORE UPDATE OR DELETE ON prediction_context_adjustments
FOR EACH ROW EXECUTE FUNCTION prevent_m11_immutable_mutation();

CREATE FUNCTION validate_m11_context_snapshot() RETURNS trigger AS $$
DECLARE
    fixture_kickoff TIMESTAMPTZ;
BEGIN
    SELECT kickoff_at INTO STRICT fixture_kickoff
    FROM fixtures WHERE id = NEW.fixture_id;
    IF NEW.prediction_timestamp > fixture_kickoff THEN
        RAISE EXCEPTION 'context snapshot cannot use a post-kickoff prediction timestamp';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fixture_context_snapshot_integrity
BEFORE INSERT ON fixture_context_snapshots
FOR EACH ROW EXECUTE FUNCTION validate_m11_context_snapshot();

CREATE FUNCTION validate_m11_prediction_link() RETURNS trigger AS $$
DECLARE
    prediction_fixture UUID;
    prediction_stage_value TEXT;
    prediction_time TIMESTAMPTZ;
    baseline_fixture UUID;
    baseline_time TIMESTAMPTZ;
    context_fixture UUID;
    context_stage_value TEXT;
    context_time TIMESTAMPTZ;
BEGIN
    SELECT prediction.fixture_id, prediction.prediction_stage,
           prediction.prediction_timestamp
      INTO STRICT prediction_fixture, prediction_stage_value, prediction_time
    FROM prediction_snapshots AS prediction WHERE prediction.id = NEW.prediction_snapshot_id;
    SELECT context.fixture_id, context.prediction_stage, context.prediction_timestamp
      INTO STRICT context_fixture, context_stage_value, context_time
    FROM fixture_context_snapshots AS context WHERE context.id = NEW.context_snapshot_id;
    IF prediction_fixture <> context_fixture
       OR prediction_stage_value <> context_stage_value
       OR prediction_time <> context_time THEN
        RAISE EXCEPTION 'prediction and context snapshot lifecycle mismatch';
    END IF;
    IF NEW.baseline_prediction_snapshot_id IS NOT NULL THEN
        SELECT baseline.fixture_id, baseline.prediction_timestamp
          INTO STRICT baseline_fixture, baseline_time
        FROM prediction_snapshots AS baseline
        WHERE baseline.id = NEW.baseline_prediction_snapshot_id;
        IF baseline_fixture <> prediction_fixture OR baseline_time > prediction_time THEN
            RAISE EXCEPTION 'baseline prediction lifecycle is incompatible';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER prediction_context_adjustment_integrity
BEFORE INSERT ON prediction_context_adjustments
FOR EACH ROW EXECUTE FUNCTION validate_m11_prediction_link();
