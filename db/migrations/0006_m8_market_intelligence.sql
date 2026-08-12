CREATE TABLE william_hill_evidence_observations (
    id UUID PRIMARY KEY,
    evidence_schema_version TEXT NOT NULL CHECK (btrim(evidence_schema_version) <> ''),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    evidence_scope TEXT NOT NULL CHECK (evidence_scope IN ('FIXTURE', 'MARKET')),
    market TEXT CHECK (market IN ('MATCH_RESULT_1X2', 'BTTS', 'TOTAL_GOALS_2_5')),
    evidence_state TEXT NOT NULL CHECK (
        evidence_state IN ('WH_CONFIRMED', 'WH_ASSUMED', 'WH_UNAVAILABLE')
    ),
    reason_code TEXT NOT NULL CHECK (btrim(reason_code) <> ''),
    source_provider TEXT CHECK (
        source_provider IS NULL OR source_provider IN ('ODDS_API_IO', 'THE_ODDS_API')
    ),
    provider_event_id TEXT,
    provider_fixture_mapping_id UUID REFERENCES provider_entity_mappings(id),
    explicit_unavailability BOOLEAN NOT NULL DEFAULT FALSE,
    reliable_live_evidence BOOLEAN NOT NULL DEFAULT FALSE,
    provider_updated_at TIMESTAMPTZ,
    observed_at TIMESTAMPTZ NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT wh_evidence_scope_shape CHECK (
        (evidence_scope = 'FIXTURE' AND market IS NULL)
        OR (evidence_scope = 'MARKET' AND market IS NOT NULL)
    ),
    CONSTRAINT wh_unavailable_requires_positive_evidence CHECK (
        evidence_state <> 'WH_UNAVAILABLE'
        OR (explicit_unavailability AND reliable_live_evidence)
    ),
    CONSTRAINT wh_evidence_timestamp_order CHECK (retrieved_at >= observed_at)
);

CREATE INDEX william_hill_evidence_by_fixture_time
    ON william_hill_evidence_observations (fixture_id, market, observed_at DESC);

