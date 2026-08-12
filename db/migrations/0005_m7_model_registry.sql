CREATE TABLE model_artifacts (
    id UUID PRIMARY KEY,
    artifact_schema_version TEXT NOT NULL CHECK (btrim(artifact_schema_version) <> ''),
    model_specification_version TEXT NOT NULL CHECK (btrim(model_specification_version) <> ''),
    model_variant TEXT NOT NULL CHECK (
        model_variant IN ('INDEPENDENT_POISSON', 'DIXON_COLES')
    ),
    training_cutoff TIMESTAMPTZ NOT NULL,
    training_data_fingerprint TEXT NOT NULL CHECK (btrim(training_data_fingerprint) <> ''),
    feature_schema_version TEXT NOT NULL CHECK (btrim(feature_schema_version) <> ''),
    data_contract_version TEXT NOT NULL CHECK (btrim(data_contract_version) <> ''),
    data_class TEXT NOT NULL CHECK (
        data_class IN ('MODEL_RICH', 'MODEL_BROAD', 'MODEL_BASIC', 'MODEL_DEGRADED')
    ),
    prediction_stage TEXT NOT NULL CHECK (
        prediction_stage IN ('EARLY', 'PRE_XI', 'CONFIRMED_XI', 'FINAL_PRE_KICKOFF')
    ),
    fitting_configuration JSONB NOT NULL,
    hyperparameters JSONB NOT NULL,
    fitted_parameters JSONB NOT NULL,
    source_evaluation_report_id TEXT NOT NULL CHECK (btrim(source_evaluation_report_id) <> ''),
    source_evaluation_report_hash TEXT NOT NULL CHECK (
        btrim(source_evaluation_report_hash) <> ''
    ),
    code_commit TEXT NOT NULL CHECK (btrim(code_commit) <> ''),
    artifact_hash TEXT NOT NULL UNIQUE CHECK (btrim(artifact_hash) <> ''),
    status TEXT NOT NULL CHECK (
        status IN ('RESEARCH_ONLY', 'SHADOW_ELIGIBLE', 'PRODUCTION_ELIGIBLE', 'RETIRED')
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX model_artifacts_by_route
    ON model_artifacts (data_class, prediction_stage, status, training_cutoff DESC);

CREATE TABLE calibration_artifacts (
    id UUID PRIMARY KEY,
    calibration_artifact_schema_version TEXT NOT NULL CHECK (
        btrim(calibration_artifact_schema_version) <> ''
    ),
    calibration_method TEXT NOT NULL CHECK (
        calibration_method IN ('PLATT', 'TEMPERATURE')
    ),
    target_domain TEXT NOT NULL CHECK (
        target_domain IN ('ONE_X_TWO', 'BTTS', 'OVER_2_5')
    ),
    probability_semantics TEXT NOT NULL CHECK (
        probability_semantics IN ('MULTICLASS_1X2_SIMPLEX', 'BINARY_YES_NO')
    ),
    compatible_model_artifact_id UUID NOT NULL REFERENCES model_artifacts(id),
    compatible_model_specification_version TEXT NOT NULL CHECK (
        btrim(compatible_model_specification_version) <> ''
    ),
    compatible_model_variant TEXT NOT NULL CHECK (
        compatible_model_variant IN ('INDEPENDENT_POISSON', 'DIXON_COLES')
    ),
    prediction_stage TEXT NOT NULL CHECK (
        prediction_stage IN ('EARLY', 'PRE_XI', 'CONFIRMED_XI', 'FINAL_PRE_KICKOFF')
    ),
    data_class TEXT NOT NULL CHECK (
        data_class IN ('MODEL_RICH', 'MODEL_BROAD', 'MODEL_BASIC', 'MODEL_DEGRADED')
    ),
    source_evaluation_report_id TEXT NOT NULL CHECK (btrim(source_evaluation_report_id) <> ''),
    source_evaluation_report_hash TEXT NOT NULL CHECK (
        btrim(source_evaluation_report_hash) <> ''
    ),
    fitting_sample_fingerprint TEXT NOT NULL CHECK (btrim(fitting_sample_fingerprint) <> ''),
    calibration_configuration JSONB NOT NULL,
    fitted_parameters JSONB NOT NULL,
    sample_count INTEGER NOT NULL CHECK (sample_count > 0),
    evidence_state TEXT NOT NULL CHECK (
        evidence_state IN ('SUFFICIENT', 'INSUFFICIENT_EVIDENCE')
    ),
    fit_source TEXT NOT NULL CHECK (fit_source = 'OOF_DEVELOPMENT_ONLY'),
    artifact_hash TEXT NOT NULL UNIQUE CHECK (btrim(artifact_hash) <> ''),
    status TEXT NOT NULL CHECK (
        status IN ('RESEARCH_ONLY', 'SHADOW_ELIGIBLE', 'PRODUCTION_ELIGIBLE', 'RETIRED')
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT calibration_method_domain_coherent CHECK (
        (calibration_method = 'TEMPERATURE'
            AND target_domain = 'ONE_X_TWO'
            AND probability_semantics = 'MULTICLASS_1X2_SIMPLEX')
        OR
        (calibration_method = 'PLATT'
            AND target_domain IN ('BTTS', 'OVER_2_5')
            AND probability_semantics = 'BINARY_YES_NO')
    )
);

CREATE INDEX calibration_artifacts_by_model_domain
    ON calibration_artifacts (compatible_model_artifact_id, target_domain, status);

CREATE TABLE promotion_records (
    id UUID PRIMARY KEY,
    challenger_artifact_id UUID NOT NULL REFERENCES model_artifacts(id),
    incumbent_artifact_id UUID REFERENCES model_artifacts(id),
    evaluation_report_id TEXT NOT NULL CHECK (btrim(evaluation_report_id) <> ''),
    evaluation_report_hash TEXT NOT NULL CHECK (btrim(evaluation_report_hash) <> ''),
    decision TEXT NOT NULL CHECK (decision IN ('APPROVED', 'REJECTED', 'REQUIRES_REVIEW')),
    decision_reason TEXT NOT NULL CHECK (btrim(decision_reason) <> ''),
    scoring_deltas JSONB NOT NULL,
    calibration_deltas JSONB NOT NULL,
    subgroup_warnings JSONB NOT NULL,
    cost_complexity_effect JSONB NOT NULL,
    evidence_sufficiency TEXT NOT NULL CHECK (
        evidence_sufficiency IN ('SUFFICIENT', 'INSUFFICIENT_EVIDENCE')
    ),
    evidence JSONB NOT NULL,
    promotion_policy_version TEXT NOT NULL CHECK (btrim(promotion_policy_version) <> ''),
    approved_by TEXT,
    approved_at TIMESTAMPTZ,
    record_hash TEXT NOT NULL UNIQUE CHECK (btrim(record_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT promotion_approval_complete CHECK (
        decision <> 'APPROVED'
        OR (
            evidence_sufficiency = 'SUFFICIENT'
            AND approved_by IS NOT NULL
            AND btrim(approved_by) <> ''
            AND approved_at IS NOT NULL
        )
    ),
    CONSTRAINT promotion_distinct_artifacts CHECK (
        incumbent_artifact_id IS NULL OR incumbent_artifact_id <> challenger_artifact_id
    )
);

CREATE TABLE champion_assignments (
    id UUID PRIMARY KEY,
    data_class TEXT NOT NULL CHECK (
        data_class IN ('MODEL_RICH', 'MODEL_BROAD', 'MODEL_BASIC', 'MODEL_DEGRADED')
    ),
    prediction_stage TEXT NOT NULL CHECK (
        prediction_stage IN ('EARLY', 'PRE_XI', 'CONFIRMED_XI', 'FINAL_PRE_KICKOFF')
    ),
    competition_id UUID REFERENCES competitions(id),
    model_artifact_id UUID REFERENCES model_artifacts(id),
    one_x_two_calibration_artifact_id UUID REFERENCES calibration_artifacts(id),
    btts_calibration_artifact_id UUID REFERENCES calibration_artifacts(id),
    over_2_5_calibration_artifact_id UUID REFERENCES calibration_artifacts(id),
    promotion_record_id UUID REFERENCES promotion_records(id),
    event_type TEXT NOT NULL CHECK (event_type IN ('PROMOTION', 'ROLLBACK', 'CLEAR')),
    reason TEXT NOT NULL CHECK (btrim(reason) <> ''),
    effective_from TIMESTAMPTZ NOT NULL,
    assigned_by TEXT NOT NULL CHECK (btrim(assigned_by) <> ''),
    registry_policy_version TEXT NOT NULL CHECK (btrim(registry_policy_version) <> ''),
    event_hash TEXT NOT NULL UNIQUE CHECK (btrim(event_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT champion_event_shape CHECK (
        (event_type = 'PROMOTION'
            AND model_artifact_id IS NOT NULL
            AND promotion_record_id IS NOT NULL)
        OR (event_type = 'ROLLBACK'
            AND model_artifact_id IS NOT NULL)
        OR (event_type = 'CLEAR'
            AND model_artifact_id IS NULL
            AND one_x_two_calibration_artifact_id IS NULL
            AND btts_calibration_artifact_id IS NULL
            AND over_2_5_calibration_artifact_id IS NULL)
    )
);

CREATE INDEX champion_assignments_active_lookup
    ON champion_assignments (
        data_class, prediction_stage, competition_id, effective_from DESC, created_at DESC
    );

CREATE TABLE prediction_snapshots (
    id UUID PRIMARY KEY,
    prediction_snapshot_schema_version TEXT NOT NULL CHECK (
        btrim(prediction_snapshot_schema_version) <> ''
    ),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    feature_snapshot_id UUID NOT NULL REFERENCES feature_snapshots(id),
    prediction_timestamp TIMESTAMPTZ NOT NULL,
    prediction_stage TEXT NOT NULL CHECK (
        prediction_stage IN ('EARLY', 'PRE_XI', 'CONFIRMED_XI', 'FINAL_PRE_KICKOFF')
    ),
    registry_role TEXT NOT NULL CHECK (
        registry_role IN ('CHAMPION', 'CHALLENGER', 'RESEARCH')
    ),
    model_artifact_id UUID NOT NULL REFERENCES model_artifacts(id),
    model_specification_version TEXT NOT NULL CHECK (
        btrim(model_specification_version) <> ''
    ),
    raw_probabilities JSONB NOT NULL,
    raw_lambdas JSONB NOT NULL,
    model_diagnostics JSONB NOT NULL,
    one_x_two_calibration_artifact_id UUID REFERENCES calibration_artifacts(id),
    btts_calibration_artifact_id UUID REFERENCES calibration_artifacts(id),
    over_2_5_calibration_artifact_id UUID REFERENCES calibration_artifacts(id),
    calibration_state TEXT NOT NULL CHECK (
        calibration_state IN ('UNAVAILABLE', 'PARTIAL', 'CALIBRATED', 'FAILED')
    ),
    calibrated_probabilities JSONB,
    data_class TEXT NOT NULL CHECK (
        data_class IN ('MODEL_RICH', 'MODEL_BROAD', 'MODEL_BASIC', 'MODEL_DEGRADED')
    ),
    feq_snapshot JSONB NOT NULL,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    code_commit TEXT NOT NULL CHECK (btrim(code_commit) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT prediction_calibration_payload_coherent CHECK (
        (calibration_state = 'UNAVAILABLE' AND calibrated_probabilities IS NULL)
        OR (calibration_state = 'FAILED' AND calibrated_probabilities IS NULL)
        OR (calibration_state IN ('PARTIAL', 'CALIBRATED')
            AND calibrated_probabilities IS NOT NULL)
    )
);

CREATE INDEX prediction_snapshots_by_fixture_time
    ON prediction_snapshots (fixture_id, prediction_timestamp DESC, prediction_stage);

CREATE FUNCTION prevent_m7_immutable_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER model_artifacts_immutable
    BEFORE UPDATE OR DELETE ON model_artifacts
    FOR EACH ROW EXECUTE FUNCTION prevent_m7_immutable_mutation();
CREATE TRIGGER calibration_artifacts_immutable
    BEFORE UPDATE OR DELETE ON calibration_artifacts
    FOR EACH ROW EXECUTE FUNCTION prevent_m7_immutable_mutation();
CREATE TRIGGER promotion_records_immutable
    BEFORE UPDATE OR DELETE ON promotion_records
    FOR EACH ROW EXECUTE FUNCTION prevent_m7_immutable_mutation();
CREATE TRIGGER champion_assignments_immutable
    BEFORE UPDATE OR DELETE ON champion_assignments
    FOR EACH ROW EXECUTE FUNCTION prevent_m7_immutable_mutation();
CREATE TRIGGER prediction_snapshots_immutable
    BEFORE UPDATE OR DELETE ON prediction_snapshots
    FOR EACH ROW EXECUTE FUNCTION prevent_m7_immutable_mutation();

CREATE FUNCTION validate_calibration_artifact_compatibility() RETURNS trigger AS $$
DECLARE
    model_row model_artifacts%ROWTYPE;
BEGIN
    SELECT * INTO STRICT model_row
    FROM model_artifacts WHERE id = NEW.compatible_model_artifact_id;
    IF model_row.model_specification_version <> NEW.compatible_model_specification_version
       OR model_row.model_variant <> NEW.compatible_model_variant
       OR model_row.prediction_stage <> NEW.prediction_stage
       OR model_row.data_class <> NEW.data_class THEN
        RAISE EXCEPTION 'calibration artifact is incompatible with its model artifact';
    END IF;
    IF NEW.status = 'PRODUCTION_ELIGIBLE'
       AND (model_row.status <> 'PRODUCTION_ELIGIBLE'
            OR NEW.evidence_state <> 'SUFFICIENT') THEN
        RAISE EXCEPTION 'production calibrator requires sufficient evidence and production model';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER calibration_artifacts_compatibility
    BEFORE INSERT ON calibration_artifacts
    FOR EACH ROW EXECUTE FUNCTION validate_calibration_artifact_compatibility();

CREATE FUNCTION validate_champion_assignment() RETURNS trigger AS $$
DECLARE
    model_row model_artifacts%ROWTYPE;
    calibration_row calibration_artifacts%ROWTYPE;
BEGIN
    IF NEW.model_artifact_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT * INTO STRICT model_row FROM model_artifacts WHERE id = NEW.model_artifact_id;
    IF model_row.status <> 'PRODUCTION_ELIGIBLE'
       OR model_row.data_class <> NEW.data_class
       OR model_row.prediction_stage <> NEW.prediction_stage THEN
        RAISE EXCEPTION 'champion assignment requires a compatible production-eligible artifact';
    END IF;
    IF NEW.one_x_two_calibration_artifact_id IS NOT NULL THEN
        SELECT * INTO STRICT calibration_row FROM calibration_artifacts
        WHERE id = NEW.one_x_two_calibration_artifact_id;
        IF calibration_row.compatible_model_artifact_id <> NEW.model_artifact_id
           OR calibration_row.target_domain <> 'ONE_X_TWO'
           OR calibration_row.status <> 'PRODUCTION_ELIGIBLE' THEN
            RAISE EXCEPTION '1X2 champion calibrator is incompatible or not production eligible';
        END IF;
    END IF;
    IF NEW.btts_calibration_artifact_id IS NOT NULL THEN
        SELECT * INTO STRICT calibration_row FROM calibration_artifacts
        WHERE id = NEW.btts_calibration_artifact_id;
        IF calibration_row.compatible_model_artifact_id <> NEW.model_artifact_id
           OR calibration_row.target_domain <> 'BTTS'
           OR calibration_row.status <> 'PRODUCTION_ELIGIBLE' THEN
            RAISE EXCEPTION 'BTTS champion calibrator is incompatible or not production eligible';
        END IF;
    END IF;
    IF NEW.over_2_5_calibration_artifact_id IS NOT NULL THEN
        SELECT * INTO STRICT calibration_row FROM calibration_artifacts
        WHERE id = NEW.over_2_5_calibration_artifact_id;
        IF calibration_row.compatible_model_artifact_id <> NEW.model_artifact_id
           OR calibration_row.target_domain <> 'OVER_2_5'
           OR calibration_row.status <> 'PRODUCTION_ELIGIBLE' THEN
            RAISE EXCEPTION 'O/U champion calibrator is incompatible or not production eligible';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER champion_assignments_compatibility
    BEFORE INSERT ON champion_assignments
    FOR EACH ROW EXECUTE FUNCTION validate_champion_assignment();

CREATE FUNCTION validate_prediction_snapshot_compatibility() RETURNS trigger AS $$
DECLARE
    model_row model_artifacts%ROWTYPE;
    feature_row feature_snapshots%ROWTYPE;
    calibration_row calibration_artifacts%ROWTYPE;
BEGIN
    SELECT * INTO STRICT model_row FROM model_artifacts WHERE id = NEW.model_artifact_id;
    SELECT * INTO STRICT feature_row FROM feature_snapshots WHERE id = NEW.feature_snapshot_id;
    IF feature_row.fixture_id <> NEW.fixture_id
       OR feature_row.prediction_timestamp <> NEW.prediction_timestamp
       OR feature_row.prediction_stage <> NEW.prediction_stage
       OR feature_row.feature_schema_version <> model_row.feature_schema_version
       OR feature_row.data_contract_version <> model_row.data_contract_version
       OR feature_row.data_class <> model_row.data_class
       OR model_row.model_specification_version <> NEW.model_specification_version
       OR model_row.data_class <> NEW.data_class THEN
        RAISE EXCEPTION 'prediction snapshot feature/model compatibility failure';
    END IF;
    IF NEW.one_x_two_calibration_artifact_id IS NOT NULL THEN
        SELECT * INTO STRICT calibration_row FROM calibration_artifacts
        WHERE id = NEW.one_x_two_calibration_artifact_id;
        IF calibration_row.compatible_model_artifact_id <> NEW.model_artifact_id
           OR calibration_row.target_domain <> 'ONE_X_TWO'
           OR calibration_row.prediction_stage <> NEW.prediction_stage
           OR calibration_row.data_class <> NEW.data_class THEN
            RAISE EXCEPTION '1X2 prediction calibrator compatibility failure';
        END IF;
    END IF;
    IF NEW.btts_calibration_artifact_id IS NOT NULL THEN
        SELECT * INTO STRICT calibration_row FROM calibration_artifacts
        WHERE id = NEW.btts_calibration_artifact_id;
        IF calibration_row.compatible_model_artifact_id <> NEW.model_artifact_id
           OR calibration_row.target_domain <> 'BTTS'
           OR calibration_row.prediction_stage <> NEW.prediction_stage
           OR calibration_row.data_class <> NEW.data_class THEN
            RAISE EXCEPTION 'BTTS prediction calibrator compatibility failure';
        END IF;
    END IF;
    IF NEW.over_2_5_calibration_artifact_id IS NOT NULL THEN
        SELECT * INTO STRICT calibration_row FROM calibration_artifacts
        WHERE id = NEW.over_2_5_calibration_artifact_id;
        IF calibration_row.compatible_model_artifact_id <> NEW.model_artifact_id
           OR calibration_row.target_domain <> 'OVER_2_5'
           OR calibration_row.prediction_stage <> NEW.prediction_stage
           OR calibration_row.data_class <> NEW.data_class THEN
            RAISE EXCEPTION 'O/U prediction calibrator compatibility failure';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER prediction_snapshots_compatibility
    BEFORE INSERT ON prediction_snapshots
    FOR EACH ROW EXECUTE FUNCTION validate_prediction_snapshot_compatibility();
