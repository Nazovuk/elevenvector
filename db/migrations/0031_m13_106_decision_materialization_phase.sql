-- Extend scheduler fairness to the bounded, zero-acquisition decision phase.
ALTER TABLE football_scheduler_phase_service_debts
    DROP CONSTRAINT football_scheduler_phase_service_debts_phase_check;

ALTER TABLE football_scheduler_phase_service_debts
    ADD CONSTRAINT football_scheduler_phase_service_debts_phase_check
    CHECK (phase IN ('debt','near','features','decision','lifecycle','far'));
