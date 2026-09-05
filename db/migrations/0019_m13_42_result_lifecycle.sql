-- Discovery pagination does not establish fixture/result finality.
CREATE TABLE fixture_result_refresh_checkpoints (
    query_date DATE PRIMARY KEY,
    next_offset INTEGER NOT NULL DEFAULT 0 CHECK (next_offset >= 0),
    total_count INTEGER CHECK (total_count IS NULL OR total_count >= 0),
    state TEXT NOT NULL CHECK (state IN ('PARTIAL', 'RETRY', 'COMPLETE', 'BLOCKED')),
    observed_at TIMESTAMPTZ NOT NULL,
    refresh_after TIMESTAMPTZ NOT NULL,
    request_fingerprint TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