CREATE TABLE market_quote_observations (
    id UUID PRIMARY KEY,
    quote_schema_version TEXT NOT NULL CHECK (btrim(quote_schema_version) <> ''),
    normalization_policy_version TEXT NOT NULL CHECK (
        btrim(normalization_policy_version) <> ''
    ),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    bookmaker TEXT NOT NULL CHECK (bookmaker = 'WILLIAM_HILL'),
    market TEXT NOT NULL CHECK (
        market IN ('MATCH_RESULT_1X2', 'BTTS', 'TOTAL_GOALS_2_5')
    ),
    line NUMERIC(5, 2),
    outcome TEXT NOT NULL CHECK (outcome IN ('HOME', 'DRAW', 'AWAY', 'YES', 'NO', 'OVER', 'UNDER')),
    decimal_odds NUMERIC(18, 8) NOT NULL CHECK (decimal_odds > 1),
    raw_implied_probability NUMERIC(18, 12) NOT NULL CHECK (
        raw_implied_probability > 0 AND raw_implied_probability < 1
    ),
    source_provider TEXT NOT NULL CHECK (source_provider IN ('ODDS_API_IO', 'THE_ODDS_API')),
    provider_event_id TEXT NOT NULL CHECK (btrim(provider_event_id) <> ''),
    provider_bookmaker_id TEXT NOT NULL CHECK (btrim(provider_bookmaker_id) <> ''),
    provider_market_key TEXT NOT NULL CHECK (btrim(provider_market_key) <> ''),
    provider_fixture_mapping_id UUID NOT NULL REFERENCES provider_entity_mappings(id),
    provider_updated_at TIMESTAMPTZ,
    provider_timestamp_state TEXT NOT NULL CHECK (
        provider_timestamp_state IN ('PRESENT', 'ABSENT')
    ),
    observed_at TIMESTAMPTZ NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL,
    provider_request_id UUID REFERENCES provider_requests(id),
    usage_operation_id UUID REFERENCES usage_ledger(operation_id),
    evidence_observation_id UUID NOT NULL REFERENCES william_hill_evidence_observations(id),
    evidence_state TEXT NOT NULL CHECK (evidence_state = 'WH_CONFIRMED'),
    quote_hash TEXT NOT NULL UNIQUE CHECK (btrim(quote_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT market_quote_domain_shape CHECK (
        (market = 'MATCH_RESULT_1X2' AND line IS NULL AND outcome IN ('HOME', 'DRAW', 'AWAY'))
        OR (market = 'BTTS' AND line IS NULL AND outcome IN ('YES', 'NO'))
        OR (market = 'TOTAL_GOALS_2_5' AND line = 2.5 AND outcome IN ('OVER', 'UNDER'))
    ),
    CONSTRAINT market_quote_provider_timestamp_shape CHECK (
        (provider_timestamp_state = 'PRESENT' AND provider_updated_at IS NOT NULL)
        OR (provider_timestamp_state = 'ABSENT' AND provider_updated_at IS NULL)
    ),
    CONSTRAINT market_quote_timestamp_order CHECK (retrieved_at >= observed_at)
);

CREATE INDEX market_quotes_by_fixture_market_time
    ON market_quote_observations (fixture_id, market, observed_at DESC);

CREATE TABLE market_snapshots (
    id UUID PRIMARY KEY,
    market_snapshot_schema_version TEXT NOT NULL CHECK (
        btrim(market_snapshot_schema_version) <> ''
    ),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    bookmaker TEXT NOT NULL CHECK (bookmaker = 'WILLIAM_HILL'),
    market TEXT NOT NULL CHECK (
        market IN ('MATCH_RESULT_1X2', 'BTTS', 'TOTAL_GOALS_2_5')
    ),
    line NUMERIC(5, 2),
    source_provider TEXT NOT NULL CHECK (source_provider IN ('ODDS_API_IO', 'THE_ODDS_API')),
    provider_event_id TEXT NOT NULL CHECK (btrim(provider_event_id) <> ''),
    home_quote_id UUID REFERENCES market_quote_observations(id),
    draw_quote_id UUID REFERENCES market_quote_observations(id),
    away_quote_id UUID REFERENCES market_quote_observations(id),
    yes_quote_id UUID REFERENCES market_quote_observations(id),
    no_quote_id UUID REFERENCES market_quote_observations(id),
    over_quote_id UUID REFERENCES market_quote_observations(id),
    under_quote_id UUID REFERENCES market_quote_observations(id),
    completion_state TEXT NOT NULL CHECK (completion_state IN ('COMPLETE', 'INCOMPLETE')),
    evidence_state TEXT NOT NULL CHECK (evidence_state = 'WH_CONFIRMED'),
    raw_implied_probabilities JSONB,
    overround NUMERIC(18, 12),
    fair_probabilities JSONB,
    devig_method TEXT,
    devig_version TEXT,
    overround_state TEXT NOT NULL CHECK (
        overround_state IN ('NORMAL', 'NEGATIVE', 'EXTREME', 'UNAVAILABLE')
    ),
    freshness_policy_version TEXT NOT NULL CHECK (btrim(freshness_policy_version) <> ''),
    freshness_state TEXT NOT NULL CHECK (freshness_state IN ('FRESH', 'AGING', 'STALE', 'UNKNOWN')),
    evidence_quality_state TEXT NOT NULL CHECK (
        evidence_quality_state IN ('SINGLE_SOURCE', 'CONSISTENT', 'CONFLICTED', 'INCOMPLETE')
    ),
    provider_updated_at TIMESTAMPTZ,
    observed_at TIMESTAMPTZ NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT market_snapshot_domain_shape CHECK (
        (market = 'MATCH_RESULT_1X2' AND line IS NULL
            AND yes_quote_id IS NULL AND no_quote_id IS NULL
            AND over_quote_id IS NULL AND under_quote_id IS NULL)
        OR (market = 'BTTS' AND line IS NULL
            AND home_quote_id IS NULL AND draw_quote_id IS NULL AND away_quote_id IS NULL
            AND over_quote_id IS NULL AND under_quote_id IS NULL)
        OR (market = 'TOTAL_GOALS_2_5' AND line = 2.5
            AND home_quote_id IS NULL AND draw_quote_id IS NULL AND away_quote_id IS NULL
            AND yes_quote_id IS NULL AND no_quote_id IS NULL)
    ),
    CONSTRAINT market_snapshot_completeness_coherent CHECK (
        (completion_state = 'COMPLETE' AND (
            (market = 'MATCH_RESULT_1X2' AND home_quote_id IS NOT NULL
                AND draw_quote_id IS NOT NULL AND away_quote_id IS NOT NULL)
            OR (market = 'BTTS' AND yes_quote_id IS NOT NULL AND no_quote_id IS NOT NULL)
            OR (market = 'TOTAL_GOALS_2_5' AND over_quote_id IS NOT NULL
                AND under_quote_id IS NOT NULL)
        ))
        OR (completion_state = 'INCOMPLETE' AND (
            (market = 'MATCH_RESULT_1X2'
                AND (home_quote_id IS NULL OR draw_quote_id IS NULL OR away_quote_id IS NULL))
            OR (market = 'BTTS' AND (yes_quote_id IS NULL OR no_quote_id IS NULL))
            OR (market = 'TOTAL_GOALS_2_5'
                AND (over_quote_id IS NULL OR under_quote_id IS NULL))
        ))
    ),
    CONSTRAINT market_snapshot_has_quote CHECK (
        num_nonnulls(
            home_quote_id, draw_quote_id, away_quote_id, yes_quote_id, no_quote_id,
            over_quote_id, under_quote_id
        ) > 0
    ),
    CONSTRAINT market_snapshot_devig_coherent CHECK (
        (completion_state = 'COMPLETE' AND raw_implied_probabilities IS NOT NULL
            AND overround IS NOT NULL AND fair_probabilities IS NOT NULL
            AND devig_method = 'PROPORTIONAL'
            AND devig_version = 'proportional-devig-v1.0.0'
            AND overround_state <> 'UNAVAILABLE')
        OR (completion_state = 'INCOMPLETE' AND raw_implied_probabilities IS NULL
            AND overround IS NULL AND fair_probabilities IS NULL
            AND devig_method IS NULL AND devig_version IS NULL
            AND overround_state = 'UNAVAILABLE')
    ),
    CONSTRAINT market_snapshot_timestamp_order CHECK (retrieved_at >= observed_at)
);

CREATE INDEX market_snapshots_by_fixture_market_time
    ON market_snapshots (fixture_id, market, observed_at DESC);

CREATE TABLE market_intelligence_snapshots (
    id UUID PRIMARY KEY,
    market_intelligence_schema_version TEXT NOT NULL CHECK (
        btrim(market_intelligence_schema_version) <> ''
    ),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    prediction_snapshot_id UUID REFERENCES prediction_snapshots(id),
    market_snapshot_id UUID NOT NULL REFERENCES market_snapshots(id),
    market TEXT NOT NULL CHECK (
        market IN ('MATCH_RESULT_1X2', 'BTTS', 'TOTAL_GOALS_2_5')
    ),
    outcome TEXT NOT NULL CHECK (outcome IN ('HOME', 'DRAW', 'AWAY', 'YES', 'NO', 'OVER', 'UNDER')),
    comparison_scope TEXT NOT NULL CHECK (
        comparison_scope IN ('PRODUCTION', 'SHADOW', 'RESEARCH', 'NON_PRODUCTION', 'MARKET_ONLY')
    ),
    comparison_state TEXT NOT NULL CHECK (
        comparison_state IN (
            'COMPARISON_AVAILABLE', 'NO_CHAMPION', 'NO_COMPATIBLE_PREDICTION',
            'INCOMPLETE_MARKET', 'CONFLICTED_MARKET'
        )
    ),
    probability_source TEXT NOT NULL CHECK (probability_source IN ('RAW', 'CALIBRATED', 'NONE')),
    model_probability NUMERIC(18, 12),
    market_fair_probability NUMERIC(18, 12),
    offered_decimal_odds NUMERIC(18, 8),
    model_fair_odds NUMERIC(18, 8),
    edge NUMERIC(18, 12),
    edge_pp NUMERIC(18, 8),
    expected_value NUMERIC(18, 12),
    devig_version TEXT NOT NULL CHECK (btrim(devig_version) <> ''),
    freshness_policy_version TEXT NOT NULL CHECK (btrim(freshness_policy_version) <> ''),
    freshness_state TEXT NOT NULL CHECK (freshness_state IN ('FRESH', 'AGING', 'STALE', 'UNKNOWN')),
    evidence_state TEXT NOT NULL CHECK (
        evidence_state IN ('WH_CONFIRMED', 'WH_ASSUMED', 'WH_UNAVAILABLE')
    ),
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT market_intelligence_domain_shape CHECK (
        (market = 'MATCH_RESULT_1X2' AND outcome IN ('HOME', 'DRAW', 'AWAY'))
        OR (market = 'BTTS' AND outcome IN ('YES', 'NO'))
        OR (market = 'TOTAL_GOALS_2_5' AND outcome IN ('OVER', 'UNDER'))
    ),
    CONSTRAINT market_intelligence_comparison_shape CHECK (
        (comparison_state = 'COMPARISON_AVAILABLE'
            AND prediction_snapshot_id IS NOT NULL
            AND probability_source IN ('RAW', 'CALIBRATED')
            AND model_probability IS NOT NULL
            AND market_fair_probability IS NOT NULL
            AND offered_decimal_odds IS NOT NULL
            AND model_fair_odds IS NOT NULL
            AND edge IS NOT NULL AND edge_pp IS NOT NULL AND expected_value IS NOT NULL)
        OR (comparison_state <> 'COMPARISON_AVAILABLE'
            AND probability_source = 'NONE'
            AND model_probability IS NULL AND edge IS NULL AND edge_pp IS NULL
            AND model_fair_odds IS NULL AND expected_value IS NULL)
    )
);

CREATE INDEX market_intelligence_by_fixture_time
    ON market_intelligence_snapshots (fixture_id, market, created_at DESC);

CREATE FUNCTION prevent_m8_immutable_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER william_hill_evidence_immutable
    BEFORE UPDATE OR DELETE ON william_hill_evidence_observations
    FOR EACH ROW EXECUTE FUNCTION prevent_m8_immutable_mutation();
CREATE TRIGGER market_quote_observations_immutable
    BEFORE UPDATE OR DELETE ON market_quote_observations
    FOR EACH ROW EXECUTE FUNCTION prevent_m8_immutable_mutation();
CREATE TRIGGER market_snapshots_immutable
    BEFORE UPDATE OR DELETE ON market_snapshots
    FOR EACH ROW EXECUTE FUNCTION prevent_m8_immutable_mutation();
CREATE TRIGGER market_intelligence_snapshots_immutable
    BEFORE UPDATE OR DELETE ON market_intelligence_snapshots
    FOR EACH ROW EXECUTE FUNCTION prevent_m8_immutable_mutation();

CREATE FUNCTION validate_m8_fixture_mapping() RETURNS trigger AS $$
DECLARE
    mapping_row provider_entity_mappings%ROWTYPE;
BEGIN
    IF NEW.provider_fixture_mapping_id IS NULL THEN
        IF TG_TABLE_NAME = 'william_hill_evidence_observations'
           AND NEW.evidence_state = 'WH_ASSUMED' THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'confirmed market evidence requires an exact fixture mapping';
    END IF;
    SELECT * INTO STRICT mapping_row
    FROM provider_entity_mappings WHERE id = NEW.provider_fixture_mapping_id;
    IF mapping_row.entity_type <> 'FIXTURE'
       OR mapping_row.mapping_state <> 'VERIFIED'
       OR mapping_row.fixture_id <> NEW.fixture_id
       OR upper(mapping_row.provider) <> NEW.source_provider
       OR mapping_row.provider_entity_id <> NEW.provider_event_id THEN
        RAISE EXCEPTION 'market evidence fixture mapping is not exact and verified';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER william_hill_evidence_fixture_mapping
    BEFORE INSERT ON william_hill_evidence_observations
    FOR EACH ROW EXECUTE FUNCTION validate_m8_fixture_mapping();
CREATE TRIGGER market_quote_fixture_mapping
    BEFORE INSERT ON market_quote_observations
    FOR EACH ROW EXECUTE FUNCTION validate_m8_fixture_mapping();

CREATE FUNCTION validate_m8_quote_evidence() RETURNS trigger AS $$
DECLARE
    evidence_row william_hill_evidence_observations%ROWTYPE;
BEGIN
    SELECT * INTO STRICT evidence_row
    FROM william_hill_evidence_observations WHERE id = NEW.evidence_observation_id;
    IF evidence_row.fixture_id <> NEW.fixture_id
       OR evidence_row.evidence_scope <> 'MARKET'
       OR evidence_row.market <> NEW.market
       OR evidence_row.evidence_state <> 'WH_CONFIRMED' THEN
        RAISE EXCEPTION 'quote evidence is not compatible with the quote';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER market_quote_evidence_compatibility
    BEFORE INSERT ON market_quote_observations
    FOR EACH ROW EXECUTE FUNCTION validate_m8_quote_evidence();

CREATE FUNCTION validate_m8_quote_math() RETURNS trigger AS $$
BEGIN
    IF abs(NEW.raw_implied_probability - (1::numeric / NEW.decimal_odds)) > 0.000000000001 THEN
        RAISE EXCEPTION 'quote raw implied probability does not equal 1/decimal odds';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER market_quote_math_compatibility
    BEFORE INSERT ON market_quote_observations
    FOR EACH ROW EXECUTE FUNCTION validate_m8_quote_math();

CREATE FUNCTION validate_m8_snapshot_quotes() RETURNS trigger AS $$
DECLARE
    quote_id UUID;
    quote_row market_quote_observations%ROWTYPE;
BEGIN
    FOREACH quote_id IN ARRAY ARRAY[
        NEW.home_quote_id, NEW.draw_quote_id, NEW.away_quote_id,
        NEW.yes_quote_id, NEW.no_quote_id, NEW.over_quote_id, NEW.under_quote_id
    ] LOOP
        IF quote_id IS NULL THEN CONTINUE; END IF;
        SELECT * INTO STRICT quote_row FROM market_quote_observations WHERE id = quote_id;
        IF quote_row.fixture_id <> NEW.fixture_id
           OR quote_row.market <> NEW.market
       OR quote_row.source_provider <> NEW.source_provider
       OR quote_row.provider_event_id <> NEW.provider_event_id
           OR quote_row.line IS DISTINCT FROM NEW.line
           OR quote_row.provider_updated_at IS DISTINCT FROM NEW.provider_updated_at
           OR quote_row.observed_at <> NEW.observed_at
           OR quote_row.retrieved_at <> NEW.retrieved_at THEN
            RAISE EXCEPTION 'market snapshot quote is not compatible with its snapshot';
        END IF;
    END LOOP;
    IF (NEW.home_quote_id IS NOT NULL AND (
            SELECT outcome FROM market_quote_observations WHERE id = NEW.home_quote_id
        ) <> 'HOME')
       OR (NEW.draw_quote_id IS NOT NULL AND (
            SELECT outcome FROM market_quote_observations WHERE id = NEW.draw_quote_id
        ) <> 'DRAW')
       OR (NEW.away_quote_id IS NOT NULL AND (
            SELECT outcome FROM market_quote_observations WHERE id = NEW.away_quote_id
        ) <> 'AWAY')
       OR (NEW.yes_quote_id IS NOT NULL AND (
            SELECT outcome FROM market_quote_observations WHERE id = NEW.yes_quote_id
        ) <> 'YES')
       OR (NEW.no_quote_id IS NOT NULL AND (
            SELECT outcome FROM market_quote_observations WHERE id = NEW.no_quote_id
        ) <> 'NO')
       OR (NEW.over_quote_id IS NOT NULL AND (
            SELECT outcome FROM market_quote_observations WHERE id = NEW.over_quote_id
        ) <> 'OVER')
       OR (NEW.under_quote_id IS NOT NULL AND (
            SELECT outcome FROM market_quote_observations WHERE id = NEW.under_quote_id
        ) <> 'UNDER') THEN
        RAISE EXCEPTION 'market snapshot quote outcome is attached to the wrong slot';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER market_snapshot_quote_compatibility
    BEFORE INSERT ON market_snapshots
    FOR EACH ROW EXECUTE FUNCTION validate_m8_snapshot_quotes();

CREATE FUNCTION validate_m8_snapshot_math() RETURNS trigger AS $$
DECLARE
    first_odds NUMERIC;
    second_odds NUMERIC;
    third_odds NUMERIC;
    first_key TEXT;
    second_key TEXT;
    third_key TEXT;
    total_implied NUMERIC;
BEGIN
    IF NEW.completion_state = 'INCOMPLETE' THEN
        RETURN NEW;
    END IF;
    IF NEW.market = 'MATCH_RESULT_1X2' THEN
        SELECT decimal_odds INTO STRICT first_odds
        FROM market_quote_observations WHERE id = NEW.home_quote_id;
        SELECT decimal_odds INTO STRICT second_odds
        FROM market_quote_observations WHERE id = NEW.draw_quote_id;
        SELECT decimal_odds INTO STRICT third_odds
        FROM market_quote_observations WHERE id = NEW.away_quote_id;
        first_key := 'HOME'; second_key := 'DRAW'; third_key := 'AWAY';
    ELSIF NEW.market = 'BTTS' THEN
        SELECT decimal_odds INTO STRICT first_odds
        FROM market_quote_observations WHERE id = NEW.yes_quote_id;
        SELECT decimal_odds INTO STRICT second_odds
        FROM market_quote_observations WHERE id = NEW.no_quote_id;
        first_key := 'YES'; second_key := 'NO';
    ELSE
        SELECT decimal_odds INTO STRICT first_odds
        FROM market_quote_observations WHERE id = NEW.over_quote_id;
        SELECT decimal_odds INTO STRICT second_odds
        FROM market_quote_observations WHERE id = NEW.under_quote_id;
        first_key := 'OVER'; second_key := 'UNDER';
    END IF;
    total_implied := (1 / first_odds) + (1 / second_odds)
        + CASE WHEN third_odds IS NULL THEN 0 ELSE (1 / third_odds) END;
    IF NOT (NEW.raw_implied_probabilities ? first_key)
       OR NOT (NEW.raw_implied_probabilities ? second_key)
       OR NOT (NEW.fair_probabilities ? first_key)
       OR NOT (NEW.fair_probabilities ? second_key)
       OR (third_key IS NOT NULL AND (
            NOT (NEW.raw_implied_probabilities ? third_key)
            OR NOT (NEW.fair_probabilities ? third_key)
       ))
       OR abs(NEW.overround - (total_implied - 1)) > 0.000000000001
       OR abs((NEW.raw_implied_probabilities ->> first_key)::numeric - (1 / first_odds))
            > 0.000000000001
       OR abs((NEW.raw_implied_probabilities ->> second_key)::numeric - (1 / second_odds))
            > 0.000000000001
       OR abs((NEW.fair_probabilities ->> first_key)::numeric
            - ((1 / first_odds) / total_implied)) > 0.000000000001
       OR abs((NEW.fair_probabilities ->> second_key)::numeric
            - ((1 / second_odds) / total_implied)) > 0.000000000001
       OR (third_key IS NOT NULL AND (
            abs((NEW.raw_implied_probabilities ->> third_key)::numeric - (1 / third_odds))
                > 0.000000000001
            OR abs((NEW.fair_probabilities ->> third_key)::numeric
                - ((1 / third_odds) / total_implied)) > 0.000000000001
       )) THEN
        RAISE EXCEPTION 'market snapshot de-vig mathematics is inconsistent with its quotes';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER market_snapshot_math_compatibility
    BEFORE INSERT ON market_snapshots
    FOR EACH ROW EXECUTE FUNCTION validate_m8_snapshot_math();

CREATE FUNCTION validate_m8_intelligence_links() RETURNS trigger AS $$
DECLARE
    market_row market_snapshots%ROWTYPE;
    prediction_row prediction_snapshots%ROWTYPE;
BEGIN
    SELECT * INTO STRICT market_row FROM market_snapshots WHERE id = NEW.market_snapshot_id;
    IF market_row.fixture_id <> NEW.fixture_id OR market_row.market <> NEW.market THEN
        RAISE EXCEPTION 'market intelligence snapshot market link is incompatible';
    END IF;
    IF NEW.prediction_snapshot_id IS NOT NULL THEN
        SELECT * INTO STRICT prediction_row
        FROM prediction_snapshots WHERE id = NEW.prediction_snapshot_id;
        IF prediction_row.fixture_id <> NEW.fixture_id THEN
            RAISE EXCEPTION 'market intelligence prediction belongs to another fixture';
        END IF;
        IF NEW.comparison_scope = 'PRODUCTION' AND prediction_row.registry_role <> 'CHAMPION' THEN
            RAISE EXCEPTION 'production comparison requires a champion prediction snapshot';
        ELSIF NEW.comparison_scope = 'SHADOW'
              AND prediction_row.registry_role <> 'CHALLENGER' THEN
            RAISE EXCEPTION 'shadow comparison requires a challenger prediction snapshot';
        ELSIF NEW.comparison_scope IN ('RESEARCH', 'NON_PRODUCTION')
              AND prediction_row.registry_role <> 'RESEARCH' THEN
            RAISE EXCEPTION 'research comparison requires a research prediction snapshot';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER market_intelligence_link_compatibility
    BEFORE INSERT ON market_intelligence_snapshots
    FOR EACH ROW EXECUTE FUNCTION validate_m8_intelligence_links();
