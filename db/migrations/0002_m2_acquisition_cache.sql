CREATE TABLE provider_response_cache (
    request_fingerprint TEXT PRIMARY KEY CHECK (btrim(request_fingerprint) <> ''),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    operation TEXT NOT NULL CHECK (btrim(operation) <> ''),
    payload JSONB,
    response_hash TEXT NOT NULL CHECK (btrim(response_hash) <> ''),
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
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT provider_response_cache_expiry_ordered CHECK (expires_at >= observed_at)
);

CREATE INDEX provider_response_cache_by_provider_expiry
    ON provider_response_cache (provider, expires_at);

ALTER TABLE provider_requests
    DROP CONSTRAINT provider_requests_fingerprint_unique,
    ADD COLUMN operation TEXT,
    ADD COLUMN request_metadata JSONB NOT NULL DEFAULT '{}'::jsonb;

UPDATE provider_requests SET operation = endpoint WHERE operation IS NULL;

ALTER TABLE provider_requests
    ALTER COLUMN operation SET NOT NULL;

CREATE INDEX provider_requests_by_fingerprint_time
    ON provider_requests (provider, request_fingerprint, requested_at DESC);
