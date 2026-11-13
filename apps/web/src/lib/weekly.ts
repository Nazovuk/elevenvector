import type { DailyFixture } from "./types.ts";

export type FeatureEvidenceState = "NOT_ELIGIBLE" | "WAITING" | "ATTEMPTED" | "UNAVAILABLE" | "FAILED" | "COMPLETED";
export type BulletinState = "COMPLETE" | "PARTIAL" | "ACQUIRING" | "BLOCKED";
export type MarketEvidenceState = "NOT_ATTEMPTED" | "NOT_YET_ASSESSED" | "NO_QUOTE" | "RETRYABLE_FAILURE" | "TERMINAL_FAILURE" | "MATCHING_FAILED" | "STALE" | "AVAILABLE";
export interface WeeklyDay { date: string; acquired: boolean }
export interface WeeklyBulletin {
  now: string; weekStart: string; weekEnd: string; status: BulletinState;
  storedStatus: string | null; lastAcquiredAt: string | null;
  days: WeeklyDay[]; pendingPartitions: string[]; acquisitionReason: string | null;
}
export interface WeeklyEvidenceRow {
  feature_attempt_state?: string | null; feature_attempt_at?: unknown; feature_retry_after?: unknown;
  feature_present: boolean; market_eligible: boolean; artifact_id: string | null;
  artifact_hash: string | null; forecast_at: unknown; decided_at: unknown;
  decision_policy_version: string | null; source_provider: string | null;
  provider_event_id: string | null; retrieved_at: unknown; completion_state: string | null;
  market_outcome: string | null; market_reason: string | null; attempt_at: unknown;
  retry_after: unknown; legacy_attempt_at: unknown; aligned_intelligence: boolean;
}
export interface WeeklyFixture {
  fixture: DailyFixture; featurePresent: boolean; marketEligible: boolean;
  artifactId: string | null; artifactHash: string | null; forecastAt: string | null;
  decisionAt: string | null; decisionPolicy: string | null; marketState: MarketEvidenceState;
  marketReason: string | null; attemptAt: string | null; retryAfter: string | null;
  provider: string | null; providerEventId: string | null; retrievedAt: string | null;
  featureState: FeatureEvidenceState; featureReason: string; featureAttemptAt: string | null; featureRetryAfter: string | null;
  forecastReason: string | null; complete: boolean;
}
export interface WeeklyBoard extends WeeklyBulletin { fixtures: WeeklyFixture[] }
const stamp = (value: unknown): string | null => value == null ? null : value instanceof Date ? value.toISOString() : String(value);

// Production read contract: once/request, current London week, one bulletin and
// at most 8 physical UTC provider partitions / 7 London display dates. No payloads.
export const WEEKLY_BULLETIN_SQL = `
WITH clock AS (
 SELECT CURRENT_TIMESTAMP AS now,
        date_trunc('week',CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date AS monday
 LIMIT 1
)
SELECT clock.now, clock.monday::text AS week_start, (clock.monday+6)::text AS week_end,
 b.status AS stored_status, b.last_acquired_at,
 COALESCE(coverage.days,'[]'::jsonb) AS days,
 COALESCE(partitions.pending,'[]'::jsonb) AS pending_partitions,
 CASE WHEN b.status='COMPLETE' THEN 'COMPLETE'
      WHEN blocked.reason IS NOT NULL OR latest.status LIKE 'BLOCKED_%' THEN 'BLOCKED'
      WHEN running.id IS NOT NULL THEN 'ACQUIRING' ELSE 'PARTIAL' END AS status,
 COALESCE(blocked.reason, CASE WHEN latest.status LIKE 'BLOCKED_%' THEN latest.status END) AS acquisition_reason
FROM clock
LEFT JOIN weekly_fixture_bulletins b ON b.week_start=clock.monday
LEFT JOIN LATERAL (
 SELECT jsonb_agg(jsonb_build_object('date',d.day::text,'acquired',
   COALESCE(b.status='COMPLETE' OR
    (((d.day::timestamp AT TIME ZONE 'Europe/London') AT TIME ZONE 'UTC')::date < b.provider_date
     AND ((((d.day+1)::timestamp AT TIME ZONE 'Europe/London')-INTERVAL '1 microsecond') AT TIME ZONE 'UTC')::date < b.provider_date),false)) ORDER BY d.day) AS days
 FROM (SELECT clock.monday+i AS day FROM generate_series(0,6) i LIMIT 7) d LIMIT 1
) coverage ON TRUE
LEFT JOIN LATERAL (
 SELECT jsonb_agg(p.day::text ORDER BY p.day) AS pending FROM (
  SELECT (((clock.monday::timestamp AT TIME ZONE 'Europe/London') AT TIME ZONE 'UTC')::date+i) AS day
  FROM generate_series(0,7) i
  WHERE (((clock.monday::timestamp AT TIME ZONE 'Europe/London') AT TIME ZONE 'UTC')::date+i)
    <= (((((clock.monday+7)::timestamp AT TIME ZONE 'Europe/London')-INTERVAL '1 microsecond') AT TIME ZONE 'UTC')::date)
  AND (b.week_start IS NULL OR (b.status<>'COMPLETE' AND
   (((clock.monday::timestamp AT TIME ZONE 'Europe/London') AT TIME ZONE 'UTC')::date+i)>=b.provider_date))
  LIMIT 8
 ) p LIMIT 1
) partitions ON TRUE
LEFT JOIN LATERAL (
 SELECT d.quarantine_reason AS reason FROM fixture_discovery_ingestion_debts d
 WHERE b.status<>'COMPLETE' AND d.registry_version=b.registry_version
   AND d.query_date=b.provider_date AND d.page_offset=b.next_offset
   AND d.state='ORPHANED_RETAINED_PAYLOAD'
 ORDER BY d.updated_at DESC LIMIT 1
) blocked ON TRUE
LEFT JOIN LATERAL (
 SELECT r.detail->'phases'->'near'->>'status' AS status
 FROM football_scheduler_runs r
 WHERE r.started_at>=clock.now-INTERVAL '7 days' AND r.started_at<=clock.now
   AND r.detail->'phases'->'near'->>'week_start'=clock.monday::text
 ORDER BY r.started_at DESC, r.id DESC LIMIT 1
) latest ON TRUE
LEFT JOIN LATERAL (
 SELECT r.id FROM football_scheduler_runs r
 WHERE b.status<>'COMPLETE' AND r.state='RUNNING' AND r.phase='near'
   AND r.started_at>=clock.now-INTERVAL '45 seconds' AND r.started_at<=clock.now
 ORDER BY r.started_at DESC LIMIT 1
) running ON TRUE
LIMIT 1`;

