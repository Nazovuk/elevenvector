CREATE TABLE player_impact_snapshots (
    id UUID PRIMARY KEY,
    player_id UUID NOT NULL REFERENCES players(id),
    team_id UUID NOT NULL REFERENCES teams(id),
    as_of TIMESTAMPTZ NOT NULL,
    role_group TEXT NOT NULL CHECK (role_group IN ('GK', 'CB', 'FB_WB', 'DM', 'CM', 'AM_W', 'ST', 'UNKNOWN')),
    attack_impact NUMERIC(18,12),
    defence_impact NUMERIC(18,12),
    goalkeeper_impact NUMERIC(18,12),
    sample_count INTEGER NOT NULL CHECK (sample_count >= 0),
    effective_minutes NUMERIC(18,6) NOT NULL CHECK (effective_minutes >= 0),
    effective_sample_size NUMERIC(18,8) NOT NULL CHECK (effective_sample_size >= 0),
    shrinkage_weight NUMERIC(12,10) NOT NULL CHECK (shrinkage_weight BETWEEN 0 AND 1),
    shrinkage_state TEXT NOT NULL CHECK (shrinkage_state IN ('STRONG', 'PARTIAL', 'LIGHT', 'UNAVAILABLE')),
    quality_state TEXT NOT NULL CHECK (quality_state IN ('HIGH', 'MODERATE', 'LOW', 'UNAVAILABLE')),
    uncertainty NUMERIC(18,12) CHECK (uncertainty IS NULL OR uncertainty >= 0),
    impact_policy_version TEXT NOT NULL CHECK (btrim(impact_policy_version) <> ''),
    provenance JSONB NOT NULL,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT player_impact_has_signal CHECK (
        quality_state = 'UNAVAILABLE'
        OR attack_impact IS NOT NULL OR defence_impact IS NOT NULL OR goalkeeper_impact IS NOT NULL
    )
);

CREATE INDEX player_impact_by_player_cutoff
    ON player_impact_snapshots (player_id, as_of DESC);

CREATE TABLE player_availability_observations (
    id UUID PRIMARY KEY,
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    team_id UUID NOT NULL REFERENCES teams(id),
    player_id UUID NOT NULL REFERENCES players(id),
    availability_state TEXT NOT NULL CHECK (availability_state IN (
        'AVAILABLE', 'LIKELY_AVAILABLE', 'QUESTIONABLE', 'DOUBTFUL', 'RETURNING',
        'OUT_INJURY', 'OUT_SUSPENSION', 'OUT_OTHER', 'UNREGISTERED', 'UNKNOWN'
    )),
    probability_available NUMERIC(12,10) CHECK (
        probability_available IS NULL OR probability_available BETWEEN 0 AND 1
    ),
    evidence_state TEXT NOT NULL CHECK (evidence_state IN (
        'OBSERVED', 'ESTIMATED', 'CONFLICTED', 'STALE', 'MISSING_NOT_YET_AVAILABLE',
        'UNRESOLVED_IDENTITY'
    )),
    source_tier TEXT NOT NULL CHECK (source_tier IN (
        'A_PRIMARY_AUTHORITY', 'B_STRUCTURED_PROVIDER', 'C_REPUTABLE_SECONDARY',
        'D_LOW_ASSURANCE', 'LOCAL_DERIVATION'
    )),
    source_provider TEXT NOT NULL CHECK (btrim(source_provider) <> ''),
    source_record_id TEXT,
    observed_at TIMESTAMPTZ NOT NULL,
    effective_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ,
    reason TEXT,
    is_fixture_confirmed BOOLEAN NOT NULL DEFAULT FALSE,
    availability_policy_version TEXT NOT NULL CHECK (btrim(availability_policy_version) <> ''),
    provenance JSONB NOT NULL,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT availability_expiry_ordered CHECK (
        expires_at IS NULL OR expires_at > observed_at
    ),
    CONSTRAINT deterministic_out_probability CHECK (
        availability_state NOT IN ('OUT_INJURY', 'OUT_SUSPENSION', 'OUT_OTHER', 'UNREGISTERED')
        OR probability_available = 0
    ),
    CONSTRAINT unknown_availability_not_invented CHECK (
        availability_state <> 'UNKNOWN' OR probability_available IS NULL
    )
);

CREATE INDEX availability_by_fixture_team_time
    ON player_availability_observations (fixture_id, team_id, observed_at DESC);

