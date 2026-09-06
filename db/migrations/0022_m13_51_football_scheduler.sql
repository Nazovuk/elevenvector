-- Forward-only, bounded football work and durable dispatch evidence.
CREATE TABLE football_scheduler_runs (
    id UUID PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ended_at TIMESTAMPTZ,
    trigger_source TEXT NOT NULL CHECK (trigger_source IN ('MANUAL_CANONICAL','VERCEL_CRON_CLAIMED','GITHUB_SCHEDULE_CLAIMED')),
    request_id TEXT,
    code_commit TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('RUNNING','COMPLETE','PARTIAL','FAILED')),
    phase TEXT NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'
);
CREATE INDEX football_scheduler_runs_recent ON football_scheduler_runs(started_at DESC);
CREATE TABLE football_materialization_attempts (
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    kickoff_at TIMESTAMPTZ NOT NULL,
    artifact_hash TEXT NOT NULL,
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    retry_after TIMESTAMPTZ NOT NULL,
    state TEXT NOT NULL,
    feature_hash TEXT,
    prediction_id UUID REFERENCES prediction_snapshots(id),
    PRIMARY KEY(fixture_id,kickoff_at,artifact_hash)
);
