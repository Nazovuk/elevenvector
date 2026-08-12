CREATE TABLE feature_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    prediction_timestamp TIMESTAMPTZ NOT NULL,
    prediction_stage TEXT NOT NULL CHECK (
        prediction_stage IN ('EARLY', 'PRE_XI', 'CONFIRMED_XI', 'FINAL_PRE_KICKOFF')
    ),
    feature_schema_version TEXT NOT NULL CHECK (btrim(feature_schema_version) <> ''),
    data_contract_version TEXT NOT NULL CHECK (btrim(data_contract_version) <> ''),
    feature_configuration_version TEXT NOT NULL CHECK (btrim(feature_configuration_version) <> ''),
    data_class TEXT NOT NULL CHECK (
        data_class IN ('MODEL_RICH', 'MODEL_BROAD', 'MODEL_BASIC', 'MODEL_DEGRADED')
    ),
    feature_payload JSONB NOT NULL,
    missingness_metadata JSONB NOT NULL,
    provenance_summary JSONB NOT NULL,
    feq_inputs JSONB NOT NULL,
    content_hash TEXT NOT NULL CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT feature_snapshots_content_unique UNIQUE (
        fixture_id, prediction_timestamp, prediction_stage, content_hash
    )
);

CREATE INDEX feature_snapshots_by_fixture_cutoff
    ON feature_snapshots (fixture_id, prediction_timestamp DESC);

CREATE FUNCTION prevent_feature_snapshot_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'feature snapshots are immutable';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER feature_snapshots_immutable
    BEFORE UPDATE OR DELETE ON feature_snapshots
    FOR EACH ROW EXECUTE FUNCTION prevent_feature_snapshot_mutation();
