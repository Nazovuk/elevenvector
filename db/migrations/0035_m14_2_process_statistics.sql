-- A durable activation boundary, never a deployment-memory timestamp.
LOCK TABLE fixtures IN SHARE ROW EXCLUSIVE MODE;
CREATE TABLE process_statistics_activation (
    policy_version TEXT PRIMARY KEY,
    activated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
INSERT INTO process_statistics_activation(policy_version) VALUES ('process-statistics-v1');
CREATE TRIGGER process_statistics_activation_immutable
    BEFORE UPDATE OR DELETE ON process_statistics_activation
    FOR EACH ROW EXECUTE FUNCTION prevent_historical_availability_mutation();
CREATE TABLE process_statistics_legacy_completions (
    fixture_id UUID PRIMARY KEY REFERENCES fixtures(id)
);
INSERT INTO process_statistics_legacy_completions(fixture_id)
    SELECT id FROM fixtures WHERE fixture_status='COMPLETED';
CREATE TRIGGER process_statistics_legacy_completions_immutable
    BEFORE UPDATE OR DELETE ON process_statistics_legacy_completions
    FOR EACH ROW EXECUTE FUNCTION prevent_historical_availability_mutation();

CREATE TABLE process_statistics_work (
    fixture_id UUID PRIMARY KEY REFERENCES fixtures(id),
    eligible_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    state TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (state IN ('PENDING','IN_FLIGHT','RETRY','COMPLETE','TERMINAL')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
    retry_after TIMESTAMPTZ,
    reason TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX process_statistics_work_due ON process_statistics_work(state,retry_after,eligible_at);
CREATE TABLE process_statistics_attempts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id UUID NOT NULL REFERENCES process_statistics_work(fixture_id),
    attempt_number INTEGER NOT NULL CHECK (attempt_number BETWEEN 1 AND 3),
    provider_match_id TEXT NOT NULL CHECK (provider_match_id ~ '^[0-9]+$'),
    started_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    finished_at TIMESTAMPTZ,
    request_identity TEXT NOT NULL,
    http_status INTEGER,
    state TEXT NOT NULL DEFAULT 'IN_FLIGHT',
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE(fixture_id,attempt_number)
);
-- Mark new observations in the same commit as their canonical rows. Until the
-- subsequent post-commit availability publication they cannot enter a cutoff.
CREATE TABLE process_statistics_observations (
    statistic_id UUID PRIMARY KEY REFERENCES team_match_statistics(id)
);
CREATE TRIGGER process_statistics_observations_immutable
    BEFORE UPDATE OR DELETE ON process_statistics_observations
    FOR EACH ROW EXECUTE FUNCTION prevent_historical_availability_mutation();
-- Only real completion transitions create work. No scan/backfill of completed rows.
-- Existing unfinished fixtures qualify; newly imported historical completions do not.
CREATE FUNCTION enqueue_forward_process_statistics() RETURNS trigger AS $$
DECLARE boundary TIMESTAMPTZ;
BEGIN
    SELECT activated_at INTO boundary FROM process_statistics_activation
        WHERE policy_version='process-statistics-v1';
    IF NEW.fixture_status='COMPLETED'
       AND (TG_OP='INSERT' OR OLD.fixture_status <> 'COMPLETED')
       AND NOT EXISTS(SELECT 1 FROM process_statistics_legacy_completions WHERE fixture_id=NEW.id)
       AND (NEW.created_at <= boundary OR NEW.kickoff_at >= boundary) THEN
        INSERT INTO process_statistics_work(fixture_id) VALUES(NEW.id)
            ON CONFLICT(fixture_id) DO NOTHING;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER fixtures_forward_process_statistics
    AFTER INSERT OR UPDATE OF fixture_status ON fixtures
    FOR EACH ROW EXECUTE FUNCTION enqueue_forward_process_statistics();

CREATE FUNCTION protect_completed_statistics_attempt() RETURNS trigger AS $$
BEGIN
    IF OLD.state <> 'IN_FLIGHT' THEN
        RAISE EXCEPTION 'final statistics attempt is immutable';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER process_statistics_attempts_final_immutable
    BEFORE UPDATE OR DELETE ON process_statistics_attempts
    FOR EACH ROW EXECUTE FUNCTION protect_completed_statistics_attempt();

ALTER TABLE football_scheduler_phase_service_debts
    DROP CONSTRAINT football_scheduler_phase_service_debts_phase_check;
ALTER TABLE football_scheduler_phase_service_debts
    ADD CONSTRAINT football_scheduler_phase_service_debts_phase_check
    CHECK (phase IN ('debt','near','features','market','decision','lifecycle','statistics','far'));
ALTER TABLE historical_evidence_availability
    DROP CONSTRAINT historical_evidence_availability_availability_basis_check;
ALTER TABLE historical_evidence_availability
    ADD CONSTRAINT historical_evidence_availability_availability_basis_check
    CHECK (availability_basis IN ('DERIVED_COMPLETED_FIXTURE_SETTLEMENT',
        'SOURCE_OBSERVED_CORRECTION','INGESTED_CORRECTION_FALLBACK','DURABLE_STATISTICS_ACQUISITION'));