CREATE TABLE expected_xi_snapshots (
    id UUID PRIMARY KEY,
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    team_id UUID NOT NULL REFERENCES teams(id),
    prediction_timestamp TIMESTAMPTZ NOT NULL,
    prediction_stage TEXT NOT NULL CHECK (
        prediction_stage IN ('EARLY', 'PRE_XI', 'CONFIRMED_XI', 'FINAL_PRE_KICKOFF')
    ),
    confirmation_state TEXT NOT NULL CHECK (
        confirmation_state IN ('PROJECTED', 'LIKELY', 'CONFIRMED', 'UNAVAILABLE')
    ),
    evidence_observed_at TIMESTAMPTZ,
    expected_strength_attack NUMERIC(18,12),
    expected_strength_defence NUMERIC(18,12),
    expected_strength_gk NUMERIC(18,12),
    baseline_strength_attack NUMERIC(18,12),
    baseline_strength_defence NUMERIC(18,12),
    baseline_strength_gk NUMERIC(18,12),
    delta_xi_attack NUMERIC(18,12),
    delta_xi_defence NUMERIC(18,12),
    delta_xi_gk NUMERIC(18,12),
    expected_starter_changes NUMERIC(12,8) CHECK (
        expected_starter_changes IS NULL OR expected_starter_changes BETWEEN 0 AND 11
    ),
    xi_continuity NUMERIC(12,10) CHECK (xi_continuity IS NULL OR xi_continuity BETWEEN 0 AND 1),
    expected_minutes_retained NUMERIC(12,10) CHECK (
        expected_minutes_retained IS NULL OR expected_minutes_retained BETWEEN 0 AND 1
    ),
    lineup_entropy NUMERIC(12,10) CHECK (lineup_entropy IS NULL OR lineup_entropy BETWEEN 0 AND 1),
    quality_state TEXT NOT NULL CHECK (quality_state IN ('HIGH', 'MODERATE', 'LOW', 'UNAVAILABLE')),
    missingness JSONB NOT NULL,
    provenance JSONB NOT NULL,
    player_impact_policy_version TEXT NOT NULL CHECK (btrim(player_impact_policy_version) <> ''),
    availability_policy_version TEXT NOT NULL CHECK (btrim(availability_policy_version) <> ''),
    expected_xi_policy_version TEXT NOT NULL CHECK (btrim(expected_xi_policy_version) <> ''),
    rotation_schema_version TEXT NOT NULL CHECK (btrim(rotation_schema_version) <> ''),
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT xi_evidence_before_prediction CHECK (
        evidence_observed_at IS NULL OR evidence_observed_at <= prediction_timestamp
    ),
    CONSTRAINT confirmed_xi_stage_coherent CHECK (
        confirmation_state <> 'CONFIRMED'
        OR prediction_stage IN ('CONFIRMED_XI', 'FINAL_PRE_KICKOFF')
    ),
    CONSTRAINT xi_delta_components_coherent CHECK (
        (delta_xi_attack IS NULL OR (expected_strength_attack IS NOT NULL AND baseline_strength_attack IS NOT NULL))
        AND (delta_xi_defence IS NULL OR (expected_strength_defence IS NOT NULL AND baseline_strength_defence IS NOT NULL))
        AND (delta_xi_gk IS NULL OR (expected_strength_gk IS NOT NULL AND baseline_strength_gk IS NOT NULL))
    )
);

CREATE INDEX expected_xi_by_fixture_team_time
    ON expected_xi_snapshots (fixture_id, team_id, prediction_timestamp DESC);