export function projectBulletin(row: Record<string, unknown>): WeeklyBulletin {
  return { now: stamp(row.now)!, weekStart: String(row.week_start), weekEnd: String(row.week_end),
    status: row.status as BulletinState, storedStatus: row.stored_status == null ? null : String(row.stored_status),
    lastAcquiredAt: stamp(row.last_acquired_at), days: row.days as WeeklyDay[],
    pendingPartitions: row.pending_partitions as string[], acquisitionReason: stamp(row.acquisition_reason) };
}
export function marketEvidenceState(f: DailyFixture, r: WeeklyEvidenceRow): MarketEvidenceState {
  if (f.marketAvailable) return ["FRESH", "AGING"].includes(f.marketFreshness ?? "") && r.completion_state === "COMPLETE" ? "AVAILABLE" : "STALE";
  switch (r.market_outcome) {
    case "NO_QUOTE": return "NO_QUOTE";
    case "MATCHING_FAILED": return "MATCHING_FAILED";
    case "RETRYABLE_FAILURE": return "RETRYABLE_FAILURE";
    case "TERMINAL_PROVIDER_FAILURE": return "TERMINAL_FAILURE";
    default: return r.market_outcome || r.legacy_attempt_at ? "NOT_YET_ASSESSED" : "NOT_ATTEMPTED";
  }
}
export function projectWeeklyFixture(fixture: DailyFixture, r: WeeklyEvidenceRow, now: string): WeeklyFixture {
  const marketState = marketEvidenceState(fixture, r);
  const forecastReason = fixture.predictionStage ? null :
    new Date(fixture.kickoffAt).valueOf() > new Date(now).valueOf()+48*3600_000 ? "EARLY_WINDOW_NOT_OPEN" : fixture.forecastUnavailableReason;
  const outside = new Date(fixture.kickoffAt).valueOf() > new Date(now).valueOf()+48*3600_000;
  const closed = fixture.fixtureStatus !== "SCHEDULED" || new Date(fixture.kickoffAt).valueOf() <= new Date(now).valueOf()+10*60_000;
  const rejected = ["CANCELLED", "POSTPONED", "ABANDONED"].includes(fixture.fixtureStatus);
  const boundedFailure = r.feature_attempt_state?.startsWith("EVIDENCE_") ?? false;
  const featureState: FeatureEvidenceState = r.feature_present ? "COMPLETED" : boundedFailure ? "FAILED" : rejected ? "NOT_ELIGIBLE" : outside ? "WAITING" : closed ? "UNAVAILABLE" : r.feature_attempt_state ? "ATTEMPTED" : "WAITING";
  const featureReason = r.feature_present ? "Snapshot persisted" : r.feature_attempt_state ?? (rejected ? `Fixture status: ${fixture.fixtureStatus}` : outside ? "Forecast window not open" : (closed ? "Forecast window closed without a feature snapshot" : "Awaiting scheduled feature processing"));
  return { featureState, featureReason, featureAttemptAt: stamp(r.feature_attempt_at), featureRetryAfter: stamp(r.feature_retry_after), fixture, featurePresent: r.feature_present, marketEligible: r.market_eligible,
    artifactId: r.artifact_id, artifactHash: r.artifact_hash, forecastAt: stamp(r.forecast_at),
    decisionAt: stamp(r.decided_at), decisionPolicy: r.decision_policy_version, marketState,
    marketReason: r.market_reason, attemptAt: stamp(r.attempt_at ?? r.legacy_attempt_at), retryAfter: stamp(r.retry_after),
    provider: r.source_provider, providerEventId: r.provider_event_id, retrievedAt: stamp(r.retrieved_at), forecastReason,
    complete: !!(r.feature_present && fixture.predictionStage && marketState === "AVAILABLE" && r.aligned_intelligence && fixture.decisionSnapshotId) };
}
export function qualityThreshold(policy: string | null): string {
  return policy === "decision-v1.0.0-provisional-research" ? "70 · provisional policy floor" : "Threshold not available for this assessment";
}
export function londonDay(timestamp: string): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/London", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(timestamp));
}
