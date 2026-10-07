-- One logical London week, at most two orchestration chunks; pages are evidence, not jobs.
CREATE TABLE weekly_fixture_bulletins (
    week_start DATE PRIMARY KEY CHECK (extract(isodow FROM week_start)=1),
    week_end DATE NOT NULL CHECK (week_end=week_start+7),
    registry_version TEXT NOT NULL,
    chunk TEXT NOT NULL DEFAULT 'A' CHECK (chunk IN ('A','B')),
    provider_date DATE NOT NULL,
    next_offset INTEGER NOT NULL DEFAULT 0 CHECK (next_offset>=0 AND next_offset%100=0),
    partition_total INTEGER CHECK (partition_total>=0),
    partition_drift BOOLEAN NOT NULL DEFAULT FALSE,
    total_count_drift BOOLEAN NOT NULL DEFAULT FALSE,
    partitions_completed INTEGER NOT NULL DEFAULT 0 CHECK (partitions_completed BETWEEN 0 AND 8),
    chunk_a_complete BOOLEAN NOT NULL DEFAULT FALSE,
    chunk_b_complete BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT NOT NULL DEFAULT 'PARTIAL' CHECK (status IN ('PARTIAL','COMPLETE')),
    last_acquired_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (status<>'COMPLETE' OR (chunk_a_complete AND chunk_b_complete))
);
CREATE TABLE weekly_fixture_bulletin_pages (
    week_start DATE NOT NULL REFERENCES weekly_fixture_bulletins(week_start),
    provider_date DATE NOT NULL,
    page_offset INTEGER NOT NULL CHECK (page_offset>=0 AND page_offset%100=0),
    request_fingerprint TEXT NOT NULL,
    response_hash TEXT NOT NULL,
    registry_version TEXT NOT NULL,
    acquired_live BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (week_start,provider_date,page_offset),
    FOREIGN KEY (request_fingerprint,response_hash,registry_version)
        REFERENCES fixture_discovery_ingestion_debts(request_fingerprint,response_hash,registry_version)
);
CREATE TRIGGER weekly_fixture_bulletin_pages_immutable BEFORE UPDATE OR DELETE
    ON weekly_fixture_bulletin_pages FOR EACH ROW
    EXECUTE FUNCTION prevent_provider_response_version_mutation();
