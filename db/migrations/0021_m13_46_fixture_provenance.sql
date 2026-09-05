-- Lifecycle provenance is append-only and separate from football status.
CREATE TABLE fixture_lifecycle_observations (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    lifecycle_state TEXT NOT NULL CHECK (lifecycle_state IN
      ('ACTIVE','RESCHEDULED','POSTPONED','TERMINAL_RESULT','TERMINAL_NO_RESULT','STALE_PROVENANCE_REQUIRED')),
    basis TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    response_hash TEXT NOT NULL,
    source_observed_at TIMESTAMPTZ,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    next_retry_at TIMESTAMPTZ,
    policy_version TEXT NOT NULL,
    evidence JSONB NOT NULL,
    UNIQUE(fixture_id,request_fingerprint,response_hash,policy_version),
    CHECK (lifecycle_state NOT IN ('TERMINAL_RESULT','TERMINAL_NO_RESULT') OR next_retry_at IS NULL)
);
CREATE INDEX fixture_lifecycle_observations_current
    ON fixture_lifecycle_observations(fixture_id,id DESC);
CREATE TRIGGER fixture_lifecycle_evidence_immutable BEFORE UPDATE OR DELETE
    ON fixture_lifecycle_observations FOR EACH ROW
    EXECUTE FUNCTION prevent_discovery_identity_audit_mutation();

CREATE VIEW fixture_current_lifecycle AS
SELECT DISTINCT ON (fixture_id) fixture_id,lifecycle_state,basis,request_fingerprint,
       response_hash,source_observed_at,recorded_at,next_retry_at,policy_version,evidence
FROM fixture_lifecycle_observations ORDER BY fixture_id,id DESC;
