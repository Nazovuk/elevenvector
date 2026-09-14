-- Admit only QStash requests that passed application-layer signature verification.
ALTER TABLE football_scheduler_runs
    DROP CONSTRAINT football_scheduler_runs_trigger_source_check;

ALTER TABLE football_scheduler_runs
    ADD CONSTRAINT football_scheduler_runs_trigger_source_check
    CHECK (trigger_source IN (
        'MANUAL_CANONICAL',
        'VERCEL_CRON_CLAIMED',
        'GITHUB_SCHEDULE_CLAIMED',
        'PUBLIC_GITHUB_SCHEDULE_CLAIMED',
        'QSTASH_SCHEDULE_CLAIMED'
    ));
