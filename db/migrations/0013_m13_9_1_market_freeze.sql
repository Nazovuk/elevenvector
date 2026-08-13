ALTER TABLE prospective_observations
    ADD COLUMN market_freeze_diagnostics JSONB NOT NULL
    DEFAULT '{"state":"UNAVAILABLE","reason":"LEGACY_CAPTURE_WITHOUT_MARKET_FREEZE"}'::jsonb;

ALTER TABLE prospective_observations
    ALTER COLUMN market_freeze_diagnostics SET DEFAULT
    '{"state":"UNAVAILABLE","reason":"MARKET_NOT_AVAILABLE"}'::jsonb;

ALTER TABLE prospective_observations
    ADD CONSTRAINT prospective_market_freeze_diagnostics_shape CHECK (
        jsonb_typeof(market_snapshot_ids) = 'array'
        AND jsonb_typeof(market_freeze_diagnostics) = 'object'
        AND market_freeze_diagnostics->>'state' IN ('FROZEN', 'PARTIAL', 'UNAVAILABLE')
        AND (
            (market_freeze_diagnostics->>'state' = 'FROZEN'
                AND jsonb_array_length(market_snapshot_ids) > 0)
            OR (market_freeze_diagnostics->>'state' = 'PARTIAL'
                AND jsonb_array_length(market_snapshot_ids) > 0
                AND btrim(COALESCE(market_freeze_diagnostics->>'reason', '')) <> '')
            OR (market_freeze_diagnostics->>'state' = 'UNAVAILABLE'
                AND jsonb_array_length(market_snapshot_ids) = 0
                AND btrim(COALESCE(market_freeze_diagnostics->>'reason', '')) <> '')
        )
    );

CREATE OR REPLACE FUNCTION validate_m13_prospective_observation() RETURNS trigger AS $$
DECLARE
    fixture_kickoff TIMESTAMPTZ;
    market_id_text TEXT;
    market_row market_snapshots%ROWTYPE;
    market_count INTEGER := 0;
    distinct_market_count INTEGER;
BEGIN
    SELECT kickoff_at INTO STRICT fixture_kickoff FROM fixtures WHERE id = NEW.fixture_id;
    IF NEW.kickoff_at <> fixture_kickoff THEN
        RAISE EXCEPTION 'prospective observation kickoff mismatch';
    END IF;
    IF NEW.prediction_cutoff <> (
        SELECT prediction_timestamp FROM prediction_snapshots WHERE id = NEW.prediction_snapshot_id
    ) THEN
        RAISE EXCEPTION 'prospective observation cutoff must equal prediction snapshot timestamp';
    END IF;
    IF NEW.fixture_id <> (
        SELECT fixture_id FROM prediction_snapshots WHERE id = NEW.prediction_snapshot_id
    ) THEN
        RAISE EXCEPTION 'prospective observation fixture mismatch';
    END IF;
    IF NEW.prediction_cutoff >= fixture_kickoff AND NEW.prospective_valid THEN
        RAISE EXCEPTION 'post-kickoff prediction cannot be prospective-valid';
    END IF;

    FOR market_id_text IN SELECT jsonb_array_elements_text(NEW.market_snapshot_ids)
    LOOP
        SELECT * INTO STRICT market_row
        FROM market_snapshots WHERE id = market_id_text::uuid;
        IF market_row.fixture_id <> NEW.fixture_id THEN
            RAISE EXCEPTION 'prospective market snapshot belongs to another fixture';
        END IF;
        IF market_row.bookmaker <> 'WILLIAM_HILL'
           OR market_row.market NOT IN ('MATCH_RESULT_1X2', 'BTTS', 'TOTAL_GOALS_2_5')
           OR market_row.completion_state <> 'COMPLETE'
           OR market_row.evidence_state <> 'WH_CONFIRMED'
           OR market_row.evidence_quality_state NOT IN ('SINGLE_SOURCE', 'CONSISTENT')
           OR market_row.overround_state <> 'NORMAL' THEN
            RAISE EXCEPTION 'prospective market snapshot is not reconciled and compatible';
        END IF;
        IF market_row.observed_at > NEW.prediction_cutoff
           OR market_row.retrieved_at > NEW.prediction_cutoff
           OR market_row.created_at > NEW.prediction_cutoff THEN
            RAISE EXCEPTION 'prospective market snapshot is after prediction cutoff';
        END IF;
        market_count := market_count + 1;
    END LOOP;

    SELECT count(DISTINCT snapshot.market)
    INTO distinct_market_count
    FROM market_snapshots snapshot
    WHERE snapshot.id::text IN (
        SELECT jsonb_array_elements_text(NEW.market_snapshot_ids)
    );
    IF market_count <> jsonb_array_length(NEW.market_snapshot_ids)
       OR market_count <> distinct_market_count THEN
        RAISE EXCEPTION 'prospective market freeze must contain unique market snapshots';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
