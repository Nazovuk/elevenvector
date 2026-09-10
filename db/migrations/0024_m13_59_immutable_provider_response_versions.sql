-- Preserve every accepted provider response version while retaining the legacy
-- cache table as the operational latest-by-fingerprint pointer.
CREATE TABLE provider_response_versions (
    request_fingerprint TEXT NOT NULL CHECK (btrim(request_fingerprint) <> ''),
    response_hash TEXT NOT NULL CHECK (btrim(response_hash) <> ''),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    operation TEXT NOT NULL CHECK (btrim(operation) <> ''),
    payload JSONB,
    observed_at TIMESTAMPTZ NOT NULL,
    provider_updated_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('SUCCESS_DATA', 'SUCCESS_EMPTY')),
    schema_version TEXT NOT NULL CHECK (btrim(schema_version) <> ''),
    fingerprint_version TEXT NOT NULL CHECK (btrim(fingerprint_version) <> ''),
    retention_state TEXT NOT NULL CHECK (
        retention_state IN ('NOT_RETAINED', 'LOCAL_EPHEMERAL', 'PERMITTED')
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (request_fingerprint, response_hash),
    CONSTRAINT provider_response_versions_expiry_ordered
        CHECK (expires_at >= observed_at)
);

INSERT INTO provider_response_versions (
    request_fingerprint,response_hash,provider,operation,payload,observed_at,
    provider_updated_at,expires_at,status,schema_version,fingerprint_version,
    retention_state,created_at
)
SELECT request_fingerprint,response_hash,provider,operation,payload,observed_at,
       provider_updated_at,expires_at,status,schema_version,fingerprint_version,
       retention_state,created_at
FROM provider_response_cache
ON CONFLICT DO NOTHING;

CREATE INDEX provider_response_versions_by_fingerprint_time
    ON provider_response_versions (request_fingerprint, observed_at DESC, response_hash DESC);

CREATE FUNCTION prevent_provider_response_version_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'provider response versions are immutable';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER provider_response_versions_immutable BEFORE UPDATE OR DELETE
    ON provider_response_versions FOR EACH ROW
    EXECUTE FUNCTION prevent_provider_response_version_mutation();

ALTER TABLE fixture_discovery_ingestion_debts
    DROP CONSTRAINT fixture_discovery_ingestion_debts_state_check,
    DROP CONSTRAINT fixture_discovery_ingestion_debts_check2,
    ADD COLUMN quarantine_reason TEXT,
    ADD COLUMN quarantined_at TIMESTAMPTZ,
    ADD CONSTRAINT fixture_discovery_ingestion_debts_state_check CHECK (
        state IN ('PENDING','TERMINAL','ORPHANED_RETAINED_PAYLOAD')
    ),
    ADD CONSTRAINT fixture_discovery_ingestion_debts_lifecycle_check CHECK (
        (state='PENDING' AND completed_at IS NULL
            AND quarantine_reason IS NULL AND quarantined_at IS NULL)
        OR (state='TERMINAL' AND completed_at IS NOT NULL
            AND next_row_index=provider_rows
            AND quarantine_reason IS NULL AND quarantined_at IS NULL)
        OR (state='ORPHANED_RETAINED_PAYLOAD' AND completed_at IS NULL
            AND btrim(quarantine_reason) <> '' AND quarantined_at IS NOT NULL)
    );
