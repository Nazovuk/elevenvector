CREATE TABLE daily_decision_runs (
    id UUID PRIMARY KEY,
    schema_version TEXT NOT NULL CHECK (btrim(schema_version) <> ''),
    report_date DATE NOT NULL,
    as_of TIMESTAMPTZ NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('PRODUCTION', 'RESEARCH', 'SHADOW')),
    pool_mode TEXT NOT NULL CHECK (pool_mode IN ('AUTOMATIC', 'USER_SELECTED')),
    s0_count INTEGER NOT NULL CHECK (s0_count >= 0),
    s1_retained_count INTEGER NOT NULL CHECK (s1_retained_count >= 0),
    s2_candidate_count INTEGER NOT NULL CHECK (s2_candidate_count >= 0),
    candidate_count INTEGER NOT NULL CHECK (candidate_count >= 0),
    actionable_count INTEGER NOT NULL CHECK (actionable_count >= 0),
    primary_count INTEGER NOT NULL CHECK (
        primary_count >= 0 AND primary_count <= 5 AND primary_count <= actionable_count
    ),
    production_status TEXT NOT NULL CHECK (btrim(production_status) <> ''),
    daily_funnel_policy_version TEXT NOT NULL CHECK (btrim(daily_funnel_policy_version) <> ''),
    decision_policy_version TEXT NOT NULL CHECK (btrim(decision_policy_version) <> ''),
    ranking_policy_version TEXT NOT NULL CHECK (btrim(ranking_policy_version) <> ''),
    cost_policy_version TEXT NOT NULL CHECK (btrim(cost_policy_version) <> ''),
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT daily_run_funnel_counts CHECK (
        s1_retained_count <= s0_count AND s2_candidate_count <= s1_retained_count
    ),
    CONSTRAINT no_champion_no_production_actions CHECK (
        mode <> 'PRODUCTION' OR production_status <> 'NO_PRODUCTION_CHAMPION'
        OR actionable_count = 0
    )
);

CREATE INDEX daily_decision_runs_by_date ON daily_decision_runs (report_date, as_of DESC);

CREATE TABLE decision_snapshots (
    id UUID PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES daily_decision_runs(id),
    schema_version TEXT NOT NULL CHECK (btrim(schema_version) <> ''),
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    market TEXT NOT NULL CHECK (market IN ('MATCH_RESULT_1X2', 'BTTS', 'TOTAL_GOALS_2_5')),
    outcome TEXT NOT NULL CHECK (outcome IN ('HOME', 'DRAW', 'AWAY', 'YES', 'NO', 'OVER', 'UNDER')),
    prediction_snapshot_id UUID REFERENCES prediction_snapshots(id),
    market_intelligence_snapshot_id UUID REFERENCES market_intelligence_snapshots(id),
    decision_policy_version TEXT NOT NULL CHECK (btrim(decision_policy_version) <> ''),
    mode TEXT NOT NULL CHECK (mode IN ('PRODUCTION', 'RESEARCH', 'SHADOW')),
    stage TEXT NOT NULL CHECK (stage IN ('S0', 'S1', 'S2', 'S3', 'S4')),
    prediction_stage TEXT CHECK (
        prediction_stage IS NULL OR prediction_stage IN (
            'EARLY', 'PRE_XI', 'CONFIRMED_XI', 'FINAL_PRE_KICKOFF'
        )
    ),
    state TEXT NOT NULL CHECK (state IN (
        'PASS_DATA', 'PASS_MARKET', 'PASS_NO_EDGE', 'PASS_UNCERTAINTY',
        'WATCH', 'CANDIDATE', 'ACTIONABLE', 'WITHDRAWN', 'EXPIRED'
    )),
    reason_codes JSONB NOT NULL CHECK (jsonb_typeof(reason_codes) = 'array'),
    robustness_tier TEXT NOT NULL CHECK (robustness_tier IN ('R0', 'R1', 'R2', 'R3')),
    feq NUMERIC(8,4) CHECK (feq IS NULL OR feq BETWEEN 0 AND 100),
    baq NUMERIC(8,4) NOT NULL CHECK (baq BETWEEN 0 AND 100),
    model_probability NUMERIC(18,12),
    market_fair_probability NUMERIC(18,12),
    offered_odds NUMERIC(18,8),
    edge NUMERIC(18,12),
    expected_value NUMERIC(18,12),
    odds_break_even NUMERIC(18,8),
    odds_required NUMERIC(18,8),
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    correlation_group TEXT NOT NULL CHECK (btrim(correlation_group) <> ''),
    rank SMALLINT CHECK (rank IS NULL OR rank BETWEEN 1 AND 5),
    rank_tier TEXT,
    near_tie BOOLEAN NOT NULL DEFAULT FALSE,
    previous_decision_id UUID REFERENCES decision_snapshots(id),
    decided_at TIMESTAMPTZ NOT NULL,
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT decision_market_outcome_shape CHECK (
        (market = 'MATCH_RESULT_1X2' AND outcome IN ('HOME', 'DRAW', 'AWAY'))
        OR (market = 'BTTS' AND outcome IN ('YES', 'NO'))
        OR (market = 'TOTAL_GOALS_2_5' AND outcome IN ('OVER', 'UNDER'))
    ),
    CONSTRAINT decision_primary_shape CHECK (
        (is_primary AND state = 'ACTIONABLE' AND rank IS NOT NULL)
        OR (NOT is_primary AND rank IS NULL)
    ),
    CONSTRAINT decision_actionable_evidence CHECK (
        state <> 'ACTIONABLE' OR (
            prediction_snapshot_id IS NOT NULL
            AND market_intelligence_snapshot_id IS NOT NULL
            AND model_probability IS NOT NULL
            AND market_fair_probability IS NOT NULL
            AND offered_odds IS NOT NULL
            AND edge IS NOT NULL AND expected_value IS NOT NULL
            AND feq IS NOT NULL
        )
    ),
    CONSTRAINT decision_lifecycle_link CHECK (
        state <> 'WITHDRAWN' OR previous_decision_id IS NOT NULL
    )
);

