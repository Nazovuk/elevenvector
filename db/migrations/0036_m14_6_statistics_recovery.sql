-- Separate immutable recovery provenance; original attempts/work are untouched.
CREATE TABLE process_statistics_recovery_receipts (
    recovery_identity TEXT PRIMARY KEY CHECK (recovery_identity ~ '^[0-9a-f]{64}$'),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    original_attempt_id UUID NOT NULL REFERENCES process_statistics_attempts(id),
    request_fingerprint TEXT NOT NULL,
    response_hash TEXT NOT NULL,
    recovered_at TIMESTAMPTZ NOT NULL,
    first_available_at TIMESTAMPTZ NOT NULL,
    observation_ids UUID[] NOT NULL,
    inserted_rows INTEGER NOT NULL CHECK (inserted_rows BETWEEN 1 AND 128),
    outcome TEXT NOT NULL CHECK (outcome = 'COMPLETE'),
    executor_version TEXT NOT NULL,
    UNIQUE (fixture_id, original_attempt_id, response_hash),
    CHECK (cardinality(observation_ids) = inserted_rows),
    CHECK (first_available_at >= recovered_at)
);
CREATE TRIGGER process_statistics_recovery_receipts_immutable
    BEFORE UPDATE OR DELETE ON process_statistics_recovery_receipts
    FOR EACH ROW EXECUTE FUNCTION prevent_historical_availability_mutation();
