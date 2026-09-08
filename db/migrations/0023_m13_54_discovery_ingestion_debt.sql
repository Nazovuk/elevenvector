-- Retained discovery pages remain ingestible after their query date leaves D0-D7.
CREATE TABLE fixture_discovery_ingestion_debts (
    request_fingerprint TEXT NOT NULL,
    response_hash TEXT NOT NULL,
    registry_version TEXT NOT NULL,
    query_date DATE NOT NULL,
    page_offset INTEGER NOT NULL CHECK (page_offset >= 0),
    page_limit INTEGER NOT NULL CHECK (page_limit BETWEEN 1 AND 100),
    provider_rows INTEGER NOT NULL CHECK (provider_rows BETWEEN 0 AND 100),
    total_count INTEGER NOT NULL CHECK (total_count >= 0),
    source_observed_at TIMESTAMPTZ NOT NULL,
    next_row_index INTEGER NOT NULL DEFAULT 0
        CHECK (next_row_index BETWEEN 0 AND provider_rows),
    canonicalized_rows INTEGER NOT NULL DEFAULT 0 CHECK (canonicalized_rows >= 0),
    excluded_rows INTEGER NOT NULL DEFAULT 0 CHECK (excluded_rows >= 0),
    unresolved_rows INTEGER NOT NULL DEFAULT 0 CHECK (unresolved_rows >= 0),
    state TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (state IN ('PENDING','TERMINAL')),
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (request_fingerprint, response_hash, registry_version),
    CHECK (canonicalized_rows + excluded_rows + unresolved_rows = next_row_index),
    CHECK ((state = 'PENDING' AND completed_at IS NULL)
        OR (state = 'TERMINAL' AND completed_at IS NOT NULL
            AND next_row_index = provider_rows))
);
CREATE INDEX fixture_discovery_ingestion_debts_pending
    ON fixture_discovery_ingestion_debts
    (state, source_observed_at, query_date, page_offset);

CREATE TABLE fixture_discovery_ingestion_row_outcomes (
    request_fingerprint TEXT NOT NULL,
    response_hash TEXT NOT NULL,
    registry_version TEXT NOT NULL,
    row_index INTEGER NOT NULL CHECK (row_index >= 0),
    provider_fixture_id TEXT,
    outcome TEXT NOT NULL CHECK (outcome IN ('CANONICALIZED','EXCLUDED','UNRESOLVED')),
    reason TEXT NOT NULL,
    canonical_fixture_id UUID REFERENCES fixtures(id),
    source_observed_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (request_fingerprint, response_hash, registry_version, row_index),
    FOREIGN KEY (request_fingerprint, response_hash, registry_version)
        REFERENCES fixture_discovery_ingestion_debts
        (request_fingerprint, response_hash, registry_version),
    CHECK ((outcome = 'CANONICALIZED' AND canonical_fixture_id IS NOT NULL)
        OR (outcome <> 'CANONICALIZED' AND canonical_fixture_id IS NULL))
);
CREATE TRIGGER discovery_ingestion_row_outcomes_immutable BEFORE UPDATE OR DELETE
    ON fixture_discovery_ingestion_row_outcomes FOR EACH ROW
    EXECUTE FUNCTION prevent_discovery_identity_audit_mutation();