CREATE INDEX decision_snapshots_by_fixture_time
    ON decision_snapshots (fixture_id, market, outcome, decided_at DESC);
CREATE INDEX decision_snapshots_by_run_rank ON decision_snapshots (run_id, rank);
CREATE UNIQUE INDEX decision_one_primary_per_fixture
    ON decision_snapshots (run_id, fixture_id) WHERE is_primary;

CREATE TABLE decision_cost_summaries (
    id UUID PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES daily_decision_runs(id),
    provider TEXT NOT NULL CHECK (btrim(provider) <> ''),
    used_today INTEGER NOT NULL CHECK (used_today >= 0),
    estimated_planned INTEGER NOT NULL CHECK (estimated_planned >= 0),
    known_remaining INTEGER CHECK (known_remaining IS NULL OR known_remaining >= 0),
    reserve INTEGER NOT NULL CHECK (reserve >= 0),
    cache_hit_count INTEGER NOT NULL CHECK (cache_hit_count >= 0),
    real_request_count INTEGER NOT NULL CHECK (real_request_count >= 0),
    blocked_count INTEGER NOT NULL CHECK (blocked_count >= 0),
    monetary_cost_gbp NUMERIC(18,6) NOT NULL CHECK (monetary_cost_gbp >= 0),
    status TEXT NOT NULL CHECK (status IN ('OK', 'RESERVE_PRESSURE', 'BLOCKED', 'UNKNOWN_QUOTA')),
    cost_policy_version TEXT NOT NULL CHECK (btrim(cost_policy_version) <> ''),
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT free_only_no_cost CHECK (monetary_cost_gbp = 0)
);

CREATE UNIQUE INDEX decision_cost_summary_provider_per_run
    ON decision_cost_summaries (run_id, provider);

CREATE FUNCTION prevent_m9_immutable_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER daily_decision_runs_immutable
BEFORE UPDATE OR DELETE ON daily_decision_runs
FOR EACH ROW EXECUTE FUNCTION prevent_m9_immutable_mutation();

CREATE TRIGGER decision_snapshots_immutable
BEFORE UPDATE OR DELETE ON decision_snapshots
FOR EACH ROW EXECUTE FUNCTION prevent_m9_immutable_mutation();

CREATE TRIGGER decision_cost_summaries_immutable
BEFORE UPDATE OR DELETE ON decision_cost_summaries
FOR EACH ROW EXECUTE FUNCTION prevent_m9_immutable_mutation();

CREATE FUNCTION validate_decision_links() RETURNS trigger AS $$
DECLARE
    prediction_fixture UUID;
    intelligence_fixture UUID;
    intelligence_prediction UUID;
    run_mode TEXT;
    run_status TEXT;
BEGIN
    SELECT mode, production_status INTO run_mode, run_status
    FROM daily_decision_runs WHERE id = NEW.run_id;
    IF NEW.mode <> run_mode THEN
        RAISE EXCEPTION 'decision mode must match daily run mode';
    END IF;
    IF NEW.mode = 'PRODUCTION' AND run_status = 'NO_PRODUCTION_CHAMPION'
       AND NEW.state = 'ACTIONABLE' THEN
        RAISE EXCEPTION 'no-champion production run cannot persist ACTIONABLE';
    END IF;
    IF NEW.prediction_snapshot_id IS NOT NULL THEN
        SELECT fixture_id INTO prediction_fixture FROM prediction_snapshots
        WHERE id = NEW.prediction_snapshot_id;
        IF prediction_fixture <> NEW.fixture_id THEN
            RAISE EXCEPTION 'prediction fixture mismatch';
        END IF;
    END IF;
    IF NEW.market_intelligence_snapshot_id IS NOT NULL THEN
        SELECT fixture_id, prediction_snapshot_id INTO intelligence_fixture, intelligence_prediction
        FROM market_intelligence_snapshots WHERE id = NEW.market_intelligence_snapshot_id;
        IF intelligence_fixture <> NEW.fixture_id THEN
            RAISE EXCEPTION 'market intelligence fixture mismatch';
        END IF;
        IF NEW.prediction_snapshot_id IS NOT NULL AND intelligence_prediction <> NEW.prediction_snapshot_id THEN
            RAISE EXCEPTION 'market intelligence prediction mismatch';
        END IF;
    END IF;
    IF NEW.previous_decision_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM decision_snapshots previous
        WHERE previous.id = NEW.previous_decision_id
          AND previous.fixture_id = NEW.fixture_id
          AND previous.market = NEW.market
          AND previous.outcome = NEW.outcome
    ) THEN
        RAISE EXCEPTION 'previous decision is incompatible';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER decision_snapshot_link_compatibility
BEFORE INSERT ON decision_snapshots
FOR EACH ROW EXECUTE FUNCTION validate_decision_links();
