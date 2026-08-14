CREATE TABLE canonical_country_registry (
    registry_version TEXT NOT NULL CHECK (btrim(registry_version) <> ''),
    country_name TEXT NOT NULL CHECK (btrim(country_name) <> ''),
    country_code TEXT NOT NULL CHECK (btrim(country_code) <> ''),
    confederation TEXT NOT NULL CHECK (
        confederation IN ('UEFA', 'CONMEBOL', 'CONCACAF', 'AFC')
    ),
    tier_one_status TEXT NOT NULL CHECK (
        tier_one_status IN ('ACTIVE', 'PROVIDER_UNAVAILABLE', 'REVIEW_REQUIRED')
    ),
    tier_two_status TEXT NOT NULL CHECK (
        tier_two_status IN (
            'ACTIVE', 'PROVIDER_UNAVAILABLE', 'REVIEW_REQUIRED', 'NO_T2_IDENTIFIED'
        )
    ),
    status_reason TEXT NOT NULL CHECK (btrim(status_reason) <> ''),
    audited_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (registry_version, country_code)
);

CREATE TABLE canonical_competition_registry (
    registry_version TEXT NOT NULL CHECK (btrim(registry_version) <> ''),
    registry_competition_id UUID NOT NULL,
    competition_id UUID NOT NULL REFERENCES competitions(id),
    canonical_name TEXT NOT NULL CHECK (btrim(canonical_name) <> ''),
    provider_name TEXT NOT NULL CHECK (btrim(provider_name) <> ''),
    country_name TEXT NOT NULL CHECK (btrim(country_name) <> ''),
    country_code TEXT NOT NULL CHECK (btrim(country_code) <> ''),
    confederation TEXT NOT NULL CHECK (
        confederation IN ('UEFA', 'CONMEBOL', 'CONCACAF', 'AFC')
    ),
    tier SMALLINT NOT NULL CHECK (tier IN (1, 2)),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    provider_competition_id TEXT NOT NULL CHECK (btrim(provider_competition_id) <> ''),
    active_season INTEGER NOT NULL CHECK (active_season > 0),
    available_seasons INTEGER[] NOT NULL CHECK (cardinality(available_seasons) > 0),
    competition_class TEXT NOT NULL CHECK (competition_class = 'DOMESTIC_LEAGUE'),
    registry_status TEXT NOT NULL CHECK (
        registry_status IN ('ACTIVE', 'REVIEW_REQUIRED')
    ),
    classification_reason TEXT NOT NULL CHECK (btrim(classification_reason) <> ''),
    confidence NUMERIC(5, 4) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    product_enabled BOOLEAN NOT NULL,
    fixture_discovery_enabled BOOLEAN NOT NULL,
    history_enabled BOOLEAN NOT NULL,
    model_eligible BOOLEAN NOT NULL,
    market_eligible BOOLEAN NOT NULL,
    audited_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (registry_version, registry_competition_id),
    CONSTRAINT canonical_competition_registry_competition_unique
        UNIQUE (registry_version, competition_id),
    CONSTRAINT canonical_competition_registry_provider_unique
        UNIQUE (registry_version, provider, provider_competition_id),
    CONSTRAINT canonical_competition_registry_active_season_audited
        CHECK (active_season = ANY(available_seasons)),
    CONSTRAINT canonical_competition_registry_active_flags
        CHECK (
            registry_status <> 'ACTIVE'
            OR (product_enabled AND fixture_discovery_enabled AND history_enabled)
        )
);

CREATE INDEX canonical_competition_registry_product_scope
    ON canonical_competition_registry (registry_version, confederation, tier)
    WHERE product_enabled AND fixture_discovery_enabled;

CREATE INDEX canonical_competition_registry_history_scope
    ON canonical_competition_registry (registry_version, country_code, tier)
    WHERE history_enabled;
