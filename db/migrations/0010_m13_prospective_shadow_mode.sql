CREATE TABLE prospective_scheduler_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_kind TEXT NOT NULL CHECK (run_kind IN ('DISPATCH', 'OUTCOME_JOIN', 'MANUAL')),
    trigger_source TEXT NOT NULL CHECK (trigger_source IN ('VERCEL_CRON', 'CLI', 'MANUAL')),
    scheduled_at TIMESTAMPTZ NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ,
    status TEXT NOT NULL CHECK (status IN ('RUNNING', 'COMPLETED', 'FAILED', 'NO_STAGE_DUE', 'QUOTA_BLOCKED')),
    plan_version TEXT NOT NULL CHECK (btrim(plan_version) <> ''),
    stage_policy JSONB NOT NULL,
    fixtures_considered INTEGER NOT NULL DEFAULT 0 CHECK (fixtures_considered >= 0),
    fixtures_eligible INTEGER NOT NULL DEFAULT 0 CHECK (fixtures_eligible >= 0),
    snapshots_created INTEGER NOT NULL DEFAULT 0 CHECK (snapshots_created >= 0),
    snapshots_skipped INTEGER NOT NULL DEFAULT 0 CHECK (snapshots_skipped >= 0),
    acquisition_requests INTEGER NOT NULL DEFAULT 0 CHECK (acquisition_requests >= 0),
    cache_hits INTEGER NOT NULL DEFAULT 0 CHECK (cache_hits >= 0),
    failures INTEGER NOT NULL DEFAULT 0 CHECK (failures >= 0),
    monetary_cost_gbp NUMERIC(18, 6) NOT NULL DEFAULT 0 CHECK (monetary_cost_gbp >= 0),
    warnings JSONB NOT NULL DEFAULT '[]'::jsonb,
    error_detail TEXT,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT prospective_run_times_ordered CHECK (ended_at IS NULL OR ended_at >= started_at)
);

CREATE INDEX prospective_scheduler_runs_by_started ON prospective_scheduler_runs (started_at DESC);

CREATE TABLE prospective_scheduler_run_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES prospective_scheduler_runs(id),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    stage TEXT NOT NULL CHECK (stage IN ('EARLY', 'PRE_XI', 'CONFIRMED_XI', 'FINAL_PRE_KICKOFF')),
    kickoff_at TIMESTAMPTZ NOT NULL,
    due_at TIMESTAMPTZ NOT NULL,
    safety_cutoff TIMESTAMPTZ NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('DUE', 'NOT_DUE', 'CAPTURED', 'SKIPPED', 'BLOCKED', 'FAILED')),
    reason TEXT NOT NULL CHECK (btrim(reason) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (run_id, fixture_id, stage),
    CONSTRAINT prospective_item_window_ordered CHECK (due_at < safety_cutoff AND safety_cutoff < kickoff_at)
);

CREATE INDEX prospective_run_items_by_fixture ON prospective_scheduler_run_items (fixture_id, stage);

CREATE TABLE prospective_observations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    stage TEXT NOT NULL CHECK (stage IN ('EARLY', 'PRE_XI', 'CONFIRMED_XI', 'FINAL_PRE_KICKOFF')),
    prediction_snapshot_id UUID NOT NULL REFERENCES prediction_snapshots(id),
    market_snapshot_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    decision_snapshot_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    model_artifact_id UUID NOT NULL REFERENCES model_artifacts(id),
    registry_role TEXT NOT NULL CHECK (registry_role IN ('CHAMPION', 'CHALLENGER', 'RESEARCH')),
    data_class TEXT NOT NULL CHECK (data_class IN ('MODEL_RICH', 'MODEL_BROAD', 'MODEL_BASIC', 'MODEL_DEGRADED')),
    created_at TIMESTAMPTZ NOT NULL,
    prediction_cutoff TIMESTAMPTZ NOT NULL,
    kickoff_at TIMESTAMPTZ NOT NULL,
    eligibility_state TEXT NOT NULL CHECK (eligibility_state IN ('ELIGIBLE', 'INELIGIBLE')),
    prospective_valid BOOLEAN NOT NULL,
    invalidation_reason TEXT,
    evidence_cutoff_valid BOOLEAN NOT NULL,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    inserted_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT prospective_observation_validity_reason CHECK (
        (prospective_valid AND invalidation_reason IS NULL)
        OR (NOT prospective_valid AND invalidation_reason IS NOT NULL)
    )
);

