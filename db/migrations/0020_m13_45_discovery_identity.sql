-- A fetched cache page is not proof that canonical ingestion committed.
CREATE TABLE fixture_discovery_page_ingestions (
    request_fingerprint TEXT NOT NULL,
    response_hash TEXT NOT NULL,
    registry_version TEXT NOT NULL,
    query_date DATE NOT NULL,
    page_offset INTEGER NOT NULL CHECK (page_offset >= 0),
    source_observed_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    provider_rows INTEGER NOT NULL CHECK (provider_rows BETWEEN 0 AND 100),
    PRIMARY KEY (request_fingerprint, response_hash, registry_version)
);

CREATE TABLE fixture_schedule_observations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    provider TEXT NOT NULL,
    provider_fixture_id TEXT NOT NULL,
    previous_kickoff_at TIMESTAMPTZ NOT NULL,
    kickoff_at TIMESTAMPTZ NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    evidence JSONB NOT NULL,
    CHECK (previous_kickoff_at <> kickoff_at)
);
CREATE INDEX fixture_schedule_observations_by_fixture
    ON fixture_schedule_observations (fixture_id, observed_at);

CREATE FUNCTION prevent_discovery_identity_audit_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'discovery and schedule evidence is immutable';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER discovery_ingestions_immutable BEFORE UPDATE OR DELETE
    ON fixture_discovery_page_ingestions FOR EACH ROW
    EXECUTE FUNCTION prevent_discovery_identity_audit_mutation();
CREATE TRIGGER fixture_schedule_observations_immutable BEFORE UPDATE OR DELETE
    ON fixture_schedule_observations FOR EACH ROW
    EXECUTE FUNCTION prevent_discovery_identity_audit_mutation();
