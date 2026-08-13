ALTER TABLE prospective_scheduler_run_items
    ADD COLUMN funnel_step TEXT NOT NULL DEFAULT 'SCHEDULER_WINDOW'
        CHECK (btrim(funnel_step) <> ''),
    ADD COLUMN diagnostics JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN prediction_count INTEGER NOT NULL DEFAULT 0
        CHECK (prediction_count >= 0);

CREATE INDEX prospective_run_items_by_reason
    ON prospective_scheduler_run_items (reason, funnel_step, created_at DESC);