CREATE TABLE expected_xi_players (
    id UUID PRIMARY KEY,
    xi_snapshot_id UUID NOT NULL REFERENCES expected_xi_snapshots(id),
    player_id UUID NOT NULL REFERENCES players(id),
    player_impact_snapshot_id UUID REFERENCES player_impact_snapshots(id),
    role_group TEXT NOT NULL CHECK (role_group IN ('GK', 'CB', 'FB_WB', 'DM', 'CM', 'AM_W', 'ST', 'UNKNOWN')),
    availability_state TEXT NOT NULL CHECK (availability_state IN (
        'AVAILABLE', 'LIKELY_AVAILABLE', 'QUESTIONABLE', 'DOUBTFUL', 'RETURNING',
        'OUT_INJURY', 'OUT_SUSPENSION', 'OUT_OTHER', 'UNREGISTERED', 'UNKNOWN'
    )),
    probability_available NUMERIC(12,10) CHECK (
        probability_available IS NULL OR probability_available BETWEEN 0 AND 1
    ),
    probability_start_given_available NUMERIC(12,10) CHECK (
        probability_start_given_available IS NULL OR probability_start_given_available BETWEEN 0 AND 1
    ),
    probability_start NUMERIC(12,10) CHECK (
        probability_start IS NULL OR probability_start BETWEEN 0 AND 1
    ),
    probability_bench_appearance NUMERIC(12,10) CHECK (
        probability_bench_appearance IS NULL OR probability_bench_appearance BETWEEN 0 AND 1
    ),
    expected_minutes NUMERIC(12,6) CHECK (expected_minutes IS NULL OR expected_minutes BETWEEN 0 AND 120),
    baseline_start_share NUMERIC(12,10) CHECK (
        baseline_start_share IS NULL OR baseline_start_share BETWEEN 0 AND 1
    ),
    baseline_minutes NUMERIC(12,6) CHECK (baseline_minutes IS NULL OR baseline_minutes BETWEEN 0 AND 120),
    attack_impact NUMERIC(18,12),
    defence_impact NUMERIC(18,12),
    goalkeeper_impact NUMERIC(18,12),
    sample_count INTEGER NOT NULL CHECK (sample_count >= 0),
    quality_state TEXT NOT NULL CHECK (quality_state IN ('HIGH', 'MODERATE', 'LOW', 'UNAVAILABLE')),
    source_stage TEXT NOT NULL CHECK (
        source_stage IN ('HISTORICAL_BASELINE', 'PROJECTED', 'LIKELY', 'CONFIRMED', 'UNAVAILABLE')
    ),
    provenance JSONB NOT NULL,
    content_hash TEXT NOT NULL CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT expected_xi_player_unique UNIQUE (xi_snapshot_id, player_id),
    CONSTRAINT expected_xi_player_hash_unique UNIQUE (xi_snapshot_id, content_hash),
    CONSTRAINT expected_start_composition CHECK (
        probability_start IS NULL OR probability_available IS NOT NULL
    )
);

CREATE TABLE prediction_xi_adjustments (
    id UUID PRIMARY KEY,
    prediction_snapshot_id UUID NOT NULL UNIQUE REFERENCES prediction_snapshots(id),
    baseline_prediction_snapshot_id UUID REFERENCES prediction_snapshots(id),
    home_xi_snapshot_id UUID NOT NULL REFERENCES expected_xi_snapshots(id),
    away_xi_snapshot_id UUID NOT NULL REFERENCES expected_xi_snapshots(id),
    adjustment_policy_version TEXT NOT NULL CHECK (btrim(adjustment_policy_version) <> ''),
    baseline_lambdas JSONB NOT NULL,
    adjusted_lambdas JSONB NOT NULL,
    log_intensity_adjustments JSONB NOT NULL,
    ablation_eligibility TEXT NOT NULL CHECK (
        ablation_eligibility IN ('ELIGIBLE', 'INSUFFICIENT_EVIDENCE', 'TIMESTAMP_INELIGIBLE')
    ),
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT xi_prediction_not_self_baseline CHECK (
        baseline_prediction_snapshot_id IS NULL OR baseline_prediction_snapshot_id <> prediction_snapshot_id
    )
);

CREATE FUNCTION prevent_m10_immutable_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER player_impact_snapshots_immutable BEFORE UPDATE OR DELETE ON player_impact_snapshots
FOR EACH ROW EXECUTE FUNCTION prevent_m10_immutable_mutation();
CREATE TRIGGER player_availability_observations_immutable BEFORE UPDATE OR DELETE ON player_availability_observations
FOR EACH ROW EXECUTE FUNCTION prevent_m10_immutable_mutation();
CREATE TRIGGER expected_xi_snapshots_immutable BEFORE UPDATE OR DELETE ON expected_xi_snapshots
FOR EACH ROW EXECUTE FUNCTION prevent_m10_immutable_mutation();
CREATE TRIGGER expected_xi_players_immutable BEFORE UPDATE OR DELETE ON expected_xi_players
FOR EACH ROW EXECUTE FUNCTION prevent_m10_immutable_mutation();
CREATE TRIGGER prediction_xi_adjustments_immutable BEFORE UPDATE OR DELETE ON prediction_xi_adjustments
FOR EACH ROW EXECUTE FUNCTION prevent_m10_immutable_mutation();

