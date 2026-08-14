CREATE TABLE product_refresh_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trigger_source TEXT NOT NULL CHECK (trigger_source IN ('CLI', 'VERCEL_CRON', 'MANUAL')),
    started_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('COMPLETED', 'PARTIAL', 'FAILED')),
    policy_version TEXT NOT NULL CHECK (btrim(policy_version) <> ''),
    horizon_start DATE NOT NULL,
    horizon_end TIMESTAMPTZ NOT NULL,
    fixture_requests INTEGER NOT NULL CHECK (fixture_requests >= 0),
    fixture_units INTEGER NOT NULL CHECK (fixture_units >= 0),
    history_requests INTEGER NOT NULL CHECK (history_requests >= 0),
    history_units INTEGER NOT NULL CHECK (history_units >= 0),
    market_requests INTEGER NOT NULL CHECK (market_requests >= 0),
    market_units INTEGER NOT NULL CHECK (market_units >= 0),
    coverage_metrics JSONB NOT NULL CHECK (jsonb_typeof(coverage_metrics) = 'object'),
    provider_usage JSONB NOT NULL CHECK (jsonb_typeof(provider_usage) = 'object'),
    warnings JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(warnings) = 'array'),
    monetary_cost_gbp NUMERIC(18, 6) NOT NULL DEFAULT 0 CHECK (monetary_cost_gbp = 0),
    content_hash TEXT NOT NULL UNIQUE CHECK (btrim(content_hash) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT product_refresh_times_ordered CHECK (ended_at >= started_at),
    CONSTRAINT product_refresh_horizon_ordered CHECK (horizon_end > horizon_start::timestamptz)
);

CREATE INDEX product_refresh_runs_by_started ON product_refresh_runs (started_at DESC);

CREATE TABLE product_refresh_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES product_refresh_runs(id),
    provider TEXT NOT NULL CHECK (provider = 'highlightly'),
    provider_fixture_id TEXT NOT NULL CHECK (btrim(provider_fixture_id) <> ''),
    competition_id UUID REFERENCES competitions(id),
    competition_name TEXT NOT NULL CHECK (btrim(competition_name) <> ''),
    fixture_id UUID REFERENCES fixtures(id),
    provider_kickoff_at TIMESTAMPTZ NOT NULL,
    source_status TEXT NOT NULL CHECK (btrim(source_status) <> ''),
    state TEXT NOT NULL CHECK (
        state IN ('PERSISTED', 'REUSED_RECENT_REFRESH', 'UNRESOLVED', 'SOURCE_STATUS_EXCLUDED')
    ),
    reason TEXT NOT NULL CHECK (btrim(reason) <> ''),
    identity_evidence JSONB NOT NULL CHECK (jsonb_typeof(identity_evidence) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (run_id, provider, provider_fixture_id),
    CONSTRAINT product_refresh_item_persisted_shape CHECK (
        (state IN ('PERSISTED', 'REUSED_RECENT_REFRESH')
            AND fixture_id IS NOT NULL AND competition_id IS NOT NULL)
        OR (state IN ('UNRESOLVED', 'SOURCE_STATUS_EXCLUDED'))
    )
);

CREATE INDEX product_refresh_items_by_run_state
    ON product_refresh_items (run_id, state, competition_name);
CREATE INDEX product_refresh_items_by_fixture ON product_refresh_items (fixture_id);

CREATE FUNCTION prevent_m13_10_immutable_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER product_refresh_runs_immutable
BEFORE UPDATE OR DELETE ON product_refresh_runs
FOR EACH ROW EXECUTE FUNCTION prevent_m13_10_immutable_mutation();

CREATE TRIGGER product_refresh_items_immutable
BEFORE UPDATE OR DELETE ON product_refresh_items
FOR EACH ROW EXECUTE FUNCTION prevent_m13_10_immutable_mutation();
