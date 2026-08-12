ALTER TABLE competitions
    ADD COLUMN is_official BOOLEAN NOT NULL DEFAULT TRUE;

CREATE TABLE players (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    canonical_name TEXT NOT NULL CHECK (btrim(canonical_name) <> ''),
    date_of_birth DATE,
    nationality_code TEXT,
    primary_position TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE provider_player_mappings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    provider_player_id TEXT NOT NULL CHECK (btrim(provider_player_id) <> ''),
    player_id UUID REFERENCES players(id),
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
    CONSTRAINT provider_player_mappings_validity_ordered CHECK (
        valid_to IS NULL OR valid_to > valid_from
    ),
    CONSTRAINT provider_player_mappings_target_matches_state CHECK (
        (mapping_state IN ('VERIFIED', 'AUTO_HIGH_CONFIDENCE', 'AUTO_PROVISIONAL') AND player_id IS NOT NULL)
        OR (mapping_state IN ('REVIEW_REQUIRED', 'UNRESOLVED', 'CONFLICTED') AND player_id IS NULL)
    )
);

CREATE UNIQUE INDEX provider_player_mappings_one_active_identity
    ON provider_player_mappings (provider, provider_player_id)
    WHERE valid_to IS NULL;

CREATE TABLE fixture_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    home_score SMALLINT CHECK (home_score IS NULL OR home_score >= 0),
    away_score SMALLINT CHECK (away_score IS NULL OR away_score >= 0),
    result_finality TEXT NOT NULL CHECK (result_finality IN ('PROVISIONAL', 'FINAL')),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    provider_fixture_id TEXT NOT NULL CHECK (btrim(provider_fixture_id) <> ''),
    provider_observed_at TIMESTAMPTZ,
    observed_at TIMESTAMPTZ NOT NULL,
    normalizer_version TEXT NOT NULL CHECK (btrim(normalizer_version) <> ''),
    content_hash TEXT NOT NULL CHECK (btrim(content_hash) <> ''),
    supersedes_result_id UUID REFERENCES fixture_results(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fixture_results_self_supersession CHECK (supersedes_result_id IS NULL OR supersedes_result_id <> id),
    CONSTRAINT fixture_results_provider_hash_unique UNIQUE (fixture_id, provider, content_hash)
);

CREATE INDEX fixture_results_by_fixture_observed ON fixture_results (fixture_id, observed_at DESC);

CREATE VIEW fixture_current_results AS
SELECT result.*
FROM fixture_results AS result
WHERE NOT EXISTS (
    SELECT 1 FROM fixture_results AS replacement
    WHERE replacement.supersedes_result_id = result.id
);

CREATE TABLE team_match_statistics (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    team_id UUID NOT NULL REFERENCES teams(id),
    canonical_stat_key TEXT,
    provider_stat_name TEXT NOT NULL CHECK (btrim(provider_stat_name) <> ''),
    numeric_value NUMERIC(18, 6),
    raw_display_value TEXT,
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    provider_fixture_id TEXT NOT NULL CHECK (btrim(provider_fixture_id) <> ''),
    observed_at TIMESTAMPTZ NOT NULL,
    methodology_version TEXT NOT NULL CHECK (btrim(methodology_version) <> ''),
    content_hash TEXT NOT NULL CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT team_match_statistics_provider_hash_unique UNIQUE (
        fixture_id, team_id, provider, provider_stat_name, content_hash
    )
);

CREATE INDEX team_match_statistics_by_team_fixture_key
    ON team_match_statistics (team_id, fixture_id, canonical_stat_key);

CREATE TABLE fixture_lineups (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    team_id UUID NOT NULL REFERENCES teams(id),
    formation TEXT,
    lineup_status TEXT NOT NULL CHECK (lineup_status IN ('CONFIRMED', 'PARTIAL', 'UNAVAILABLE')),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    provider_fixture_id TEXT NOT NULL CHECK (btrim(provider_fixture_id) <> ''),
    observed_at TIMESTAMPTZ NOT NULL,
    content_hash TEXT NOT NULL CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fixture_lineups_provider_hash_unique UNIQUE (fixture_id, team_id, provider, content_hash)
);

CREATE INDEX fixture_lineups_by_fixture_team ON fixture_lineups (fixture_id, team_id, observed_at DESC);

CREATE TABLE fixture_lineup_players (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lineup_id UUID NOT NULL REFERENCES fixture_lineups(id),
    player_id UUID REFERENCES players(id),
    provider_player_id TEXT,
    role TEXT,
    shirt_number SMALLINT CHECK (shirt_number IS NULL OR shirt_number > 0),
    is_starter BOOLEAN NOT NULL,
    tactical_row SMALLINT,
    tactical_order SMALLINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fixture_lineup_players_identity_evidence CHECK (
        player_id IS NOT NULL OR provider_player_id IS NOT NULL
    ),
    CONSTRAINT fixture_lineup_players_position_unique UNIQUE (lineup_id, is_starter, tactical_row, tactical_order)
);

CREATE TABLE player_match_statistics (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    team_id UUID NOT NULL REFERENCES teams(id),
    player_id UUID REFERENCES players(id),
    provider_player_id TEXT,
    minutes_played SMALLINT CHECK (minutes_played IS NULL OR minutes_played >= 0),
    position TEXT,
    is_starter BOOLEAN,
    is_substitute BOOLEAN,
    rating NUMERIC(6, 3),
    metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    provider_fixture_id TEXT NOT NULL CHECK (btrim(provider_fixture_id) <> ''),
    observed_at TIMESTAMPTZ NOT NULL,
    methodology_version TEXT NOT NULL CHECK (btrim(methodology_version) <> ''),
    content_hash TEXT NOT NULL CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT player_match_statistics_identity_evidence CHECK (
        player_id IS NOT NULL OR provider_player_id IS NOT NULL
    ),
    CONSTRAINT player_match_statistics_provider_hash_unique UNIQUE (
        fixture_id, team_id, provider, provider_player_id, content_hash
    )
);

CREATE INDEX player_match_statistics_by_player_fixture
    ON player_match_statistics (player_id, fixture_id)
    WHERE player_id IS NOT NULL;

CREATE TABLE fixture_ingestion_states (
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    provider_fixture_id TEXT NOT NULL CHECK (btrim(provider_fixture_id) <> ''),
    domain TEXT NOT NULL CHECK (domain IN ('RESULT', 'LINEUP', 'TEAM_STATS', 'PLAYER_BOX')),
    state TEXT NOT NULL CHECK (state IN ('COMPLETE', 'UNAVAILABLE', 'PARTIAL', 'RETRY_ELIGIBLE', 'NOT_REQUIRED')),
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    observed_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (fixture_id, provider, domain)
);

CREATE TABLE fixture_coverage_observations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    coverage_class TEXT NOT NULL CHECK (
        coverage_class IN ('A_RICH', 'B_BROAD', 'C_BASIC', 'D_DEGRADED', 'U_UNKNOWN')
    ),
    rationale JSONB NOT NULL DEFAULT '{}'::jsonb,
    observed_at TIMESTAMPTZ NOT NULL,
    content_hash TEXT NOT NULL CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fixture_coverage_observations_hash_unique UNIQUE (fixture_id, provider, content_hash)
);

CREATE INDEX fixture_coverage_observations_by_fixture
    ON fixture_coverage_observations (fixture_id, observed_at DESC);
