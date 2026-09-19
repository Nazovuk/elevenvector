ALTER TABLE decision_snapshots
    ADD COLUMN baq_component_status TEXT,
    ADD COLUMN baq_policy_version TEXT,
    ADD COLUMN baq_component_schema_version TEXT,
    ADD COLUMN baq_components JSONB,
    ADD COLUMN baq_weighted_score NUMERIC(8,4),
    ADD COLUMN baq_reason_codes JSONB,
    ADD COLUMN baq_cap_reason_codes JSONB,
    ADD COLUMN baq_unavailable_reason TEXT;

ALTER TABLE decision_snapshots
    ADD CONSTRAINT decision_baq_component_evidence_shape CHECK (
        (
            baq_component_status IS NULL
            AND schema_version <> 'decision-snapshot-v1.1.0'
            AND baq_policy_version IS NULL
            AND baq_component_schema_version IS NULL
            AND baq_components IS NULL
            AND baq_weighted_score IS NULL
            AND baq_reason_codes IS NULL
            AND baq_cap_reason_codes IS NULL
            AND baq_unavailable_reason IS NULL
        )
        OR (
            baq_component_status = 'COMPONENT_AWARE'
            AND btrim(baq_policy_version) <> ''
            AND btrim(baq_component_schema_version) <> ''
            AND jsonb_typeof(baq_components) = 'object'
            AND baq_components ?& ARRAY[
                'bookmaker_confirmation',
                'quote_freshness',
                'market_completeness',
                'market_identity',
                'provider_consistency',
                'prediction_quote_timestamp_integrity'
            ]
            AND baq_components - ARRAY[
                'bookmaker_confirmation',
                'quote_freshness',
                'market_completeness',
                'market_identity',
                'provider_consistency',
                'prediction_quote_timestamp_integrity'
            ] = '{}'::jsonb
            AND jsonb_typeof(baq_components->'bookmaker_confirmation') = 'number'
            AND jsonb_typeof(baq_components->'quote_freshness') = 'number'
            AND jsonb_typeof(baq_components->'market_completeness') = 'number'
            AND jsonb_typeof(baq_components->'market_identity') = 'number'
            AND jsonb_typeof(baq_components->'provider_consistency') = 'number'
            AND jsonb_typeof(baq_components->'prediction_quote_timestamp_integrity') = 'number'
            AND (baq_components->>'bookmaker_confirmation')::numeric BETWEEN 0 AND 100
            AND (baq_components->>'quote_freshness')::numeric BETWEEN 0 AND 100
            AND (baq_components->>'market_completeness')::numeric BETWEEN 0 AND 100
            AND (baq_components->>'market_identity')::numeric BETWEEN 0 AND 100
            AND (baq_components->>'provider_consistency')::numeric BETWEEN 0 AND 100
            AND (baq_components->>'prediction_quote_timestamp_integrity')::numeric BETWEEN 0 AND 100
            AND baq_weighted_score BETWEEN 0 AND 100
            AND jsonb_typeof(baq_reason_codes) = 'array'
            AND baq_reason_codes <@ '[
                "WH_NOT_CONFIRMED",
                "MARKET_STALE",
                "MARKET_INCOMPLETE",
                "MARKET_MAPPING_UNRESOLVED",
                "MARKET_CONFLICTED",
                "TIMESTAMP_INTEGRITY_FAILURE"
            ]'::jsonb
            AND jsonb_typeof(baq_cap_reason_codes) = 'array'
            AND baq_cap_reason_codes <@ '[
                "WH_NOT_CONFIRMED",
                "MARKET_STALE",
                "MARKET_MAPPING_UNRESOLVED",
                "MARKET_CONFLICTED",
                "TIMESTAMP_INTEGRITY_FAILURE"
            ]'::jsonb
            AND baq_reason_codes @> baq_cap_reason_codes
            AND baq_unavailable_reason IS NULL
        )
        OR (
            baq_component_status = 'COMPONENTS_UNAVAILABLE_FOR_CANONICAL_REASON'
            AND btrim(baq_policy_version) <> ''
            AND btrim(baq_component_schema_version) <> ''
            AND baq_components IS NULL
            AND baq_weighted_score IS NULL
            AND jsonb_typeof(baq_reason_codes) = 'array'
            AND jsonb_array_length(baq_reason_codes) > 0
            AND baq_cap_reason_codes = '[]'::jsonb
            AND btrim(baq_unavailable_reason) <> ''
        )
    ),
    ADD CONSTRAINT decision_baq_component_schema_v11_required CHECK (
        schema_version <> 'decision-snapshot-v1.1.0'
        OR baq_component_status IS NOT NULL
    );

COMMENT ON COLUMN decision_snapshots.baq_component_status IS
    'NULL denotes a pre-M13.100 legacy snapshot; new snapshots declare component availability.';
COMMENT ON COLUMN decision_snapshots.baq_components IS
    'Immutable six-part BAQ evidence calculated at the decision snapshot cutoff.';
