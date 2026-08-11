CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE competitions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    canonical_name TEXT NOT NULL CHECK (btrim(canonical_name) <> ''),
    association_code TEXT,
    competition_type TEXT NOT NULL CHECK (
        competition_type IN (
            'DOMESTIC_LEAGUE', 'DOMESTIC_CUP', 'CONTINENTAL_CLUB', 'INTERNATIONAL', 'OTHER'
        )
    ),
    tier SMALLINT CHECK (tier IS NULL OR tier > 0),
    coverage_status TEXT NOT NULL DEFAULT 'UNAUDITED' CHECK (
        coverage_status IN (
            'ACTIVE', 'LIMITED', 'CONTEXT_ONLY', 'UNSUPPORTED', 'SPECIAL_CASE', 'UNAUDITED'
        )
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE competition_seasons (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    competition_id UUID NOT NULL REFERENCES competitions(id),
    season_label TEXT NOT NULL CHECK (btrim(season_label) <> ''),
    starts_on DATE,
    ends_on DATE,
    format_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT competition_seasons_dates_ordered CHECK (
        ends_on IS NULL OR starts_on IS NULL OR ends_on >= starts_on
    ),
    CONSTRAINT competition_seasons_identity UNIQUE (competition_id, season_label)
);

CREATE TABLE teams (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    canonical_name TEXT NOT NULL CHECK (btrim(canonical_name) <> ''),
    country_code TEXT,
    team_class TEXT NOT NULL CHECK (
        team_class IN ('SENIOR_MEN', 'WOMEN', 'RESERVE', 'YOUTH', 'OTHER', 'UNKNOWN')
    ),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE team_aliases (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    team_id UUID NOT NULL REFERENCES teams(id),
    alias TEXT NOT NULL CHECK (btrim(alias) <> ''),
    normalized_alias TEXT NOT NULL CHECK (btrim(normalized_alias) <> ''),
    valid_from TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    valid_to TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT team_aliases_validity_ordered CHECK (valid_to IS NULL OR valid_to > valid_from),
    CONSTRAINT team_aliases_same_team_unique UNIQUE (team_id, normalized_alias)
);

CREATE TABLE fixtures (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    competition_season_id UUID NOT NULL REFERENCES competition_seasons(id),
    home_team_id UUID NOT NULL REFERENCES teams(id),
    away_team_id UUID NOT NULL REFERENCES teams(id),
    kickoff_at TIMESTAMPTZ NOT NULL,
    fixture_status TEXT NOT NULL DEFAULT 'SCHEDULED' CHECK (
        fixture_status IN (
            'SCHEDULED', 'POSTPONED', 'CANCELLED', 'IN_PROGRESS', 'COMPLETED', 'ABANDONED', 'UNKNOWN'
        )
    ),
    round_label TEXT,
    stage_label TEXT,
    original_kickoff_at TIMESTAMPTZ,
    rescheduled_from_fixture_id UUID REFERENCES fixtures(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fixtures_distinct_teams CHECK (home_team_id <> away_team_id),
    CONSTRAINT fixtures_no_self_reschedule CHECK (
        rescheduled_from_fixture_id IS NULL OR rescheduled_from_fixture_id <> id
    )
);

CREATE INDEX fixtures_by_competition_kickoff ON fixtures (competition_season_id, kickoff_at);
CREATE INDEX fixtures_by_home_team_kickoff ON fixtures (home_team_id, kickoff_at);
CREATE INDEX fixtures_by_away_team_kickoff ON fixtures (away_team_id, kickoff_at);

CREATE TABLE usage_ledger (
    operation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID REFERENCES fixtures(id),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    service TEXT,
    endpoint_or_model TEXT,
    reason TEXT NOT NULL CHECK (btrim(reason) <> ''),
    cache_status TEXT NOT NULL CHECK (
        cache_status IN ('HIT', 'MISS', 'BYPASSED', 'NOT_APPLICABLE', 'UNKNOWN')
    ),
    estimated_units NUMERIC(18, 6) CHECK (estimated_units IS NULL OR estimated_units >= 0),
    actual_units NUMERIC(18, 6) CHECK (actual_units IS NULL OR actual_units >= 0),
    estimated_cost NUMERIC(18, 6) CHECK (estimated_cost IS NULL OR estimated_cost >= 0),
    actual_cost NUMERIC(18, 6) CHECK (actual_cost IS NULL OR actual_cost >= 0),
    currency TEXT CHECK (currency IS NULL OR currency ~ '^[A-Z]{3}$'),
    pricing_version TEXT,
    quota_before JSONB,
    quota_after JSONB,
    approval_mode TEXT NOT NULL CHECK (
        approval_mode IN ('FREE_ONLY', 'ASK_BEFORE_PAID', 'AUTO_WITHIN_CAPS', 'PAID_DISABLED_BY_QUOTA')
    ),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX usage_ledger_by_provider_time ON usage_ledger (provider, occurred_at);

CREATE TABLE provider_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    endpoint TEXT NOT NULL CHECK (btrim(endpoint) <> ''),
    request_fingerprint TEXT NOT NULL CHECK (btrim(request_fingerprint) <> ''),
    requested_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMPTZ,
    result_state TEXT NOT NULL CHECK (
        result_state IN ('PENDING', 'SUCCEEDED', 'FAILED', 'RATE_LIMITED', 'REJECTED', 'CACHED')
    ),
    http_status SMALLINT CHECK (http_status IS NULL OR http_status BETWEEN 100 AND 599),
    quota_metadata JSONB,
    usage_operation_id UUID REFERENCES usage_ledger(operation_id),
    response_hash TEXT,
    raw_retention_reference TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT provider_requests_completion_ordered CHECK (
        completed_at IS NULL OR completed_at >= requested_at
    ),
    CONSTRAINT provider_requests_fingerprint_unique UNIQUE (provider, request_fingerprint)
);

CREATE TABLE provider_entity_mappings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    entity_type TEXT NOT NULL CHECK (
        entity_type IN ('COMPETITION', 'COMPETITION_SEASON', 'TEAM', 'FIXTURE')
    ),
    provider_entity_id TEXT NOT NULL CHECK (btrim(provider_entity_id) <> ''),
    competition_id UUID REFERENCES competitions(id),
    competition_season_id UUID REFERENCES competition_seasons(id),
    team_id UUID REFERENCES teams(id),
    fixture_id UUID REFERENCES fixtures(id),
    mapping_state TEXT NOT NULL CHECK (
        mapping_state IN (
            'VERIFIED', 'AUTO_HIGH_CONFIDENCE', 'AUTO_PROVISIONAL',
            'REVIEW_REQUIRED', 'UNRESOLVED', 'CONFLICTED'
        )
    ),
    confidence NUMERIC(5, 4) CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    mapping_version TEXT NOT NULL CHECK (btrim(mapping_version) <> ''),
    evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    valid_from TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    valid_to TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT provider_entity_mappings_validity_ordered CHECK (
        valid_to IS NULL OR valid_to > valid_from
    ),
    CONSTRAINT provider_entity_mappings_target_matches_type CHECK (
        (
            mapping_state IN ('VERIFIED', 'AUTO_HIGH_CONFIDENCE', 'AUTO_PROVISIONAL')
            AND (
                (entity_type = 'COMPETITION' AND competition_id IS NOT NULL
                    AND competition_season_id IS NULL AND team_id IS NULL AND fixture_id IS NULL)
                OR (entity_type = 'COMPETITION_SEASON' AND competition_id IS NULL
                    AND competition_season_id IS NOT NULL AND team_id IS NULL AND fixture_id IS NULL)
                OR (entity_type = 'TEAM' AND competition_id IS NULL
                    AND competition_season_id IS NULL AND team_id IS NOT NULL AND fixture_id IS NULL)
                OR (entity_type = 'FIXTURE' AND competition_id IS NULL
                    AND competition_season_id IS NULL AND team_id IS NULL AND fixture_id IS NOT NULL)
            )
        )
        OR (
            mapping_state IN ('REVIEW_REQUIRED', 'UNRESOLVED', 'CONFLICTED')
            AND competition_id IS NULL AND competition_season_id IS NULL
            AND team_id IS NULL AND fixture_id IS NULL
        )
    )
);

CREATE UNIQUE INDEX provider_entity_mappings_one_active_identity
    ON provider_entity_mappings (provider, entity_type, provider_entity_id)
    WHERE valid_to IS NULL;
CREATE INDEX provider_entity_mappings_by_team ON provider_entity_mappings (team_id)
    WHERE team_id IS NOT NULL;
CREATE INDEX provider_entity_mappings_by_fixture ON provider_entity_mappings (fixture_id)
    WHERE fixture_id IS NOT NULL;