CREATE INDEX prospective_observations_by_fixture_stage ON prospective_observations (fixture_id, stage, created_at DESC);
CREATE INDEX prospective_observations_by_evaluation ON prospective_observations (prospective_valid, kickoff_at);

CREATE TABLE prospective_outcomes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    result_id UUID NOT NULL REFERENCES fixture_results(id),
    final_home_goals SMALLINT NOT NULL CHECK (final_home_goals >= 0),
    final_away_goals SMALLINT NOT NULL CHECK (final_away_goals >= 0),
    target_1x2 TEXT NOT NULL CHECK (target_1x2 IN ('HOME', 'DRAW', 'AWAY')),
    target_btts TEXT NOT NULL CHECK (target_btts IN ('YES', 'NO')),
    target_ou25 TEXT NOT NULL CHECK (target_ou25 IN ('OVER', 'UNDER')),
    completed_at TIMESTAMPTZ NOT NULL,
    result_provenance JSONB NOT NULL,
    correction_version INTEGER NOT NULL DEFAULT 1 CHECK (correction_version > 0),
    supersedes_outcome_id UUID REFERENCES prospective_outcomes(id),
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT prospective_outcome_self_supersession CHECK (supersedes_outcome_id IS NULL OR supersedes_outcome_id <> id)
);

CREATE UNIQUE INDEX prospective_outcomes_fixture_result ON prospective_outcomes (fixture_id, result_id);
CREATE INDEX prospective_outcomes_by_fixture ON prospective_outcomes (fixture_id, correction_version DESC, completed_at DESC);

CREATE TABLE prospective_evaluations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    prospective_observation_id UUID NOT NULL REFERENCES prospective_observations(id),
    outcome_id UUID NOT NULL REFERENCES prospective_outcomes(id),
    evaluation_version INTEGER NOT NULL CHECK (evaluation_version > 0),
    valid_for_headline_metrics BOOLEAN NOT NULL,
    invalidation_reason TEXT,
    proper_scores JSONB NOT NULL,
    calibration_diagnostics JSONB NOT NULL,
    market_diagnostics JSONB NOT NULL,
    decision_diagnostics JSONB NOT NULL,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT prospective_evaluation_validity_reason CHECK (
        (valid_for_headline_metrics AND invalidation_reason IS NULL)
        OR (NOT valid_for_headline_metrics AND invalidation_reason IS NOT NULL)
    )
);

CREATE INDEX prospective_evaluations_by_observation ON prospective_evaluations (prospective_observation_id, created_at DESC);

CREATE TABLE prospective_cost_attributions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES prospective_scheduler_runs(id),
    fixture_id UUID REFERENCES fixtures(id),
    stage TEXT CHECK (stage IS NULL OR stage IN ('EARLY', 'PRE_XI', 'CONFIRMED_XI', 'FINAL_PRE_KICKOFF')),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    operation TEXT NOT NULL CHECK (btrim(operation) <> ''),
    request_count INTEGER NOT NULL DEFAULT 0 CHECK (request_count >= 0),
    quota_units NUMERIC(18, 6) NOT NULL DEFAULT 0 CHECK (quota_units >= 0),
    cache_hits INTEGER NOT NULL DEFAULT 0 CHECK (cache_hits >= 0),
    blocked_calls INTEGER NOT NULL DEFAULT 0 CHECK (blocked_calls >= 0),
    monetary_cost_gbp NUMERIC(18, 6) NOT NULL DEFAULT 0 CHECK (monetary_cost_gbp >= 0),
    evidence_domain TEXT NOT NULL CHECK (btrim(evidence_domain) <> ''),
    decision_changed BOOLEAN,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX prospective_cost_by_run_stage ON prospective_cost_attributions (run_id, stage, provider);

