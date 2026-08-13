-- M13.3 keeps acquisition audit time separate from historical model eligibility.
-- Existing evidence rows remain immutable; this append-only ledger records only
-- the earliest conservative time at which a completed-fixture fact may be read.
CREATE TABLE historical_evidence_availability (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_domain TEXT NOT NULL CHECK (source_domain IN ('RESULT', 'TEAM_STATS', 'PLAYER_BOX')),
    source_record_id UUID NOT NULL,
    fixture_id UUID NOT NULL REFERENCES fixtures(id),
    ingested_at TIMESTAMPTZ NOT NULL,
    source_observed_at TIMESTAMPTZ,
    event_effective_at TIMESTAMPTZ NOT NULL,
    model_available_at TIMESTAMPTZ NOT NULL,
    availability_basis TEXT NOT NULL CHECK (availability_basis IN (
        'DERIVED_COMPLETED_FIXTURE_SETTLEMENT',
        'SOURCE_OBSERVED_CORRECTION',
        'INGESTED_CORRECTION_FALLBACK'
    )),
    temporal_policy_version TEXT NOT NULL CHECK (btrim(temporal_policy_version) <> ''),
    derivation_detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT historical_availability_time_order CHECK (
        model_available_at >= event_effective_at
    ),
    CONSTRAINT historical_availability_source_unique UNIQUE (source_domain, source_record_id)
);

CREATE INDEX historical_evidence_availability_by_fixture_cutoff
    ON historical_evidence_availability (fixture_id, model_available_at);

CREATE FUNCTION prevent_historical_availability_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'historical evidence availability rows are immutable';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER historical_evidence_availability_immutable
    BEFORE UPDATE OR DELETE ON historical_evidence_availability
    FOR EACH ROW EXECUTE FUNCTION prevent_historical_availability_mutation();

-- The settlement guard is deliberately conservative: no result, finalized team
-- statistic, or player box is admitted until eight hours after scheduled kickoff.
-- This is a derived availability rule, never a rewrite of provider/ingestion time.
WITH result_rows AS (
    SELECT result.id, result.fixture_id, result.observed_at, result.provider_observed_at,
           result.supersedes_result_id, fixture.kickoff_at
    FROM fixture_results AS result
    JOIN fixtures AS fixture ON fixture.id = result.fixture_id
), derived AS (
    SELECT id, fixture_id, observed_at, provider_observed_at, supersedes_result_id,
           kickoff_at + INTERVAL '8 hours' AS settlement_at
    FROM result_rows
)
INSERT INTO historical_evidence_availability (
    source_domain, source_record_id, fixture_id, ingested_at, source_observed_at,
    event_effective_at, model_available_at, availability_basis, temporal_policy_version,
    derivation_detail
)
SELECT
    'RESULT', id, fixture_id, observed_at, provider_observed_at,
    CASE WHEN supersedes_result_id IS NULL THEN settlement_at
         ELSE COALESCE(provider_observed_at, observed_at) END,
    CASE WHEN supersedes_result_id IS NULL THEN GREATEST(settlement_at, COALESCE(provider_observed_at, settlement_at))
         ELSE COALESCE(provider_observed_at, observed_at) END,
    CASE WHEN supersedes_result_id IS NULL THEN 'DERIVED_COMPLETED_FIXTURE_SETTLEMENT'
         WHEN provider_observed_at IS NOT NULL THEN 'SOURCE_OBSERVED_CORRECTION'
         ELSE 'INGESTED_CORRECTION_FALLBACK' END,
    'historical-availability-v1.0.0',
    jsonb_build_object(
        'source_fixture_id', fixture_id,
        'derivation', CASE WHEN supersedes_result_id IS NULL THEN 'completed_fixture_settlement_plus_8h'
                           ELSE 'correction_source_or_ingestion_time' END,
        'exact', supersedes_result_id IS NOT NULL AND provider_observed_at IS NOT NULL
    )
FROM derived;

WITH ranked_stats AS (
    SELECT statistic.id, statistic.fixture_id, statistic.observed_at, fixture.kickoff_at,
           row_number() OVER (
               PARTITION BY statistic.fixture_id, statistic.team_id, statistic.provider,
                            statistic.provider_stat_name
               ORDER BY statistic.created_at, statistic.id
           ) AS version_rank
    FROM team_match_statistics AS statistic
    JOIN fixtures AS fixture ON fixture.id = statistic.fixture_id
)
INSERT INTO historical_evidence_availability (
    source_domain, source_record_id, fixture_id, ingested_at, source_observed_at,
    event_effective_at, model_available_at, availability_basis, temporal_policy_version,
    derivation_detail
)
SELECT
    'TEAM_STATS', id, fixture_id, observed_at, NULL,
    CASE WHEN version_rank = 1 THEN kickoff_at + INTERVAL '8 hours' ELSE observed_at END,
    CASE WHEN version_rank = 1 THEN kickoff_at + INTERVAL '8 hours' ELSE observed_at END,
    CASE WHEN version_rank = 1 THEN 'DERIVED_COMPLETED_FIXTURE_SETTLEMENT'
         ELSE 'INGESTED_CORRECTION_FALLBACK' END,
    'historical-availability-v1.0.0',
    jsonb_build_object('source_fixture_id', fixture_id,
        'derivation', CASE WHEN version_rank = 1 THEN 'completed_fixture_settlement_plus_8h'
                           ELSE 'later_statistic_version_ingestion_time' END,
        'exact', FALSE)
FROM ranked_stats;

WITH ranked_boxes AS (
    SELECT box.id, box.fixture_id, box.observed_at, fixture.kickoff_at,
           row_number() OVER (
               PARTITION BY box.fixture_id, box.team_id, box.provider, box.provider_player_id
               ORDER BY box.created_at, box.id
           ) AS version_rank
    FROM player_match_statistics AS box
    JOIN fixtures AS fixture ON fixture.id = box.fixture_id
)
INSERT INTO historical_evidence_availability (
    source_domain, source_record_id, fixture_id, ingested_at, source_observed_at,
    event_effective_at, model_available_at, availability_basis, temporal_policy_version,
    derivation_detail
)
SELECT
    'PLAYER_BOX', id, fixture_id, observed_at, NULL,
    CASE WHEN version_rank = 1 THEN kickoff_at + INTERVAL '8 hours' ELSE observed_at END,
    CASE WHEN version_rank = 1 THEN kickoff_at + INTERVAL '8 hours' ELSE observed_at END,
    CASE WHEN version_rank = 1 THEN 'DERIVED_COMPLETED_FIXTURE_SETTLEMENT'
         ELSE 'INGESTED_CORRECTION_FALLBACK' END,
    'historical-availability-v1.0.0',
    jsonb_build_object('source_fixture_id', fixture_id,
        'derivation', CASE WHEN version_rank = 1 THEN 'completed_fixture_settlement_plus_8h'
                           ELSE 'later_player_box_version_ingestion_time' END,
        'exact', FALSE)
FROM ranked_boxes;