CREATE FUNCTION validate_m10_xi_snapshot() RETURNS trigger AS $$
DECLARE
    fixture_kickoff TIMESTAMPTZ;
    home_team UUID;
    away_team UUID;
BEGIN
    SELECT kickoff_at, home_team_id, away_team_id
      INTO STRICT fixture_kickoff, home_team, away_team
    FROM fixtures WHERE id = NEW.fixture_id;
    IF NEW.team_id NOT IN (home_team, away_team) THEN
        RAISE EXCEPTION 'XI team is not part of fixture';
    END IF;
    IF NEW.prediction_timestamp > fixture_kickoff THEN
        RAISE EXCEPTION 'XI snapshot cannot use a post-kickoff prediction timestamp';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expected_xi_snapshot_integrity BEFORE INSERT ON expected_xi_snapshots
FOR EACH ROW EXECUTE FUNCTION validate_m10_xi_snapshot();

CREATE FUNCTION validate_m10_availability() RETURNS trigger AS $$
DECLARE
    fixture_kickoff TIMESTAMPTZ;
    home_team UUID;
    away_team UUID;
BEGIN
    SELECT fixture.kickoff_at, fixture.home_team_id, fixture.away_team_id
      INTO STRICT fixture_kickoff, home_team, away_team
    FROM fixtures AS fixture WHERE fixture.id = NEW.fixture_id;
    IF NEW.team_id NOT IN (home_team, away_team) THEN
        RAISE EXCEPTION 'availability team is not part of fixture';
    END IF;
    IF NEW.observed_at > fixture_kickoff THEN
        RAISE EXCEPTION 'availability evidence cannot be first observed after kickoff';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER player_availability_integrity
BEFORE INSERT ON player_availability_observations
FOR EACH ROW EXECUTE FUNCTION validate_m10_availability();

CREATE FUNCTION validate_m10_xi_player() RETURNS trigger AS $$
DECLARE
    impact_player UUID;
BEGIN
    IF NEW.player_impact_snapshot_id IS NOT NULL THEN
        SELECT player_id INTO STRICT impact_player
        FROM player_impact_snapshots WHERE id = NEW.player_impact_snapshot_id;
        IF impact_player <> NEW.player_id THEN
            RAISE EXCEPTION 'XI player impact identity mismatch';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expected_xi_player_integrity BEFORE INSERT ON expected_xi_players
FOR EACH ROW EXECUTE FUNCTION validate_m10_xi_player();

CREATE FUNCTION validate_m10_prediction_link() RETURNS trigger AS $$
DECLARE
    prediction_fixture UUID;
    prediction_stage TEXT;
    prediction_time TIMESTAMPTZ;
    baseline_fixture UUID;
    baseline_time TIMESTAMPTZ;
    home_fixture UUID;
    away_fixture UUID;
    home_stage TEXT;
    away_stage TEXT;
    home_time TIMESTAMPTZ;
    away_time TIMESTAMPTZ;
BEGIN
    SELECT prediction.fixture_id, prediction.prediction_stage, prediction.prediction_timestamp
      INTO STRICT prediction_fixture, prediction_stage, prediction_time
    FROM prediction_snapshots AS prediction WHERE prediction.id = NEW.prediction_snapshot_id;
    SELECT xi.fixture_id, xi.prediction_stage, xi.prediction_timestamp
      INTO STRICT home_fixture, home_stage, home_time
    FROM expected_xi_snapshots AS xi WHERE xi.id = NEW.home_xi_snapshot_id;
    SELECT xi.fixture_id, xi.prediction_stage, xi.prediction_timestamp
      INTO STRICT away_fixture, away_stage, away_time
    FROM expected_xi_snapshots AS xi WHERE xi.id = NEW.away_xi_snapshot_id;
    IF prediction_fixture <> home_fixture OR prediction_fixture <> away_fixture THEN
        RAISE EXCEPTION 'prediction and XI fixture mismatch';
    END IF;
    IF prediction_stage <> home_stage OR prediction_stage <> away_stage THEN
        RAISE EXCEPTION 'prediction and XI stage mismatch';
    END IF;
    IF prediction_time <> home_time OR prediction_time <> away_time THEN
        RAISE EXCEPTION 'prediction and XI cutoff mismatch';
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

CREATE TRIGGER prediction_xi_adjustment_integrity BEFORE INSERT ON prediction_xi_adjustments
FOR EACH ROW EXECUTE FUNCTION validate_m10_prediction_link();