CREATE TABLE prospective_stage_deltas (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    model_artifact_id UUID NOT NULL REFERENCES model_artifacts(id),
    from_observation_id UUID NOT NULL REFERENCES prospective_observations(id),
    to_observation_id UUID NOT NULL REFERENCES prospective_observations(id),
    from_stage TEXT NOT NULL,
    to_stage TEXT NOT NULL,
    delta_payload JSONB NOT NULL,
    comparable BOOLEAN NOT NULL,
    incompatibility_reason TEXT,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT prospective_delta_comparability_reason CHECK (
        (comparable AND incompatibility_reason IS NULL)
        OR (NOT comparable AND incompatibility_reason IS NOT NULL)
    )
);

CREATE INDEX prospective_deltas_by_fixture ON prospective_stage_deltas (fixture_id, created_at DESC);

CREATE FUNCTION prevent_m13_immutable_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER prospective_scheduler_runs_immutable BEFORE UPDATE OR DELETE ON prospective_scheduler_runs FOR EACH ROW EXECUTE FUNCTION prevent_m13_immutable_mutation();
CREATE TRIGGER prospective_scheduler_run_items_immutable BEFORE UPDATE OR DELETE ON prospective_scheduler_run_items FOR EACH ROW EXECUTE FUNCTION prevent_m13_immutable_mutation();
CREATE TRIGGER prospective_observations_immutable BEFORE UPDATE OR DELETE ON prospective_observations FOR EACH ROW EXECUTE FUNCTION prevent_m13_immutable_mutation();
CREATE TRIGGER prospective_outcomes_immutable BEFORE UPDATE OR DELETE ON prospective_outcomes FOR EACH ROW EXECUTE FUNCTION prevent_m13_immutable_mutation();
CREATE TRIGGER prospective_evaluations_immutable BEFORE UPDATE OR DELETE ON prospective_evaluations FOR EACH ROW EXECUTE FUNCTION prevent_m13_immutable_mutation();
CREATE TRIGGER prospective_cost_attributions_immutable BEFORE UPDATE OR DELETE ON prospective_cost_attributions FOR EACH ROW EXECUTE FUNCTION prevent_m13_immutable_mutation();
CREATE TRIGGER prospective_stage_deltas_immutable BEFORE UPDATE OR DELETE ON prospective_stage_deltas FOR EACH ROW EXECUTE FUNCTION prevent_m13_immutable_mutation();

CREATE FUNCTION validate_m13_prospective_observation() RETURNS trigger AS $$
DECLARE fixture_kickoff TIMESTAMPTZ;
BEGIN
    SELECT kickoff_at INTO STRICT fixture_kickoff FROM fixtures WHERE id = NEW.fixture_id;
    IF NEW.kickoff_at <> fixture_kickoff THEN RAISE EXCEPTION 'prospective observation kickoff mismatch'; END IF;
    IF NEW.prediction_cutoff <> (SELECT prediction_timestamp FROM prediction_snapshots WHERE id = NEW.prediction_snapshot_id) THEN
        RAISE EXCEPTION 'prospective observation cutoff must equal prediction snapshot timestamp';
    END IF;
    IF NEW.fixture_id <> (SELECT fixture_id FROM prediction_snapshots WHERE id = NEW.prediction_snapshot_id) THEN
        RAISE EXCEPTION 'prospective observation fixture mismatch';
    END IF;
    IF NEW.prediction_cutoff >= fixture_kickoff THEN
        IF NEW.prospective_valid THEN RAISE EXCEPTION 'post-kickoff prediction cannot be prospective-valid'; END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER prospective_observation_integrity BEFORE INSERT ON prospective_observations FOR EACH ROW EXECUTE FUNCTION validate_m13_prospective_observation();
