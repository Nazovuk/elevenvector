-- Immutable outcomes supplement legacy daily markers without reclassifying them.
CREATE TABLE football_market_attempt_outcomes (
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    attempt_date DATE NOT NULL,
    attempt_number SMALLINT NOT NULL CHECK (attempt_number BETWEEN 1 AND 2),
    outcome TEXT NOT NULL CHECK (outcome IN
        ('SUCCESS','NO_QUOTE','MATCHING_FAILED','RETRYABLE_FAILURE','TERMINAL_PROVIDER_FAILURE')),
    reason_code TEXT NOT NULL CHECK (btrim(reason_code) <> ''),
    detail JSONB NOT NULL,
    retry_after TIMESTAMPTZ,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (fixture_id,attempt_date,attempt_number),
    CHECK ((outcome='RETRYABLE_FAILURE') = (retry_after IS NOT NULL))
);
CREATE FUNCTION reject_market_outcome_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'market attempt outcomes are immutable';
END;
$$;
CREATE TRIGGER football_market_outcomes_immutable BEFORE UPDATE OR DELETE
    ON football_market_attempt_outcomes FOR EACH ROW EXECUTE FUNCTION reject_market_outcome_mutation();
