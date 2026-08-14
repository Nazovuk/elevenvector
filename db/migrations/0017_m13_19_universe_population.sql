ALTER TABLE canonical_country_registry
    DROP CONSTRAINT canonical_country_registry_tier_one_status_check,
    DROP CONSTRAINT canonical_country_registry_tier_two_status_check;

ALTER TABLE canonical_country_registry
    ADD CONSTRAINT canonical_country_registry_tier_one_status_check CHECK (
        tier_one_status IN (
            'ACTIVE', 'PROVIDER_UNAVAILABLE', 'REVIEW_REQUIRED',
            'CATALOGUE_EVIDENCE_PENDING'
        )
    ),
    ADD CONSTRAINT canonical_country_registry_tier_two_status_check CHECK (
        tier_two_status IN (
            'ACTIVE', 'PROVIDER_UNAVAILABLE', 'REVIEW_REQUIRED',
            'NO_T2_IDENTIFIED', 'CATALOGUE_EVIDENCE_PENDING'
        )
    );

CREATE TABLE provider_catalogue_pages (
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    season INTEGER NOT NULL CHECK (season > 0),
    page_limit INTEGER NOT NULL CHECK (page_limit > 0),
    page_offset INTEGER NOT NULL CHECK (page_offset >= 0),
    state TEXT NOT NULL CHECK (state IN ('COMPLETE', 'FAILED_RETRYABLE')),
    request_fingerprint TEXT NOT NULL CHECK (btrim(request_fingerprint) <> ''),
    response_hash TEXT NOT NULL CHECK (btrim(response_hash) <> ''),
    row_count INTEGER NOT NULL CHECK (row_count >= 0),
    total_count INTEGER NOT NULL CHECK (total_count >= row_count),
    observed_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (provider, season, page_limit, page_offset)
);

CREATE TABLE provider_catalogue_entries (
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    season INTEGER NOT NULL CHECK (season > 0),
    page_limit INTEGER NOT NULL CHECK (page_limit > 0),
    page_offset INTEGER NOT NULL CHECK (page_offset >= 0),
    provider_competition_id TEXT NOT NULL CHECK (btrim(provider_competition_id) <> ''),
    provider_name TEXT NOT NULL CHECK (btrim(provider_name) <> ''),
    country_code TEXT,
    country_name TEXT,
    available_seasons INTEGER[] NOT NULL,
    response_hash TEXT NOT NULL CHECK (btrim(response_hash) <> ''),
    observed_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (provider, season, provider_competition_id),
    CONSTRAINT provider_catalogue_entries_page
        FOREIGN KEY (provider, season, page_limit, page_offset)
        REFERENCES provider_catalogue_pages(provider, season, page_limit, page_offset)
);

CREATE TABLE provider_catalogue_checkpoints (
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    season INTEGER NOT NULL CHECK (season > 0),
    page_limit INTEGER NOT NULL CHECK (page_limit > 0),
    registry_version TEXT NOT NULL CHECK (btrim(registry_version) <> ''),
    next_offset INTEGER NOT NULL CHECK (next_offset >= 0),
    total_count INTEGER CHECK (total_count IS NULL OR total_count >= 0),
    state TEXT NOT NULL CHECK (
        state IN (
            'NOT_STARTED', 'PARTIAL_RESUMABLE', 'COMPLETE',
            'DEFERRED_BY_DEVELOPMENT_QUOTA', 'FAILED_RETRYABLE'
        )
    ),
    last_successful_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (provider, season, page_limit)
);

CREATE TABLE fixture_discovery_checkpoints (
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    registry_version TEXT NOT NULL CHECK (btrim(registry_version) <> ''),
    discovery_date DATE NOT NULL,
    operation_mode TEXT NOT NULL CHECK (operation_mode IN ('BOOTSTRAP', 'STEADY_STATE')),
    next_offset INTEGER NOT NULL CHECK (next_offset >= 0),
    total_count INTEGER CHECK (total_count IS NULL OR total_count >= 0),
    state TEXT NOT NULL CHECK (
        state IN (
            'NOT_STARTED', 'PARTIAL_RESUMABLE', 'COMPLETE',
            'BLOCKED_DEVELOPMENT_QUOTA', 'FAILED_RETRYABLE'
        )
    ),
    last_successful_at TIMESTAMPTZ,
    refresh_after TIMESTAMPTZ,
    last_cache_fingerprint TEXT,
    last_response_hash TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (provider, registry_version, discovery_date)
);

CREATE INDEX fixture_discovery_checkpoints_due
    ON fixture_discovery_checkpoints (registry_version, refresh_after, discovery_date);
