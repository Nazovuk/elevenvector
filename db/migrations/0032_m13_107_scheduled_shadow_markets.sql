-- Admit one bounded market opportunity per fixture per UTC day.
CREATE TABLE football_market_attempts (
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    attempt_date DATE NOT NULL,
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (fixture_id, attempt_date)
);

ALTER TABLE football_scheduler_phase_service_debts
    DROP CONSTRAINT football_scheduler_phase_service_debts_phase_check;

ALTER TABLE football_scheduler_phase_service_debts
    ADD CONSTRAINT football_scheduler_phase_service_debts_phase_check
    CHECK (phase IN ('debt','near','features','market','decision','lifecycle','far'));
