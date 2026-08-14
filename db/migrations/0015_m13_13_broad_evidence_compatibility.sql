-- M13.13: preserve MODEL_BROAD evidence while permitting the identical M5
-- goal-model-v1.0.0 input contract to reuse governed MODEL_BASIC artifacts.

CREATE OR REPLACE FUNCTION validate_prediction_snapshot_compatibility() RETURNS trigger AS $$
DECLARE
    model_row model_artifacts%ROWTYPE;
    feature_row feature_snapshots%ROWTYPE;
    calibration_row calibration_artifacts%ROWTYPE;
    data_class_compatible BOOLEAN;
BEGIN
    SELECT * INTO STRICT model_row FROM model_artifacts WHERE id = NEW.model_artifact_id;
    SELECT * INTO STRICT feature_row FROM feature_snapshots WHERE id = NEW.feature_snapshot_id;
    data_class_compatible := feature_row.data_class = model_row.data_class
        OR (
            model_row.data_class = 'MODEL_BASIC'
            AND feature_row.data_class = 'MODEL_BROAD'
            AND model_row.model_specification_version = 'goal-model-v1.0.0'
        );
    IF feature_row.fixture_id <> NEW.fixture_id
       OR feature_row.prediction_timestamp <> NEW.prediction_timestamp
       OR feature_row.prediction_stage <> NEW.prediction_stage
       OR feature_row.feature_schema_version <> model_row.feature_schema_version
       OR feature_row.data_contract_version <> model_row.data_contract_version
       OR NOT data_class_compatible
       OR model_row.model_specification_version <> NEW.model_specification_version
       OR feature_row.data_class <> NEW.data_class THEN
        RAISE EXCEPTION 'prediction snapshot feature/model compatibility failure';
    END IF;
    IF NEW.one_x_two_calibration_artifact_id IS NOT NULL THEN
        SELECT * INTO STRICT calibration_row FROM calibration_artifacts
        WHERE id = NEW.one_x_two_calibration_artifact_id;
        IF calibration_row.compatible_model_artifact_id <> NEW.model_artifact_id
           OR calibration_row.target_domain <> 'ONE_X_TWO'
           OR calibration_row.prediction_stage <> NEW.prediction_stage
           OR calibration_row.data_class <> model_row.data_class THEN
            RAISE EXCEPTION '1X2 prediction calibrator compatibility failure';
        END IF;
    END IF;
    IF NEW.btts_calibration_artifact_id IS NOT NULL THEN
        SELECT * INTO STRICT calibration_row FROM calibration_artifacts
        WHERE id = NEW.btts_calibration_artifact_id;
        IF calibration_row.compatible_model_artifact_id <> NEW.model_artifact_id
           OR calibration_row.target_domain <> 'BTTS'
           OR calibration_row.prediction_stage <> NEW.prediction_stage
           OR calibration_row.data_class <> model_row.data_class THEN
            RAISE EXCEPTION 'BTTS prediction calibrator compatibility failure';
        END IF;
    END IF;
    IF NEW.over_2_5_calibration_artifact_id IS NOT NULL THEN
        SELECT * INTO STRICT calibration_row FROM calibration_artifacts
        WHERE id = NEW.over_2_5_calibration_artifact_id;
        IF calibration_row.compatible_model_artifact_id <> NEW.model_artifact_id
           OR calibration_row.target_domain <> 'OVER_2_5'
           OR calibration_row.prediction_stage <> NEW.prediction_stage
           OR calibration_row.data_class <> model_row.data_class THEN
            RAISE EXCEPTION 'O/U prediction calibrator compatibility failure';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
