-- Persist bounded cross-run service debt for the canonical football scheduler.
CREATE TABLE football_scheduler_phase_service_debts (
    scheduler_key TEXT NOT NULL
        CHECK (scheduler_key = 'football-production'),
    phase TEXT NOT NULL
        CHECK (phase IN ('debt','near','features','lifecycle','far')),
    defer_reason TEXT NOT NULL
        CHECK (defer_reason IN (
            'APPLICATION_BUDGET_CONTINUATION',
            'RUNTIME_BUDGET_CONTINUATION'
        )),
    originating_run_id UUID NOT NULL REFERENCES football_scheduler_runs(id),
    deferred_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    wait_cycles INTEGER NOT NULL DEFAULT 0 CHECK (wait_cycles >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (scheduler_key, phase)
);

CREATE INDEX football_scheduler_phase_service_debts_fifo
    ON football_scheduler_phase_service_debts
    (scheduler_key, deferred_at, phase);
