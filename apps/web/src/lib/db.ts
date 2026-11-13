import "server-only";

import { Pool, type PoolClient, type QueryResultRow } from "pg";
import { cache } from "react";

import type {
  ChampionStatus,
  ContextView,
  CostSummary,
  DailyFixture,
  DataEnvelope,
  DecisionRunSummary,
  DecisionView,
  FixtureDetail,
  H2HFixture,
  HistoryFixture,
  IntelligenceView,
  MarketView,
  MarketComparisonView,
  PredictionView,
  ProspectivePerformance,
  ProductCoverage,
  ScheduleView,
  SystemStatus,
  XiPlayerView,
  XiTeamView,
  WatchlistItem,
  WatchlistMutationResult,
} from "@/lib/types";
import { nextCanonicalSchedule } from "@/lib/format";
import { projectBulletin, projectWeeklyFixture, WEEKLY_BULLETIN_SQL, type WeeklyBoard, type WeeklyEvidenceRow } from "@/lib/weekly";

declare global {
  var elevenVectorPool: Pool | undefined;
}

const databaseUrl = process.env.DATABASE_URL?.trim();

function strictTlsDatabaseUrl(value: string): string {
  const parsed = new URL(value);
  const localHosts = new Set(["localhost", "127.0.0.1", "::1"]);
  const legacyMode = parsed.searchParams.get("sslmode");
  if (!localHosts.has(parsed.hostname) && ["prefer", "require", "verify-ca"].includes(legacyMode ?? "")) {
    parsed.searchParams.set("sslmode", "verify-full");
  }
  return parsed.toString();
}

function getPool(): Pool | null {
  if (!databaseUrl) return null;
  if (!globalThis.elevenVectorPool) {
    globalThis.elevenVectorPool = new Pool({
      connectionString: strictTlsDatabaseUrl(databaseUrl),
      max: 3,
      idleTimeoutMillis: 10_000,
      connectionTimeoutMillis: 4_000,
    });
  }
  return globalThis.elevenVectorPool;
}

async function query<T extends QueryResultRow>(
  text: string,
  values: readonly unknown[] = [],
): Promise<DataEnvelope<T[]>> {
  const pool = getPool();
  if (!pool) {
    return {
      data: [],
      databaseState: "NOT_CONFIGURED",
      message: "No hosted ElevenVector database connected",
    };
  }
  let client: PoolClient | null = null;
  try {
    client = await pool.connect();
    await client.query("BEGIN READ ONLY");
    await client.query("SET LOCAL statement_timeout = '5s'");
    const result = await client.query<T>(text, [...values]);
    await client.query("COMMIT");
    return { data: result.rows, databaseState: "CONNECTED", message: null };
  } catch {
    await client?.query("ROLLBACK").catch(() => undefined);
    return {
      data: [],
      databaseState: "UNAVAILABLE",
      message: "Persisted ElevenVector data is temporarily unavailable",
    };
  } finally {
    client?.release();
  }
}

async function mutate<T extends QueryResultRow>(
  text: string,
  values: readonly unknown[] = [],
): Promise<T[]> {
  const pool = getPool();
  if (!pool) throw new Error("WATCHLIST_DATABASE_NOT_CONFIGURED");
  let client: PoolClient | null = null;
  try {
    client = await pool.connect();
    await client.query("BEGIN");
    await client.query("SET LOCAL statement_timeout = '5s'");
    const result = await client.query<T>(text, [...values]);
    await client.query("COMMIT");
    return result.rows;
  } catch {
    await client?.query("ROLLBACK").catch(() => undefined);
    throw new Error("WATCHLIST_MUTATION_UNAVAILABLE");
  } finally {
    client?.release();
  }
}

function numberOrNull(value: unknown): number | null {
  return value === null || value === undefined ? null : Number(value);
}

function iso(value: unknown): string {
  return value instanceof Date ? value.toISOString() : String(value);
}

function stringArray(value: unknown): string[] {
  return Array.isArray(value) ? value.map(String) : [];
}

interface FixtureRow extends QueryResultRow {
  id: string;
  kickoff_at: Date;
  fixture_status: string;
  competition: string;
  association_code: string | null;
  home_team: string;
  away_team: string;
  data_class: string | null;
  prediction_stage: string | null;
  prediction_role: string | null;
  route_label: "Team-specific" | "Team-specific · Broad evidence" | "Pooled baseline" | "Pooled baseline · Broad evidence" | null;
  wh_state: string | null;
  market_freshness: string | null;
  decision_state: string | null;
  decision_mode: string | null;
  decision_snapshot_id: string | null;
  reason_codes: unknown;
  feq: unknown;
  baq: unknown;
  probability_source: "CALIBRATED" | "RAW" | null;
  probabilities: Record<string, Record<string, number>> | null;
  raw_lambdas: Record<string, number> | null;
  market_available: boolean;
  opportunity_market: string | null;
  opportunity_outcome: string | null;
  opportunity_edge_pp: unknown;
  opportunity_expected_value: unknown;
  market_odds: Record<string, number> | null;
  market_fair_probabilities: Record<string, number> | null;
  market_observed_at: Date | null;
  xi_state: string | null;
  context_state: string | null;
  forecast_unavailable_reason: string | null;
}

interface ProductOwnerRow extends QueryResultRow {
  id: string;
  auth_provider: "github";
  auth_subject: string;
}

export interface ProductOwnerIdentity {
  id: string;
  authProvider: "github";
  authSubject: string;
}

function mapProductOwner(row: ProductOwnerRow): ProductOwnerIdentity {
  return { id: row.id, authProvider: row.auth_provider, authSubject: row.auth_subject };
}

export async function getActiveOwnerByAuthIdentity(
  authProvider: "github",
  authSubject: string,
): Promise<ProductOwnerIdentity | null> {
  const result = await query<ProductOwnerRow>(
    `SELECT id::text, auth_provider, auth_subject
       FROM product_owners
      WHERE auth_provider = $1 AND auth_subject = $2 AND is_active
      LIMIT 1`,
    [authProvider, authSubject],
  );
  return result.databaseState === "CONNECTED" && result.data.length === 1
    ? mapProductOwner(result.data[0])
    : null;
}

export async function getActiveOwnerById(ownerId: string): Promise<ProductOwnerIdentity | null> {
  const result = await query<ProductOwnerRow>(
    `SELECT id::text, auth_provider, auth_subject
       FROM product_owners
      WHERE id = $1 AND is_active
      LIMIT 1`,
    [ownerId],
  );
  return result.databaseState === "CONNECTED" && result.data.length === 1
    ? mapProductOwner(result.data[0])
    : null;
}

export const WATCHLIST_LIST_LIMIT = 50;

interface WatchlistStateRow extends QueryResultRow {
  saved: boolean;
}

interface WatchlistMutationRow extends QueryResultRow {
  fixture_exists: boolean;
  changed: boolean;
  saved: boolean;
}

interface WatchlistItemRow extends QueryResultRow {
  fixture_id: string;
  saved_at: Date;
  kickoff_at: Date;
  fixture_status: string;
  competition: string;
  home_team: string;
  away_team: string;
  result_finality: string | null;
  home_score: number | null;
  away_score: number | null;
  forecast_available: boolean;
  support_state: string;
  decision_state: string;
}

export async function getWatchlistFixtureState(
  ownerId: string,
  fixtureId: string,
): Promise<DataEnvelope<boolean>> {
  const result = await query<WatchlistStateRow>(
    `SELECT EXISTS (
       SELECT 1 FROM personal_watchlist
        WHERE owner_id = $1::uuid AND fixture_id = $2::uuid
     ) AS saved`,
    [ownerId, fixtureId],
  );
  return { ...result, data: result.data[0]?.saved ?? false };
}

export async function saveWatchlistFixture(
  ownerId: string,
  fixtureId: string,
): Promise<WatchlistMutationResult> {
  const rows = await mutate<WatchlistMutationRow>(
    `WITH canonical_fixture AS MATERIALIZED (
       SELECT id FROM fixtures WHERE id = $2::uuid LIMIT 1
     ), inserted AS (
       INSERT INTO personal_watchlist(owner_id, fixture_id)
       SELECT $1::uuid, id FROM canonical_fixture
       ON CONFLICT (owner_id, fixture_id) DO NOTHING
       RETURNING fixture_id
     )
     SELECT EXISTS (SELECT 1 FROM canonical_fixture) AS fixture_exists,
            EXISTS (SELECT 1 FROM inserted) AS changed,
            EXISTS (
              SELECT 1 FROM personal_watchlist
               WHERE owner_id = $1::uuid AND fixture_id = $2::uuid
            ) AS saved`,
    [ownerId, fixtureId],
  );
  const row = rows[0];
  return {
    fixtureExists: row?.fixture_exists ?? false,
    changed: row?.changed ?? false,
    saved: row?.saved ?? false,
  };
}

export async function removeWatchlistFixture(
  ownerId: string,
  fixtureId: string,
): Promise<WatchlistMutationResult> {
  const rows = await mutate<WatchlistMutationRow>(
    `WITH canonical_fixture AS MATERIALIZED (
       SELECT id FROM fixtures WHERE id = $2::uuid LIMIT 1
     ), removed AS (
       DELETE FROM personal_watchlist
        WHERE owner_id = $1::uuid AND fixture_id = $2::uuid
       RETURNING fixture_id
     )
     SELECT EXISTS (SELECT 1 FROM canonical_fixture) AS fixture_exists,
            EXISTS (SELECT 1 FROM removed) AS changed,
            FALSE AS saved`,
    [ownerId, fixtureId],
  );
  const row = rows[0];
  return {
    fixtureExists: row?.fixture_exists ?? false,
    changed: row?.changed ?? false,
    saved: false,
  };
}

export async function getWatchlist(ownerId: string): Promise<DataEnvelope<WatchlistItem[]>> {
  const result = await query<WatchlistItemRow>(
    `SELECT watch.fixture_id::text, watch.created_at AS saved_at,
            fixture.kickoff_at, fixture.fixture_status,
            competition.canonical_name AS competition,
            home.canonical_name AS home_team,
            away.canonical_name AS away_team,
            result.result_finality, result.home_score, result.away_score,
            (prediction.id IS NOT NULL) AS forecast_available,
            CASE
              WHEN prediction.id IS NOT NULL THEN prediction.data_class
              WHEN readiness.id IS NULL THEN 'EVIDENCE_UNAVAILABLE'
              WHEN NOT readiness.core_ready THEN 'INSUFFICIENT_SUPPORT'
              WHEN NOT readiness.priors_ready THEN 'COMPETITION_PRIOR_UNAVAILABLE'
              ELSE readiness.data_class
            END AS support_state,
            COALESCE(decision.state, 'DECISION_UNAVAILABLE') AS decision_state
       FROM personal_watchlist AS watch
       JOIN fixtures AS fixture ON fixture.id = watch.fixture_id
       JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
       JOIN competitions AS competition ON competition.id = season.competition_id
       JOIN teams AS home ON home.id = fixture.home_team_id
       JOIN teams AS away ON away.id = fixture.away_team_id
       LEFT JOIN LATERAL (
         SELECT current_result.result_finality, current_result.home_score, current_result.away_score
           FROM fixture_current_results AS current_result
          WHERE current_result.fixture_id = fixture.id
          ORDER BY current_result.observed_at DESC, current_result.created_at DESC,
                   current_result.id DESC
          LIMIT 1
       ) AS result ON TRUE
       LEFT JOIN LATERAL (
         SELECT snapshot.id, snapshot.data_class
           FROM prediction_snapshots AS snapshot
          WHERE snapshot.fixture_id = fixture.id
            AND snapshot.registry_role = 'CHALLENGER'
          ORDER BY snapshot.prediction_timestamp DESC, snapshot.created_at DESC,
                   snapshot.id DESC
          LIMIT 1
       ) AS prediction ON TRUE
       LEFT JOIN LATERAL (
         SELECT state.id, state.data_class, state.core_ready, state.priors_ready
           FROM fixture_feature_readiness AS state
          WHERE state.fixture_id = fixture.id
            AND state.evidence_cutoff <= CURRENT_TIMESTAMP
          ORDER BY state.evidence_cutoff DESC, state.created_at DESC, state.id DESC
          LIMIT 1
       ) AS readiness ON TRUE
       LEFT JOIN LATERAL (
         SELECT snapshot.state
           FROM decision_snapshots AS snapshot
          WHERE snapshot.fixture_id = fixture.id AND snapshot.mode = 'SHADOW'
          ORDER BY snapshot.decided_at DESC, snapshot.created_at DESC, snapshot.id DESC
          LIMIT 1
       ) AS decision ON TRUE
      WHERE watch.owner_id = $1::uuid
      ORDER BY watch.created_at DESC, watch.fixture_id DESC
      LIMIT $2`,
    [ownerId, WATCHLIST_LIST_LIMIT],
  );
  return {
    ...result,
    data: result.data.map((row) => ({
      fixtureId: row.fixture_id,
      savedAt: iso(row.saved_at),
      kickoffAt: iso(row.kickoff_at),
      fixtureStatus: row.fixture_status,
      competition: row.competition,
      homeTeam: row.home_team,
      awayTeam: row.away_team,
      resultFinality: row.result_finality,
      homeScore: row.home_score,
      awayScore: row.away_score,
      forecastAvailable: row.forecast_available,
      supportState: row.support_state,
      decisionState: row.decision_state,
    })),
  };
}

function mapFixture(row: FixtureRow): DailyFixture {
  return {
    id: row.id,
    kickoffAt: iso(row.kickoff_at),
    fixtureStatus: row.fixture_status,
    competition: row.competition,
    associationCode: row.association_code,
    homeTeam: row.home_team,
    awayTeam: row.away_team,
    dataClass: row.data_class,
    predictionStage: row.prediction_stage,
    predictionRole: row.prediction_role,
    routeLabel: row.route_label,
    whState: row.wh_state ?? "WH_ASSUMED",
    marketFreshness: row.market_freshness,
    decisionState: row.decision_state ?? "NO_DECISION",
    decisionMode: row.decision_mode,
    decisionSnapshotId: row.decision_snapshot_id,
    reasonCodes: stringArray(row.reason_codes),
    feq: numberOrNull(row.feq),
    baq: numberOrNull(row.baq),
    probabilitySource: row.probability_source,
    probabilities: row.probabilities,
    lambdas: row.raw_lambdas,
    marketAvailable: row.market_available,
    largestDisagreement: row.opportunity_market && row.opportunity_outcome ? {
      market: row.opportunity_market,
      outcome: row.opportunity_outcome,
      edgePp: numberOrNull(row.opportunity_edge_pp),
      expectedValue: numberOrNull(row.opportunity_expected_value),
    } : null,
    marketOdds: row.market_odds,
    marketFairProbabilities: row.market_fair_probabilities,
    marketObservedAt: row.market_observed_at ? iso(row.market_observed_at) : null,
    xiState: row.xi_state ?? "UNAVAILABLE",
    contextState: row.context_state ?? "UNAVAILABLE",
    forecastUnavailableReason: row.forecast_unavailable_reason,
  };
}

// Current fixture only; one immutable fact row and one eligible route per fixture.
// Purpose: availability on board/coverage/drawer; frequency: once per server request.
const READINESS_JOINS = `
  LEFT JOIN LATERAL (
    SELECT r.id, r.data_class, r.home_history_count, r.away_history_count,
           r.core_ready, r.priors_ready
    FROM fixture_feature_readiness r
    WHERE r.fixture_id=fixture.id AND r.prediction_stage='EARLY'
      AND r.kickoff_at=fixture.kickoff_at AND r.competition_id=competition.id
      AND r.home_team_id=fixture.home_team_id AND r.away_team_id=fixture.away_team_id
      AND r.evidence_cutoff<=CURRENT_TIMESTAMP
      AND NOT EXISTS (
        SELECT 1 FROM feature_snapshots newer WHERE newer.fixture_id=fixture.id
          AND newer.prediction_stage='EARLY' AND newer.prediction_timestamp>r.evidence_cutoff
          AND newer.prediction_timestamp<=CURRENT_TIMESTAMP
      )
    ORDER BY r.evidence_cutoff DESC, r.created_at DESC, r.id DESC LIMIT 1
  ) readiness ON TRUE
  LEFT JOIN LATERAL (
    SELECT a.id,
      COALESCE(a.fitting_configuration->'inference_scope'->'competition_team_ids' ? competition.id::text, false) AS competition_member,
      COALESCE(a.fitting_configuration->'inference_scope'->'competition_team_ids'->competition.id::text ? fixture.home_team_id::text, false) AS home_member,
      COALESCE(a.fitting_configuration->'inference_scope'->'competition_team_ids'->competition.id::text ? fixture.away_team_id::text, false) AS away_member,
      EXISTS (SELECT 1 FROM jsonb_array_elements(COALESCE(a.fitting_configuration->'competition_support_audit','[]'::jsonb)) audit
              WHERE audit->>'competition_id'=competition.id::text AND audit->>'status'='FAIL') AS finite_excluded
    FROM model_artifacts a
    WHERE a.status IN ('SHADOW_ELIGIBLE','PRODUCTION_ELIGIBLE') AND a.prediction_stage='EARLY'
      AND a.fitting_configuration->>'route_kind'='DIXON_COLES_TEAM_SPECIFIC_STRICT'
      AND (a.data_class=readiness.data_class OR (a.data_class='MODEL_BASIC'
        AND readiness.data_class IN ('MODEL_BROAD','MODEL_DEGRADED')
        AND a.model_specification_version='goal-model-v1.0.0'))
    ORDER BY (COALESCE(a.fitting_configuration->'inference_scope'->'competition_team_ids'->competition.id::text ? fixture.home_team_id::text,false)
          AND COALESCE(a.fitting_configuration->'inference_scope'->'competition_team_ids'->competition.id::text ? fixture.away_team_id::text,false)) DESC,
          a.created_at DESC, a.id DESC LIMIT 1
  ) scope ON TRUE`;

function unavailableReasonSql(mode: string): string {
  return `CASE WHEN prediction.id IS NOT NULL THEN NULL
    WHEN '${mode}'='PRODUCTION' THEN 'NO_PRODUCTION_CHAMPION'
    ELSE forecast_blocker_v1(
      fixture.fixture_status IN ('SCHEDULED','POSTPONED') AND CURRENT_TIMESTAMP < fixture.kickoff_at-INTERVAL '10 minutes',
      readiness.id IS NOT NULL, readiness.home_history_count, readiness.away_history_count,
      readiness.core_ready, readiness.data_class, readiness.priors_ready,
      scope.id IS NOT NULL, scope.finite_excluded, scope.competition_member, scope.home_member, scope.away_member)
    END`;
}

function fixtureSelect(mode: "PRODUCTION" | "SHADOW" | "RESEARCH", weekly = false): string {
  const role = mode === "PRODUCTION" ? "CHAMPION" : mode === "SHADOW" ? "CHALLENGER" : "RESEARCH";
  return `
  SELECT fixture.id, fixture.kickoff_at, fixture.fixture_status,
         fixture.home_team_id, fixture.away_team_id, competition.id AS competition_id,
         competition.competition_type,
         competition.canonical_name AS competition, competition.association_code,
         home.canonical_name AS home_team, away.canonical_name AS away_team,
         COALESCE(prediction.data_class, readiness.data_class, feature.data_class) AS data_class,
         prediction.prediction_stage,
         prediction.registry_role AS prediction_role,
         prediction.route_label,
         prediction.probability_source, prediction.probabilities, prediction.raw_lambdas,
         COALESCE(wh.evidence_state, 'WH_ASSUMED') AS wh_state,
         market.freshness_state AS market_freshness,
         market.odds AS market_odds,
         market.fair_probabilities AS market_fair_probabilities,
         market.observed_at AS market_observed_at,
         decision.id AS decision_snapshot_id,
         decision.state AS decision_state, decision.mode AS decision_mode,
         decision.reason_codes, decision.feq, decision.baq
         , market.freshness_state IS NOT NULL AS market_available
         , opportunity.market AS opportunity_market
         , opportunity.outcome AS opportunity_outcome
         , opportunity.edge_pp AS opportunity_edge_pp
         , opportunity.expected_value AS opportunity_expected_value
         , xi.confirmation_state AS xi_state
         , context.context_state AS context_state
         , ${unavailableReasonSql(mode)} AS forecast_unavailable_reason
         ${weekly ? `, feature.id IS NOT NULL AS feature_present,
           product_registry.market_eligible,
           prediction.artifact_id, prediction.artifact_hash,
           prediction.prediction_timestamp AS forecast_at,
           decision.decided_at, decision.decision_policy_version,
           market.source_provider, market.provider_event_id, market.retrieved_at,
           market.completion_state,
           attempt.outcome AS market_outcome, attempt.reason_code AS market_reason,
           attempt.recorded_at AS attempt_at, attempt.retry_after,
           legacy.attempted_at AS legacy_attempt_at,
           materialization.state AS feature_attempt_state,
           materialization.attempted_at AS feature_attempt_at,
           materialization.retry_after AS feature_retry_after,
           EXISTS (
             SELECT 1 FROM market_intelligence_snapshots aligned
             JOIN decision_snapshots assessed
               ON assessed.market_intelligence_snapshot_id=aligned.id
              AND assessed.prediction_snapshot_id=prediction.id
              AND assessed.fixture_id=fixture.id AND assessed.mode='SHADOW'
             WHERE aligned.fixture_id=fixture.id AND aligned.prediction_snapshot_id=prediction.id
               AND aligned.market_snapshot_id=market.id AND aligned.comparison_scope='SHADOW'
               AND aligned.comparison_state='COMPARISON_AVAILABLE' LIMIT 1
           ) AS aligned_intelligence` : ""}
  FROM fixtures AS fixture
  JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
  JOIN competitions AS competition ON competition.id = season.competition_id
  JOIN canonical_competition_registry AS product_registry
    ON product_registry.competition_id = competition.id
   AND product_registry.registry_version = (
     SELECT registry_version FROM canonical_country_registry
     ORDER BY created_at DESC, registry_version DESC LIMIT 1
   )
   AND product_registry.product_enabled
   AND product_registry.registry_status = 'ACTIVE'
  JOIN teams AS home ON home.id = fixture.home_team_id
  JOIN teams AS away ON away.id = fixture.away_team_id
  LEFT JOIN LATERAL (
    SELECT prediction.id, prediction.prediction_timestamp, prediction.data_class,
           prediction.prediction_stage, prediction.registry_role,
           (CASE WHEN artifact.fitting_configuration->>'route_kind' =
                          'DIXON_COLES_TEAM_SPECIFIC_STRICT'
                 THEN 'Team-specific' ELSE 'Pooled baseline' END) ||
           (CASE WHEN prediction.data_class = 'MODEL_BROAD'
                 THEN ' · Broad evidence' ELSE '' END) AS route_label,
           CASE WHEN calibrated_probabilities IS NULL THEN 'RAW' ELSE 'CALIBRATED' END AS probability_source,
           COALESCE(calibrated_probabilities, raw_probabilities) AS probabilities,
           raw_lambdas, artifact.id AS artifact_id, artifact.artifact_hash
    FROM prediction_snapshots AS prediction
    JOIN model_artifacts AS artifact ON artifact.id = prediction.model_artifact_id
    WHERE prediction.fixture_id = fixture.id AND prediction.registry_role = '${role}'
    ORDER BY CASE WHEN artifact.fitting_configuration->>'route_kind' =
                       'DIXON_COLES_TEAM_SPECIFIC_STRICT' THEN 1 ELSE 0 END DESC,
             prediction.prediction_timestamp DESC,
             prediction.created_at DESC, prediction.id DESC LIMIT 1
  ) AS prediction ON TRUE
  LEFT JOIN LATERAL (
    SELECT id, data_class
    FROM feature_snapshots
    WHERE fixture_id = fixture.id
    ORDER BY prediction_timestamp DESC, created_at DESC LIMIT 1
  ) AS feature ON TRUE
  ${READINESS_JOINS}
  LEFT JOIN LATERAL (
    SELECT evidence_state
    FROM william_hill_evidence_observations
    WHERE fixture_id = fixture.id AND evidence_scope = 'FIXTURE'
    ORDER BY observed_at DESC, created_at DESC LIMIT 1
  ) AS wh ON TRUE
  LEFT JOIN LATERAL (
    SELECT CASE
             WHEN COALESCE(snapshot.provider_updated_at, snapshot.retrieved_at) IS NULL
               OR COALESCE(snapshot.provider_updated_at, snapshot.retrieved_at) > CURRENT_TIMESTAMP
               THEN 'UNKNOWN'
             WHEN CURRENT_TIMESTAMP - COALESCE(snapshot.provider_updated_at, snapshot.retrieved_at)
               <= (CASE
                    WHEN fixture.kickoff_at - CURRENT_TIMESTAMP > INTERVAL '24 hours' THEN INTERVAL '6 hours'
                    WHEN fixture.kickoff_at - CURRENT_TIMESTAMP > INTERVAL '6 hours' THEN INTERVAL '2 hours'
                    WHEN fixture.kickoff_at - CURRENT_TIMESTAMP > INTERVAL '1 hour' THEN INTERVAL '1 hour'
                    ELSE INTERVAL '30 minutes' END) / 2 THEN 'FRESH'
             WHEN CURRENT_TIMESTAMP - COALESCE(snapshot.provider_updated_at, snapshot.retrieved_at)
               <= CASE
                    WHEN fixture.kickoff_at - CURRENT_TIMESTAMP > INTERVAL '24 hours' THEN INTERVAL '6 hours'
                    WHEN fixture.kickoff_at - CURRENT_TIMESTAMP > INTERVAL '6 hours' THEN INTERVAL '2 hours'
                    WHEN fixture.kickoff_at - CURRENT_TIMESTAMP > INTERVAL '1 hour' THEN INTERVAL '1 hour'
                    ELSE INTERVAL '30 minutes' END THEN 'AGING'
             ELSE 'STALE'
           END AS freshness_state,
           snapshot.id, snapshot.fair_probabilities, snapshot.observed_at, snapshot.retrieved_at,
           snapshot.completion_state, home_quote.source_provider, home_quote.provider_event_id,
           jsonb_strip_nulls(jsonb_build_object(
             'HOME', home_quote.decimal_odds,
             'DRAW', draw_quote.decimal_odds,
             'AWAY', away_quote.decimal_odds
           )) AS odds
    FROM market_snapshots AS snapshot
    LEFT JOIN market_quote_observations AS home_quote ON home_quote.id = snapshot.home_quote_id
    LEFT JOIN market_quote_observations AS draw_quote ON draw_quote.id = snapshot.draw_quote_id
    LEFT JOIN market_quote_observations AS away_quote ON away_quote.id = snapshot.away_quote_id
    WHERE snapshot.fixture_id = fixture.id
      AND snapshot.market IN ('MATCH_RESULT_1X2', '1X2', 'ONE_X_TWO')
      AND (snapshot.provider_updated_at IS NULL
        OR snapshot.provider_updated_at <= CURRENT_TIMESTAMP)
      AND snapshot.observed_at <= CURRENT_TIMESTAMP
      AND snapshot.retrieved_at <= CURRENT_TIMESTAMP
      AND snapshot.created_at <= CURRENT_TIMESTAMP
    ORDER BY COALESCE(snapshot.provider_updated_at,snapshot.retrieved_at) DESC,
             snapshot.observed_at DESC, snapshot.created_at DESC LIMIT 1
  ) AS market ON TRUE
  LEFT JOIN LATERAL (
    SELECT id, market, outcome, edge_pp, expected_value, market_snapshot_id
    FROM market_intelligence_snapshots
    WHERE fixture_id = fixture.id AND comparison_state = 'COMPARISON_AVAILABLE'
      AND comparison_scope = '${mode}'
      AND prediction_snapshot_id = prediction.id
    ORDER BY abs(edge_pp) DESC NULLS LAST, created_at DESC LIMIT 1
  ) AS opportunity ON TRUE
  LEFT JOIN LATERAL (
    SELECT CASE WHEN confirmation_state = 'CONFIRMED' THEN 'CONFIRMED' ELSE 'EXPECTED' END AS confirmation_state
    FROM expected_xi_snapshots
    WHERE fixture_id = fixture.id
    ORDER BY prediction_timestamp DESC, created_at DESC LIMIT 1
  ) AS xi ON TRUE
  LEFT JOIN LATERAL (
    SELECT CASE WHEN (context_quality->>'state') IS NULL THEN 'AVAILABLE' ELSE context_quality->>'state' END AS context_state
    FROM fixture_context_snapshots
    WHERE fixture_id = fixture.id
    ORDER BY prediction_timestamp DESC, created_at DESC LIMIT 1
  ) AS context ON TRUE
  LEFT JOIN LATERAL (
    SELECT id, state, mode, reason_codes, feq, baq, decided_at, decision_policy_version, market_intelligence_snapshot_id
    FROM decision_snapshots
    WHERE fixture_id = fixture.id AND mode = '${mode}'
      AND ((prediction.id IS NOT NULL AND prediction_snapshot_id = prediction.id)
        OR (prediction.id IS NULL AND prediction_snapshot_id IS NULL))
    ORDER BY decided_at DESC, created_at DESC LIMIT 1
  ) AS decision ON TRUE
  ${weekly ? `LEFT JOIN LATERAL (
    SELECT state, attempted_at, retry_after FROM football_materialization_attempts
    WHERE fixture_id=fixture.id AND kickoff_at=fixture.kickoff_at
      AND artifact_hash='6a30f3881b638257b79874dfbca6b575fce87ae4cde7d43d93250b36bf4abf10'
      AND attempted_at<=CURRENT_TIMESTAMP
    ORDER BY attempted_at DESC LIMIT 1
  ) materialization ON TRUE
  LEFT JOIN LATERAL (
    SELECT outcome, reason_code, recorded_at, retry_after
    FROM football_market_attempt_outcomes WHERE fixture_id=fixture.id
      AND recorded_at<=CURRENT_TIMESTAMP
      AND recorded_at>=fixture.kickoff_at-INTERVAL '7 days'
    ORDER BY recorded_at DESC, attempt_number DESC LIMIT 1
  ) attempt ON TRUE
  LEFT JOIN LATERAL (
    SELECT attempted_at FROM football_market_attempts WHERE fixture_id=fixture.id
      AND attempted_at>=fixture.kickoff_at-INTERVAL '7 days'
      AND attempted_at<=CURRENT_TIMESTAMP
    ORDER BY attempted_at DESC LIMIT 1
  ) legacy ON TRUE` : ""}`;
}

export async function getDailyFixtures(
  day: string,
  mode: "PRODUCTION" | "SHADOW" | "RESEARCH" = "PRODUCTION",
  horizon = false,
): Promise<DataEnvelope<DailyFixture[]>> {
  const result = await query<FixtureRow>(
    `${fixtureSelect(mode)}
     WHERE fixture.kickoff_at >= ($1::date::timestamp AT TIME ZONE 'Europe/London')
       AND fixture.kickoff_at < (($1::date+$2::int+1)::timestamp AT TIME ZONE 'Europe/London')
     ORDER BY fixture.kickoff_at, competition.canonical_name, home.canonical_name LIMIT 1001`,
    [day, horizon ? 7 : 0],
  );
  if (result.data.length > 1000) return { data: [], databaseState: "UNAVAILABLE", message: "Fixture read bound exceeded; narrow the date range." };
  return { ...result, data: result.data.map(mapFixture) };
}

export async function getNextFixtureDate(): Promise<DataEnvelope<string | null>> {
  const result = await query<{ fixture_date: string | null }>(
    `SELECT (kickoff_at AT TIME ZONE 'Europe/London')::date::text AS fixture_date
     FROM fixtures fixture
     JOIN competition_seasons season ON season.id=fixture.competition_season_id
     JOIN canonical_competition_registry registry
       ON registry.competition_id=season.competition_id
      AND registry.registry_version = (
        SELECT registry_version FROM canonical_country_registry
        ORDER BY created_at DESC, registry_version DESC LIMIT 1
      )
      AND registry.product_enabled AND registry.registry_status='ACTIVE'
     WHERE fixture.fixture_status IN ('SCHEDULED','POSTPONED')
       AND fixture.kickoff_at > CURRENT_TIMESTAMP
       AND fixture.kickoff_at < CURRENT_TIMESTAMP+INTERVAL '8 days'
     ORDER BY fixture.kickoff_at, fixture.id LIMIT 1`,
  );
  return { ...result, data: result.data[0]?.fixture_date ?? null };
}

interface MarketRow extends QueryResultRow {
  id: string;
  fixture_id: string;
  fixture_label: string;
  kickoff_at: Date;
  competition: string;
  market: string;
  completion_state: string;
  evidence_state: string;
  freshness_state: string;
  evidence_quality_state: string;
  source_provider: string;
  overround: unknown;
  fair_probabilities: Record<string, number> | null;
  raw_implied_probabilities: Record<string, number> | null;
  odds: Record<string, number> | null;
  observed_at: Date;
}

function mapMarket(row: MarketRow): MarketView {
  return {
    id: row.id,
    fixtureId: row.fixture_id,
    fixtureLabel: row.fixture_label,
    kickoffAt: iso(row.kickoff_at),
    competition: row.competition,
    market: row.market,
    completionState: row.completion_state,
    evidenceState: row.evidence_state,
    freshnessState: row.freshness_state,
    qualityState: row.evidence_quality_state,
    sourceProvider: row.source_provider,
    overround: numberOrNull(row.overround),
    fairProbabilities: row.fair_probabilities,
    rawImpliedProbabilities: row.raw_implied_probabilities,
    odds: row.odds ?? {},
    observedAt: iso(row.observed_at),
  };
}

const MARKET_SELECT = `
  SELECT market.id, market.fixture_id,
         home.canonical_name || ' · ' || away.canonical_name AS fixture_label,
         fixture.kickoff_at, competition.canonical_name AS competition,
         market.market, market.completion_state,
         market.evidence_state, market.freshness_state, market.evidence_quality_state,
         market.source_provider, market.overround, market.raw_implied_probabilities,
         market.fair_probabilities,
         jsonb_strip_nulls(jsonb_build_object(
           'HOME', home_q.decimal_odds, 'DRAW', draw_q.decimal_odds,
           'AWAY', away_q.decimal_odds, 'YES', yes_q.decimal_odds,
           'NO', no_q.decimal_odds, 'OVER', over_q.decimal_odds,
           'UNDER', under_q.decimal_odds
         )) AS odds,
         market.provider_updated_at, market.retrieved_at, market.observed_at
  FROM market_snapshots AS market
  JOIN fixtures AS fixture ON fixture.id = market.fixture_id
  JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
  JOIN competitions AS competition ON competition.id = season.competition_id
  JOIN teams AS home ON home.id = fixture.home_team_id
  JOIN teams AS away ON away.id = fixture.away_team_id
  LEFT JOIN market_quote_observations AS home_q ON home_q.id = market.home_quote_id
  LEFT JOIN market_quote_observations AS draw_q ON draw_q.id = market.draw_quote_id
  LEFT JOIN market_quote_observations AS away_q ON away_q.id = market.away_quote_id
  LEFT JOIN market_quote_observations AS yes_q ON yes_q.id = market.yes_quote_id
  LEFT JOIN market_quote_observations AS no_q ON no_q.id = market.no_quote_id
  LEFT JOIN market_quote_observations AS over_q ON over_q.id = market.over_quote_id
  LEFT JOIN market_quote_observations AS under_q ON under_q.id = market.under_quote_id`;

export async function getLatestMarkets(limit = 100): Promise<DataEnvelope<MarketView[]>> {
  if (!Number.isInteger(limit) || limit < 1 || limit > 100) throw new Error("INVALID_MARKET_READ_BOUND");
  const result = await query<MarketRow>(
    `SELECT id, fixture_id, fixture_label, kickoff_at, competition, market, completion_state, evidence_state, freshness_state, evidence_quality_state, source_provider, overround, raw_implied_probabilities, fair_probabilities, odds, provider_updated_at, retrieved_at, observed_at FROM (
       SELECT DISTINCT ON (market_view.fixture_id, market_view.market) id, fixture_id, fixture_label, kickoff_at, competition, market, completion_state, evidence_state, freshness_state, evidence_quality_state, source_provider, overround, raw_implied_probabilities, fair_probabilities, odds, provider_updated_at, retrieved_at, observed_at
       FROM (${MARKET_SELECT} WHERE fixture.kickoff_at >= CURRENT_TIMESTAMP-INTERVAL '1 day'
         AND fixture.kickoff_at < CURRENT_TIMESTAMP+INTERVAL '8 days') AS market_view
       ORDER BY market_view.fixture_id, market_view.market,
                COALESCE(market_view.provider_updated_at,market_view.retrieved_at) DESC,
                market_view.observed_at DESC
     ) AS latest_market
     ORDER BY latest_market.observed_at DESC
     LIMIT $1`,
    [limit],
  );
  return { ...result, data: result.data.map(mapMarket) };
}

interface DecisionRow extends QueryResultRow {
  id: string;
  fixture_id: string;
  fixture_label: string;
  kickoff_at: Date;
  competition: string;
  market: string;
  outcome: string;
  mode: string;
  state: string;
  reason_codes: unknown;
  robustness_tier: string;
  feq: unknown;
  baq: unknown;
  baq_component_status?: string | null;
  baq_policy_version?: string | null;
  baq_component_schema_version?: string | null;
  baq_components?: unknown;
  baq_weighted_score?: unknown;
  baq_reason_codes?: unknown;
  baq_cap_reason_codes?: unknown;
  baq_unavailable_reason?: string | null;
  is_primary: boolean;
  rank: number | null;
  decision_policy_version: string;
  decided_at: Date;
  previous_decision_id: string | null;
  model_probability: unknown;
  market_fair_probability: unknown;
  offered_odds: unknown;
  edge: unknown;
  expected_value: unknown;
  correlation_group: string;
  rank_tier: string | null;
  near_tie: boolean;
}

function mapDecision(row: DecisionRow): DecisionView {
  const componentStatus = row.baq_component_status ?? "LEGACY_COMPONENTS_UNAVAILABLE";
  const components = componentStatus === "COMPONENT_AWARE" && row.baq_components && typeof row.baq_components === "object" && !Array.isArray(row.baq_components)
    ? Object.fromEntries(Object.entries(row.baq_components).map(([key, value]) => [key, Number(value)]))
    : null;
  return {
    id: row.id,
    fixtureId: row.fixture_id,
    fixtureLabel: row.fixture_label,
    kickoffAt: iso(row.kickoff_at),
    competition: row.competition,
    market: row.market,
    outcome: row.outcome,
    mode: row.mode,
    state: row.state,
    reasonCodes: stringArray(row.reason_codes),
    robustnessTier: row.robustness_tier,
    feq: numberOrNull(row.feq),
    baq: Number(row.baq),
    baqEvidence: {
      status: componentStatus as DecisionView["baqEvidence"]["status"],
      policyVersion: row.baq_policy_version ?? null,
      componentSchemaVersion: row.baq_component_schema_version ?? null,
      components,
      weightedScore: numberOrNull(row.baq_weighted_score),
      reasonCodes: stringArray(row.baq_reason_codes),
      capReasonCodes: stringArray(row.baq_cap_reason_codes),
      unavailableReason: row.baq_unavailable_reason ?? null,
    },
    primary: row.is_primary,
    rank: row.rank,
    policyVersion: row.decision_policy_version,
    decidedAt: iso(row.decided_at),
    previousDecisionId: row.previous_decision_id,
    modelProbability: numberOrNull(row.model_probability),
    marketProbability: numberOrNull(row.market_fair_probability),
    offeredOdds: numberOrNull(row.offered_odds),
    edge: numberOrNull(row.edge),
    expectedValue: numberOrNull(row.expected_value),
    correlationGroup: row.correlation_group,
    rankTier: row.rank_tier,
    nearTie: row.near_tie,
  };
}

const DECISION_SELECT = `
  SELECT decision.id, decision.fixture_id,
         home.canonical_name || ' · ' || away.canonical_name AS fixture_label,
         fixture.kickoff_at, competition.canonical_name AS competition,
         decision.market, decision.outcome, decision.mode,
         decision.state, decision.reason_codes, decision.robustness_tier,
         decision.feq, decision.baq, decision.is_primary, decision.rank,
         decision.baq_component_status, decision.baq_policy_version,
         decision.baq_component_schema_version, decision.baq_components,
         decision.baq_weighted_score, decision.baq_reason_codes,
         decision.baq_cap_reason_codes, decision.baq_unavailable_reason,
         decision.decision_policy_version, decision.decided_at,
         decision.previous_decision_id, decision.model_probability,
         decision.market_fair_probability, decision.offered_odds, decision.edge,
         decision.expected_value, decision.correlation_group, decision.rank_tier,
         decision.near_tie
  FROM decision_snapshots AS decision
  JOIN fixtures AS fixture ON fixture.id = decision.fixture_id
  JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
  JOIN competitions AS competition ON competition.id = season.competition_id
  JOIN teams AS home ON home.id = fixture.home_team_id
  JOIN teams AS away ON away.id = fixture.away_team_id`;

export async function getDecisions(limit = 200): Promise<DataEnvelope<DecisionView[]>> {
  if (!Number.isInteger(limit) || limit < 1 || limit > 200) throw new Error("INVALID_DECISION_READ_BOUND");
  const result = await query<DecisionRow>(
    `${DECISION_SELECT} ORDER BY decision.decided_at DESC LIMIT $1`,
    [limit],
  );
  return { ...result, data: result.data.map(mapDecision) };
}

export async function getTopSelections(
  mode = "PRODUCTION",
  day?: string,
  horizon = false,
): Promise<DataEnvelope<DecisionView[]>> {
  if (mode === "SHADOW") {
    const result = await query<DecisionRow>(
      `WITH latest AS (
         SELECT DISTINCT ON (decision.fixture_id, decision.market, decision.outcome)
                decision.id, decision.fixture_id, decision.market, decision.outcome, decision.state, decision.reason_codes, decision.robustness_tier, decision.feq, decision.baq, decision.decision_policy_version, decision.decided_at, decision.previous_decision_id, decision.model_probability, decision.market_fair_probability, decision.offered_odds, decision.edge, decision.expected_value, decision.correlation_group
         FROM decision_snapshots AS decision
         JOIN fixtures AS fixture ON fixture.id = decision.fixture_id
         WHERE decision.mode = 'SHADOW'
           AND fixture.kickoff_at > CURRENT_TIMESTAMP
           AND fixture.kickoff_at < CURRENT_TIMESTAMP+INTERVAL '8 days'
           AND ($1::date IS NULL OR
                (fixture.kickoff_at AT TIME ZONE 'Europe/London')::date BETWEEN $1::date AND $1::date+$2::int)
         ORDER BY decision.fixture_id, decision.market, decision.outcome,
                  decision.decided_at DESC, decision.created_at DESC, decision.id DESC
       ), eligible AS (
         SELECT id, fixture_id, market, outcome, state, reason_codes, robustness_tier, feq, baq, decision_policy_version, decided_at, previous_decision_id, model_probability, market_fair_probability, offered_odds, edge, expected_value, correlation_group FROM latest WHERE edge > 0 AND expected_value > 0
       ), ranked AS (
         SELECT id, fixture_id, market, outcome, state, reason_codes, robustness_tier, feq, baq, decision_policy_version, decided_at, previous_decision_id, model_probability, market_fair_probability, offered_odds, edge, expected_value, correlation_group, row_number() OVER (
           ORDER BY CASE robustness_tier WHEN 'R3' THEN 0 WHEN 'R2' THEN 1
                                          WHEN 'R1' THEN 2 ELSE 3 END,
                    feq DESC NULLS LAST, baq DESC,
                    expected_value DESC, edge DESC,
                    market, outcome, fixture_id
         ) AS opportunity_rank
         FROM eligible
       )
       SELECT ranked.id, ranked.fixture_id,
              home.canonical_name || ' · ' || away.canonical_name AS fixture_label,
              fixture.kickoff_at, competition.canonical_name AS competition,
              ranked.market, ranked.outcome, 'SHADOW' AS mode,
              ranked.state, ranked.reason_codes, ranked.robustness_tier,
              ranked.feq, ranked.baq,
              TRUE AS is_primary, ranked.opportunity_rank::int AS rank,
              ranked.decision_policy_version,
              ranked.decided_at, ranked.previous_decision_id::text,
              ranked.model_probability, ranked.market_fair_probability,
              ranked.offered_odds, ranked.edge, ranked.expected_value,
              ranked.correlation_group,
              'OBSERVATIONAL' AS rank_tier, FALSE AS near_tie
       FROM ranked
       JOIN fixtures AS fixture ON fixture.id = ranked.fixture_id
       JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
       JOIN competitions AS competition ON competition.id = season.competition_id
       JOIN teams AS home ON home.id = fixture.home_team_id
       JOIN teams AS away ON away.id = fixture.away_team_id
       ORDER BY ranked.opportunity_rank LIMIT 5`,
      [day ?? null, horizon ? 7 : 0],
    );
    return { ...result, data: result.data.map(mapDecision) };
  }
  const result = await query<DecisionRow>(
    `${DECISION_SELECT}
     WHERE decision.mode = $1
       AND decision.state = 'ACTIONABLE'
       AND decision.is_primary
       AND ($2::date IS NULL OR (fixture.kickoff_at AT TIME ZONE 'Europe/London')::date BETWEEN $2::date AND $2::date+$3::int)
     ORDER BY decision.rank, decision.decided_at DESC
     LIMIT 5`,
    [mode, day ?? null, horizon ? 7 : 0],
  );
  return { ...result, data: result.data.map(mapDecision) };
}

interface DecisionRunRow extends QueryResultRow {
  report_date: Date | string;
  as_of: Date;
  mode: string;
  production_status: string;
  s0_count: number;
  candidate_count: number;
  actionable_count: number;
  primary_count: number;
}

export async function getLatestDecisionRun(mode = "PRODUCTION"): Promise<DataEnvelope<DecisionRunSummary | null>> {
  const result = await query<DecisionRunRow>(
    `SELECT report_date, as_of, mode, production_status, s0_count,
            candidate_count, actionable_count, primary_count
     FROM daily_decision_runs WHERE mode = $1
     ORDER BY as_of DESC LIMIT 1`,
    [mode],
  );
  const row = result.data[0];
  return {
    ...result,
    data: row ? {
      reportDate: row.report_date instanceof Date ? row.report_date.toISOString().slice(0, 10) : String(row.report_date),
      asOf: iso(row.as_of),
      mode: row.mode,
      productionStatus: row.production_status,
      universeCount: Number(row.s0_count),
      candidateCount: Number(row.candidate_count),
      actionableCount: Number(row.actionable_count),
      primaryCount: Number(row.primary_count),
    } : null,
  };
}

interface ProspectiveAggregateRow extends QueryResultRow {
  observations: string;
  valid_observations: string;
  completed_fixtures: string;
  evaluated_observations: string;
  headline_evaluations: string;
  latest_evaluated_at: Date | null;
  one_x_two_log_loss: number | null;
  one_x_two_brier: number | null;
  one_x_two_rps: number | null;
  btts_log_loss: number | null;
  btts_brier: number | null;
  over_log_loss: number | null;
  over_brier: number | null;
  scoreline_nll: number | null;
  calibration_state: string | null;
  one_x_two_ece: number | null;
  btts_ece: number | null;
  over_ece: number | null;
}

interface ProspectiveFunnelRow extends QueryResultRow {
  captured: string;
  outcome_available: string;
  evaluable: string;
  metric_eligible: string;
  pending: string;
  excluded: string;
  earliest: Date | null;
  latest: Date | null;
  one_x_two_log_loss: number | null;
  one_x_two_brier: number | null;
  one_x_two_rps: number | null;
  btts_log_loss: number | null;
  btts_brier: number | null;
  over_log_loss: number | null;
  over_brier: number | null;
  scoreline_nll: number | null;
}

interface ProspectiveStageRow extends QueryResultRow {
  stage: string;
  observations: string;
  valid: string;
  evaluated: string;
  metric_eligible: string;
}

interface ProspectiveModelRow extends QueryResultRow {
  artifact: string;
  role: string;
  data_class: string;
  stage: string;
  route: string;
  samples: string;
}

interface ProspectiveSliceRow extends QueryResultRow {
  competition: string;
  sample_count: string;
}

interface ProspectiveRecentRow extends QueryResultRow {
  fixture_id: string;
  fixture_label: string;
  stage: string;
  artifact: string;
  evaluated_at: Date | null;
  valid: boolean;
}

const PROSPECTIVE_FUNNEL = `
  WITH latest_outcome AS (
    SELECT DISTINCT ON (fixture_id) fixture_id, id, completed_at
    FROM prospective_outcomes
    ORDER BY fixture_id, correction_version DESC, created_at DESC
  ), latest_evaluation AS (
    SELECT DISTINCT ON (prospective_observation_id)
      prospective_observation_id, valid_for_headline_metrics, created_at,
      proper_scores
    FROM prospective_evaluations
    ORDER BY prospective_observation_id, evaluation_version DESC, created_at DESC
  ), funnel AS (
    SELECT o.id, o.created_at, o.prospective_valid,
      (outcome.id IS NOT NULL AND outcome.completed_at >= o.created_at) AS outcome_available,
      evaluation.prospective_observation_id IS NOT NULL AS evaluable,
      COALESCE(evaluation.valid_for_headline_metrics, FALSE) AS metric_eligible,
      evaluation.proper_scores
    FROM prospective_observations o
    LEFT JOIN latest_outcome outcome ON outcome.fixture_id = o.fixture_id
    LEFT JOIN latest_evaluation evaluation ON evaluation.prospective_observation_id = o.id
  )
`;

export async function getProspectivePerformance(): Promise<DataEnvelope<ProspectivePerformance>> {
  const [funnel, stages, models, slices, recent] = await Promise.all([
    query<ProspectiveFunnelRow>(`${PROSPECTIVE_FUNNEL}
      SELECT count(*)::text AS captured,
        count(*) FILTER (WHERE outcome_available)::text AS outcome_available,
        count(*) FILTER (WHERE evaluable AND prospective_valid)::text AS evaluable,
        count(*) FILTER (WHERE metric_eligible)::text AS metric_eligible,
        count(*) FILTER (WHERE prospective_valid AND NOT outcome_available)::text AS pending,
        count(*) FILTER (WHERE NOT prospective_valid OR (evaluable AND NOT metric_eligible))::text AS excluded,
        min(created_at) AS earliest, max(created_at) AS latest,
        avg((proper_scores->'ONE_X_TWO'->>'log_loss')::numeric) FILTER (WHERE metric_eligible) AS one_x_two_log_loss,
        avg((proper_scores->'ONE_X_TWO'->>'brier')::numeric) FILTER (WHERE metric_eligible) AS one_x_two_brier,
        avg((proper_scores->'ONE_X_TWO'->>'rps')::numeric) FILTER (WHERE metric_eligible) AS one_x_two_rps,
        avg((proper_scores->'BTTS'->>'log_loss')::numeric) FILTER (WHERE metric_eligible) AS btts_log_loss,
        avg((proper_scores->'BTTS'->>'brier')::numeric) FILTER (WHERE metric_eligible) AS btts_brier,
        avg((proper_scores->'OVER_2_5'->>'log_loss')::numeric) FILTER (WHERE metric_eligible) AS over_log_loss,
        avg((proper_scores->'OVER_2_5'->>'brier')::numeric) FILTER (WHERE metric_eligible) AS over_brier,
        avg((proper_scores->>'scoreline_nll')::numeric) FILTER (WHERE metric_eligible AND proper_scores->>'scoreline_nll' IS NOT NULL) AS scoreline_nll
      FROM funnel LIMIT 1`),
    query<ProspectiveStageRow>(`${PROSPECTIVE_FUNNEL}
      SELECT stage, count(*)::text AS observations,
        count(*) FILTER (WHERE prospective_valid)::text AS valid,
        count(*) FILTER (WHERE evaluable AND prospective_valid)::text AS evaluated,
        count(*) FILTER (WHERE metric_eligible)::text AS metric_eligible
      FROM funnel JOIN prospective_observations source ON source.id=funnel.id
      GROUP BY stage ORDER BY stage LIMIT 8`),
    query<ProspectiveModelRow>(`${PROSPECTIVE_FUNNEL}
      SELECT a.artifact_hash AS artifact, o.registry_role AS role, o.data_class,
        o.stage, COALESCE(a.fitting_configuration->>'route_kind','UNSPECIFIED') AS route,
        count(*) FILTER (WHERE funnel.metric_eligible)::text AS samples
      FROM funnel JOIN prospective_observations o ON o.id=funnel.id
      JOIN model_artifacts a ON a.id=o.model_artifact_id
      GROUP BY a.artifact_hash,o.registry_role,o.data_class,o.stage,
        COALESCE(a.fitting_configuration->>'route_kind','UNSPECIFIED')
      ORDER BY count(*) FILTER (WHERE funnel.metric_eligible) DESC, a.artifact_hash LIMIT 20`),
    query<ProspectiveSliceRow>(`${PROSPECTIVE_FUNNEL}
      SELECT c.canonical_name AS competition, count(*) FILTER (WHERE funnel.metric_eligible)::text AS sample_count
      FROM funnel JOIN prospective_observations o ON o.id=funnel.id
      JOIN fixtures f ON f.id=o.fixture_id
      JOIN competition_seasons cs ON cs.id=f.competition_season_id
      JOIN competitions c ON c.id=cs.competition_id
      GROUP BY c.canonical_name
      ORDER BY count(*) FILTER (WHERE funnel.metric_eligible) DESC, c.canonical_name LIMIT 12`),
    query<ProspectiveRecentRow>(`${PROSPECTIVE_FUNNEL}
      SELECT f.id AS fixture_id, home.canonical_name || ' — ' || away.canonical_name AS fixture_label,
        o.stage, a.artifact_hash AS artifact, evaluation.created_at AS evaluated_at,
        COALESCE(evaluation.valid_for_headline_metrics,FALSE) AS valid
      FROM funnel JOIN prospective_observations o ON o.id=funnel.id
      JOIN fixtures f ON f.id=o.fixture_id JOIN teams home ON home.id=f.home_team_id
      JOIN teams away ON away.id=f.away_team_id JOIN model_artifacts a ON a.id=o.model_artifact_id
      LEFT JOIN LATERAL (SELECT created_at, valid_for_headline_metrics FROM prospective_evaluations e
        WHERE e.prospective_observation_id=o.id ORDER BY e.evaluation_version DESC,e.created_at DESC LIMIT 1) evaluation ON TRUE
      ORDER BY COALESCE(evaluation.created_at,o.created_at) DESC, o.id DESC LIMIT 12`),
  ]);
  const row = funnel.data[0];
  const captured = Number(row?.captured ?? 0);
  const outcomeAvailable = Number(row?.outcome_available ?? 0);
  const evaluable = Number(row?.evaluable ?? 0);
  const metricEligible = Number(row?.metric_eligible ?? 0);
  const pending = Number(row?.pending ?? 0);
  const excluded = Number(row?.excluded ?? 0);
  const calibrationMinimum = 200;
  const status = captured === 0 ? "NO_EVIDENCE" : outcomeAvailable < captured ? "AWAITING_OUTCOMES" : metricEligible < calibrationMinimum ? "INSUFFICIENT_EVIDENCE" : "DESCRIPTIVE_EVIDENCE_AVAILABLE";
  const data: ProspectivePerformance = {
    status, champion: "NONE", evidenceSource: "PROSPECTIVE_SHADOW",
    evidenceWindow: { earliest: row?.earliest ? iso(row.earliest) : null, latest: row?.latest ? iso(row.latest) : null },
    counts: { captured, outcomeAvailable, evaluable, metricEligible, pending, excluded },
    limitations: ["PROSPECTIVE_EVIDENCE_ONLY", "NO_PRODUCTION_CHAMPION", "CALIBRATION_REQUIRES_200_VALID_SAMPLES"],
    sampleState: status, observations: captured, validObservations: evaluable, completedFixtures: outcomeAvailable,
    evaluatedObservations: evaluable, headlineEvaluations: metricEligible, calibrationMinimum,
    calibration: { state: metricEligible >= calibrationMinimum ? "DESCRIPTIVE_ONLY" : "INSUFFICIENT_EVIDENCE", oneXTwoEce: null, bttsEce: null, overEce: null },
    properScoring: { oneXTwoLogLoss: numberOrNull(row?.one_x_two_log_loss), oneXTwoBrier: numberOrNull(row?.one_x_two_brier), oneXTwoRps: numberOrNull(row?.one_x_two_rps), bttsLogLoss: numberOrNull(row?.btts_log_loss), bttsBrier: numberOrNull(row?.btts_brier), overLogLoss: numberOrNull(row?.over_log_loss), overBrier: numberOrNull(row?.over_brier), scorelineNll: numberOrNull(row?.scoreline_nll) },
    modelEvidence: { teamSpecific: models.data.filter(m => m.route.includes("TEAM_SPECIFIC")).reduce((n,m)=>n+Number(m.samples),0), pooled: models.data.filter(m => m.route.includes("POOLED")).reduce((n,m)=>n+Number(m.samples),0), matched: metricEligible },
    stages: stages.data.map(s => ({ stage:s.stage, observations:Number(s.observations), valid:Number(s.valid), evaluated:Number(s.evaluated), skipped:Number(s.observations)-Number(s.valid), missingEvidence:0, quotaBlocked:0 })),
    skipReasons: excluded ? [{ funnelStep:"EXCLUDED", reason:"INVALID_OR_NOT_METRIC_ELIGIBLE", count:excluded }] : [],
    models: models.data.map(m => ({ artifact:m.artifact, role:m.role, stage:m.stage, matchedSamples:Number(m.samples), logLoss:null, brier:null, rps:null, bttsLogLoss:null, bttsBrier:null, overLogLoss:null, overBrier:null, scorelineNll:null, dataClass:m.data_class, route:m.route, status:"SHADOW_ONLY" })),
    market: { evaluatedObservations:0, comparisons:0, realizedWins:0 }, edgeBins:[],
    slices: slices.data.map(s=>({ dimension:"competition", value:s.competition, sampleCount:Number(s.sample_count), logLoss:null, brier:null, rps:null })),
    recent: recent.data.map(r=>({ fixtureId:r.fixture_id, fixtureLabel:r.fixture_label, stage:r.stage, artifact:r.artifact, evaluatedAt:r.evaluated_at ? iso(r.evaluated_at) : "PENDING", valid:r.valid })),
    cost: [],
  };
  return { data, databaseState: funnel.databaseState, message: funnel.message };
}

export async function getProductCoverage(): Promise<DataEnvelope<ProductCoverage>> {
  const result = await query<{
    horizon_start: string;
    horizon_end: string;
    upcoming_fixtures: string;
    shadow_forecasts: string;
    shadow_comparisons: string;
    william_hill_priced: string;
    decision_coverage: string;
    rich_analysis_coverage: string;
    latest_refresh_at: Date | null;
    latest_forecast_at: Date | null;
    latest_market_observed_at: Date | null;
    latest_decision_at: Date | null;
    last_scheduler_at: Date | null;
    last_scheduler_state: string | null;
    unavailable: unknown;
  }>(
    `WITH upcoming AS MATERIALIZED (
       SELECT fixture.id, fixture.kickoff_at, fixture.fixture_status, fixture.home_team_id,
              fixture.away_team_id, season.competition_id
       FROM fixtures fixture JOIN competition_seasons season ON season.id=fixture.competition_season_id
       JOIN canonical_competition_registry registry ON registry.competition_id=season.competition_id
        AND registry.registry_version=(SELECT registry_version FROM canonical_country_registry ORDER BY created_at DESC,registry_version DESC LIMIT 1)
        AND registry.product_enabled AND registry.registry_status='ACTIVE'
       WHERE fixture.kickoff_at >= (((CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date)::timestamp AT TIME ZONE 'Europe/London')
         AND fixture.kickoff_at < (((CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date+8)::timestamp AT TIME ZONE 'Europe/London')
       ORDER BY fixture.kickoff_at,fixture.id LIMIT 1001
     ), matrix AS (
       SELECT fixture.id, prediction.id AS prediction_id,
         EXISTS (SELECT 1 FROM market_snapshots m WHERE m.fixture_id=fixture.id) AS priced,
         EXISTS (SELECT 1 FROM market_intelligence_snapshots m WHERE m.fixture_id=fixture.id AND m.comparison_scope='SHADOW'
                   AND m.comparison_state='COMPARISON_AVAILABLE' AND m.prediction_snapshot_id=prediction.id) AS compared,
         EXISTS (SELECT 1 FROM decision_snapshots d WHERE d.fixture_id=fixture.id AND d.mode='SHADOW'
                   AND ((prediction.id IS NOT NULL AND d.prediction_snapshot_id=prediction.id)
                     OR (prediction.id IS NULL AND d.prediction_snapshot_id IS NULL))) AS decided,
         (EXISTS (SELECT 1 FROM feature_snapshots fs WHERE fs.fixture_id=fixture.id)
          AND EXISTS (SELECT 1 FROM fixture_context_snapshots cs WHERE cs.fixture_id=fixture.id)
          AND EXISTS (SELECT 1 FROM expected_xi_snapshots xi WHERE xi.fixture_id=fixture.id)
          AND (SELECT count(*) FROM fixtures h JOIN fixture_current_results hr ON hr.fixture_id=h.id AND hr.result_finality='FINAL'
               WHERE h.fixture_status='COMPLETED' AND h.kickoff_at < fixture.kickoff_at
                 AND fixture.home_team_id IN (h.home_team_id,h.away_team_id)) >= 5
          AND (SELECT count(*) FROM fixtures a JOIN fixture_current_results ar ON ar.fixture_id=a.id AND ar.result_finality='FINAL'
               WHERE a.fixture_status='COMPLETED' AND a.kickoff_at < fixture.kickoff_at
                 AND fixture.away_team_id IN (a.home_team_id,a.away_team_id)) >= 5) AS rich_analysis,
         ${unavailableReasonSql("SHADOW")} AS unavailable_reason
       FROM upcoming fixture JOIN competitions competition ON competition.id=fixture.competition_id
       LEFT JOIN LATERAL (
         SELECT p.id FROM prediction_snapshots p JOIN model_artifacts a ON a.id=p.model_artifact_id
         WHERE p.fixture_id=fixture.id AND p.registry_role='CHALLENGER'
         ORDER BY (a.fitting_configuration->>'route_kind'='DIXON_COLES_TEAM_SPECIFIC_STRICT') DESC,
                  p.prediction_timestamp DESC,p.created_at DESC,p.id DESC LIMIT 1
       ) prediction ON TRUE
       ${READINESS_JOINS}
     )
     SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date::text AS horizon_start,
       ((CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date+7)::text AS horizon_end,
       count(*)::text AS upcoming_fixtures, count(prediction_id)::text AS shadow_forecasts,
       count(*) FILTER (WHERE compared)::text AS shadow_comparisons,
       count(*) FILTER (WHERE priced)::text AS william_hill_priced,
       count(*) FILTER (WHERE decided)::text AS decision_coverage,
       count(*) FILTER (WHERE rich_analysis)::text AS rich_analysis_coverage,
       (SELECT max(ended_at) FROM product_refresh_runs
         WHERE horizon_start <= (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date
           AND horizon_end >= CURRENT_TIMESTAMP) AS latest_refresh_at,
       (SELECT max(p.prediction_timestamp) FROM prediction_snapshots p JOIN upcoming u ON u.id=p.fixture_id) AS latest_forecast_at,
       (SELECT max(m.observed_at) FROM market_snapshots m JOIN upcoming u ON u.id=m.fixture_id) AS latest_market_observed_at,
       (SELECT max(d.decided_at) FROM decision_snapshots d JOIN upcoming u ON u.id=d.fixture_id AND d.mode='SHADOW') AS latest_decision_at,
       (SELECT ended_at FROM football_scheduler_runs WHERE state <> 'RUNNING' ORDER BY ended_at DESC NULLS LAST, started_at DESC LIMIT 1) AS last_scheduler_at,
       (SELECT state FROM football_scheduler_runs WHERE state <> 'RUNNING' ORDER BY ended_at DESC NULLS LAST, started_at DESC LIMIT 1) AS last_scheduler_state,
       COALESCE((SELECT jsonb_agg(jsonb_build_object('reason',reason,'count',count) ORDER BY reason)
         FROM (SELECT unavailable_reason AS reason,count(*) AS count FROM matrix
               WHERE unavailable_reason IS NOT NULL GROUP BY unavailable_reason) reasons),'[]'::jsonb) AS unavailable
     FROM matrix LIMIT 1`,
  );
  const row = result.data[0];
  if (Number(row?.upcoming_fixtures) > 1000) throw new Error("CURRENT_HORIZON_READ_BOUND_EXCEEDED");
  const unavailable = Array.isArray(row?.unavailable) ? row.unavailable : [];
  return {
    data: {
      horizonStart: String(row?.horizon_start ?? ""),
      horizonEnd: String(row?.horizon_end ?? ""),
      horizonLabel: row?.horizon_start && row?.horizon_end ? `Current governed horizon · ${row.horizon_start} → ${row.horizon_end}` : "Current governed horizon",
      dimensions: {
        fixtures: dimension(Number(row?.upcoming_fixtures ?? 0), Number(row?.upcoming_fixtures ?? 0), "Governed fixtures"),
        forecasts: dimension(Number(row?.shadow_forecasts ?? 0), Number(row?.upcoming_fixtures ?? 0), "Shadow forecasts"),
        markets: dimension(Number(row?.william_hill_priced ?? 0), Number(row?.upcoming_fixtures ?? 0), "Market coverage"),
        decisions: dimension(Number(row?.decision_coverage ?? 0), Number(row?.upcoming_fixtures ?? 0), "Decision coverage"),
        richAnalysis: dimension(Number(row?.rich_analysis_coverage ?? 0), Number(row?.upcoming_fixtures ?? 0), "Rich analysis / explanation"),
      },
      freshness: {
        latestRefreshAt: row?.latest_refresh_at ? iso(row.latest_refresh_at) : null,
        latestForecastAt: row?.latest_forecast_at ? iso(row.latest_forecast_at) : null,
        latestMarketObservedAt: row?.latest_market_observed_at ? iso(row.latest_market_observed_at) : null,
        latestDecisionAt: row?.latest_decision_at ? iso(row.latest_decision_at) : null,
      },
      scheduler: {
        clock: "QSTASH_FREE_SIGNED_SCHEDULE",
        cadence: "23 * * * * UTC",
        lastRunAt: row?.last_scheduler_at ? iso(row.last_scheduler_at) : null,
        lastState: row?.last_scheduler_state ?? null,
        nextOpportunityAt: nextCanonicalSchedule(),
      },
      upcomingFixtures: Number(row?.upcoming_fixtures ?? 0),
      shadowForecasts: Number(row?.shadow_forecasts ?? 0),
      shadowComparisons: Number(row?.shadow_comparisons ?? 0),
      williamHillPriced: Number(row?.william_hill_priced ?? 0),
      unavailable: unavailable.map((item) => {
        const value = item as { reason?: unknown; count?: unknown };
        return { reason: String(value.reason ?? "UNKNOWN"), count: Number(value.count ?? 0) };
      }),
    },
    databaseState: result.databaseState,
    message: result.message,
  };
}

function dimension(covered: number, denominator: number, label: string) {
  return {
    covered,
    denominator,
    percentage: denominator === 0 ? null : Math.max(0, Math.min(100, (covered / denominator) * 100)),
    supported: true,
    label,
  };
}

interface PredictionRow extends QueryResultRow {
  id: string;
  prediction_timestamp: Date;
  prediction_stage: string;
  registry_role: string;
  calibration_state: string;
  raw_probabilities: Record<string, Record<string, number>>;
  calibrated_probabilities: Record<string, Record<string, number>> | null;
  raw_lambdas: Record<string, number>;
  data_class: string;
  feq_snapshot: Record<string, unknown>;
  model_specification_version: string;
  model_artifact_id: string;
  fit_sample_count: unknown;
  evidence_classification: string | null;
  selection_basis: string | null;
  route_label: string | null;
  feature_snapshot_id: string;
  model_variant: string;
  fitted_parameters: Record<string, unknown>;
  fitting_configuration: Record<string, unknown>;
  model_diagnostics: Record<string, unknown>;
  xi_adjustments: Record<string, number> | null;
  context_adjustments: Record<string, number> | null;
}

interface IntelligenceRow extends QueryResultRow {
  id: string;
  fixture_id?: string;
  market: string;
  outcome: string;
  comparison_scope: string;
  comparison_state: string;
  probability_source: string;
  model_probability: unknown;
  market_fair_probability: unknown;
  offered_decimal_odds: unknown;
  model_fair_odds: unknown;
  edge_pp: unknown;
  expected_value: unknown;
  freshness_state: string;
}

export async function getLatestMarketComparisons(
  mode: "PRODUCTION" | "SHADOW" | "RESEARCH",
): Promise<DataEnvelope<MarketComparisonView[]>> {
  const result = await query<IntelligenceRow & { fixture_id: string }>(
    `SELECT DISTINCT ON (fixture_id, market, outcome)
            id, fixture_id::text, market, outcome, comparison_scope,
            comparison_state, probability_source, model_probability,
            market_fair_probability, offered_decimal_odds, model_fair_odds,
            edge_pp, expected_value, freshness_state
     FROM market_intelligence_snapshots
     WHERE comparison_scope = $1
       AND fixture_id IN (SELECT id FROM fixtures WHERE kickoff_at>=CURRENT_TIMESTAMP-INTERVAL '1 day'
          AND kickoff_at<CURRENT_TIMESTAMP+INTERVAL '8 days' ORDER BY kickoff_at,id LIMIT 1001)
     ORDER BY fixture_id, market, outcome, created_at DESC LIMIT 300`,
    [mode],
  );
  return {
    ...result,
    data: result.data.map((row) => ({ ...mapIntelligence(row), fixtureId: row.fixture_id })),
  };
}

function mapIntelligence(row: IntelligenceRow): IntelligenceView {
  return {
    id: row.id,
    market: row.market,
    outcome: row.outcome,
    scope: row.comparison_scope,
    state: row.comparison_state,
    probabilitySource: row.probability_source,
    modelProbability: numberOrNull(row.model_probability),
    marketProbability: numberOrNull(row.market_fair_probability),
    offeredOdds: numberOrNull(row.offered_decimal_odds),
    modelFairOdds: numberOrNull(row.model_fair_odds),
    edgePp: numberOrNull(row.edge_pp),
    expectedValue: numberOrNull(row.expected_value),
    freshnessState: row.freshness_state,
  };
}

interface HistoryRow extends QueryResultRow {
  id: string;
  kickoff_at: Date;
  competition: string;
  home_team_id: string;
  away_team_id: string;
  home_name: string;
  away_name: string;
  home_score: number | null;
  away_score: number | null;
}

function mapHistory(row: HistoryRow, teamId: string): HistoryFixture {
  const isHome = row.home_team_id === teamId;
  return {
    id: row.id,
    kickoffAt: iso(row.kickoff_at),
    competition: row.competition,
    opponent: isHome ? row.away_name : row.home_name,
    venue: isHome ? "HOME" : "AWAY",
    goalsFor: isHome ? row.home_score : row.away_score,
    goalsAgainst: isHome ? row.away_score : row.home_score,
  };
}

interface XiRow extends QueryResultRow {
  id: string;
  team_id: string;
  team_name: string;
  prediction_timestamp: Date;
  prediction_stage: string;
  confirmation_state: string;
  quality_state: string;
  delta_xi_attack: unknown;
  delta_xi_defence: unknown;
  delta_xi_gk: unknown;
  expected_starter_changes: unknown;
  xi_continuity: unknown;
  lineup_entropy: unknown;
  players: XiPlayerView[];
}

function mapXi(row: XiRow): XiTeamView {
  return {
    id: row.id,
    teamId: row.team_id,
    teamName: row.team_name,
    predictionTimestamp: iso(row.prediction_timestamp),
    stage: row.prediction_stage,
    confirmationState: row.confirmation_state,
    qualityState: row.quality_state,
    deltaAttack: numberOrNull(row.delta_xi_attack),
    deltaDefence: numberOrNull(row.delta_xi_defence),
    deltaGoalkeeper: numberOrNull(row.delta_xi_gk),
    expectedStarterChanges: numberOrNull(row.expected_starter_changes),
    continuity: numberOrNull(row.xi_continuity),
    lineupEntropy: numberOrNull(row.lineup_entropy),
    players: row.players ?? [],
  };
}

async function getLatestXi(fixtureId: string) {
  const result = await query<XiRow>(
    `WITH latest AS (
       SELECT DISTINCT ON (team_id) id, team_id, prediction_timestamp, prediction_stage, confirmation_state, quality_state, delta_xi_attack, delta_xi_defence, delta_xi_gk, expected_starter_changes, xi_continuity, lineup_entropy
       FROM expected_xi_snapshots
       WHERE fixture_id = $1::uuid
       ORDER BY team_id, prediction_timestamp DESC, created_at DESC LIMIT 2
     )
     SELECT xi.id, xi.team_id, team.canonical_name AS team_name,
            xi.prediction_timestamp, xi.prediction_stage, xi.confirmation_state,
            xi.quality_state, xi.delta_xi_attack, xi.delta_xi_defence, xi.delta_xi_gk,
            xi.expected_starter_changes, xi.xi_continuity, xi.lineup_entropy,
            COALESCE(jsonb_agg(jsonb_build_object(
              'id', player.id,
              'name', player.canonical_name,
              'role', entry.role_group,
              'availabilityState', entry.availability_state,
              'probabilityStart', entry.probability_start,
              'expectedMinutes', entry.expected_minutes,
              'sourceStage', entry.source_stage
            ) ORDER BY entry.probability_start DESC NULLS LAST, player.canonical_name)
            FILTER (WHERE entry.id IS NOT NULL), '[]'::jsonb) AS players
     FROM latest AS xi
     JOIN teams AS team ON team.id = xi.team_id
     LEFT JOIN expected_xi_players AS entry ON entry.xi_snapshot_id = xi.id
     LEFT JOIN players AS player ON player.id = entry.player_id
     GROUP BY xi.id, xi.team_id, team.canonical_name, xi.prediction_timestamp,
              xi.prediction_stage, xi.confirmation_state, xi.quality_state,
              xi.delta_xi_attack, xi.delta_xi_defence, xi.delta_xi_gk,
              xi.expected_starter_changes, xi.xi_continuity, xi.lineup_entropy LIMIT 2`,
    [fixtureId],
  );
  return { ...result, data: result.data.map(mapXi) };
}

interface ContextRow extends QueryResultRow {
  id: string;
  prediction_timestamp: Date;
  prediction_stage: string;
  context_schema_version: string;
  context_policy_version: string;
  competition_state: string;
  leg_number: number | null;
  aggregate_state: string;
  aggregate_home_goals: number | null;
  aggregate_away_goals: number | null;
  aggregate_home_difference: number | null;
  aggregate_away_difference: number | null;
  away_goals_rule: boolean | null;
  qualification_state: string;
  neutral_venue_state: string;
  rest_context: Record<string, unknown>;
  adjacent_fixture_pressure: { home?: Record<string, unknown>; away?: Record<string, unknown> };
  home_manager_regime: Record<string, unknown>;
  away_manager_regime: Record<string, unknown>;
  weather_state: Record<string, unknown>;
  context_quality: Record<string, unknown>;
  missingness_metadata: Record<string, unknown>;
}

async function getLatestContext(fixtureId: string) {
  const result = await query<ContextRow>(
    `SELECT id, prediction_timestamp, prediction_stage, context_schema_version,
            context_policy_version, competition_state, leg_number, aggregate_state,
            aggregate_home_goals, aggregate_away_goals, aggregate_home_difference,
            aggregate_away_difference, away_goals_rule, qualification_state,
            neutral_venue_state, rest_context, adjacent_fixture_pressure,
            home_manager_regime, away_manager_regime, weather_state, context_quality,
            missingness_metadata
     FROM fixture_context_snapshots
     WHERE fixture_id = $1::uuid
     ORDER BY prediction_timestamp DESC, created_at DESC LIMIT 1`,
    [fixtureId],
  );
  const row = result.data[0];
  const value: ContextView | null = row ? {
    id: row.id,
    predictionTimestamp: iso(row.prediction_timestamp),
    stage: row.prediction_stage,
    schemaVersion: row.context_schema_version,
    policyVersion: row.context_policy_version,
    competitionState: row.competition_state,
    legNumber: row.leg_number,
    aggregateState: row.aggregate_state,
    aggregateHomeGoals: row.aggregate_home_goals,
    aggregateAwayGoals: row.aggregate_away_goals,
    aggregateHomeDifference: row.aggregate_home_difference,
    aggregateAwayDifference: row.aggregate_away_difference,
    awayGoalsRule: row.away_goals_rule,
    qualificationState: row.qualification_state,
    neutralVenueState: row.neutral_venue_state,
    rest: row.rest_context,
    adjacentPressure: row.adjacent_fixture_pressure,
    homeManager: row.home_manager_regime,
    awayManager: row.away_manager_regime,
    weather: row.weather_state,
    quality: row.context_quality,
    missingness: row.missingness_metadata,
  } : null;
  return { ...result, data: value };
}

async function getHistory(teamId: string, asOf: string, future: boolean) {
  const result = await query<HistoryRow>(
    `SELECT fixture.id, fixture.kickoff_at, competition.canonical_name AS competition,
            fixture.home_team_id, fixture.away_team_id,
            home.canonical_name AS home_name, away.canonical_name AS away_name,
            result.home_score, result.away_score
     FROM fixtures AS fixture
     JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
     JOIN competitions AS competition ON competition.id = season.competition_id
     JOIN teams AS home ON home.id = fixture.home_team_id
     JOIN teams AS away ON away.id = fixture.away_team_id
     LEFT JOIN fixture_current_results AS result ON result.fixture_id = fixture.id
       AND result.result_finality = 'FINAL'
     WHERE $1::uuid IN (fixture.home_team_id, fixture.away_team_id)
       AND competition.is_official
       AND fixture.fixture_status = $3
       AND fixture.kickoff_at ${future ? ">" : "<"} $2::timestamptz
     ORDER BY fixture.kickoff_at ${future ? "ASC" : "DESC"}, fixture.id
     LIMIT $4`,
    [teamId, asOf, future ? "SCHEDULED" : "COMPLETED", future ? 3 : 5],
  );
  return { ...result, data: result.data.map((row) => mapHistory(row, teamId)) };
}

async function getH2H(homeTeamId: string, awayTeamId: string, asOf: string) {
  const result = await query<HistoryRow>(
    `SELECT fixture.id, fixture.kickoff_at, competition.canonical_name AS competition,
            fixture.home_team_id, fixture.away_team_id,
            home.canonical_name AS home_name, away.canonical_name AS away_name,
            result.home_score, result.away_score
     FROM fixtures AS fixture
     JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
     JOIN competitions AS competition ON competition.id = season.competition_id
     JOIN teams AS home ON home.id = fixture.home_team_id
     JOIN teams AS away ON away.id = fixture.away_team_id
     JOIN fixture_current_results AS result ON result.fixture_id = fixture.id
       AND result.result_finality = 'FINAL'
     WHERE competition.is_official
       AND fixture.fixture_status = 'COMPLETED'
       AND fixture.kickoff_at < $3::timestamptz
       AND ((fixture.home_team_id = $1::uuid AND fixture.away_team_id = $2::uuid)
         OR (fixture.home_team_id = $2::uuid AND fixture.away_team_id = $1::uuid))
     ORDER BY fixture.kickoff_at DESC, fixture.id
     LIMIT 5`,
    [homeTeamId, awayTeamId, asOf],
  );
  return {
    ...result,
    data: result.data.map((row): H2HFixture => ({
      id: row.id,
      kickoffAt: iso(row.kickoff_at),
      competition: row.competition,
      homeTeam: row.home_name,
      awayTeam: row.away_name,
      homeScore: Number(row.home_score),
      awayScore: Number(row.away_score),
    })),
  };
}

interface ScheduleRow extends QueryResultRow {
  id: string;
  prediction_timestamp: Date;
  feature_schema_version: string;
  feature_payload: Record<string, Record<string, { value?: unknown }>>;
}

function scheduleNumber(
  payload: ScheduleRow["feature_payload"],
  side: "home" | "away",
  feature: string,
): number | null {
  return numberOrNull(payload?.[side]?.[feature]?.value);
}

async function getSchedule(fixtureId: string): Promise<DataEnvelope<ScheduleView | null>> {
  const result = await query<ScheduleRow>(
    `SELECT id, prediction_timestamp, feature_schema_version, jsonb_build_object('home',jsonb_build_object('schedule.rest_days',feature_payload->'home'->'schedule.rest_days','schedule.fixture_count_7d',feature_payload->'home'->'schedule.fixture_count_7d','schedule.fixture_count_14d',feature_payload->'home'->'schedule.fixture_count_14d','schedule.rest_asymmetry',feature_payload->'home'->'schedule.rest_asymmetry','schedule.next_match_days',feature_payload->'home'->'schedule.next_match_days'),'away',jsonb_build_object('schedule.rest_days',feature_payload->'away'->'schedule.rest_days','schedule.fixture_count_7d',feature_payload->'away'->'schedule.fixture_count_7d','schedule.fixture_count_14d',feature_payload->'away'->'schedule.fixture_count_14d','schedule.rest_asymmetry',feature_payload->'away'->'schedule.rest_asymmetry','schedule.next_match_days',feature_payload->'away'->'schedule.next_match_days')) AS feature_payload
     FROM feature_snapshots
     WHERE fixture_id = $1::uuid
     ORDER BY prediction_timestamp DESC, created_at DESC LIMIT 1`,
    [fixtureId],
  );
  const row = result.data[0];
  return {
    ...result,
    data: row ? {
      featureSnapshotId: row.id,
      observedAt: iso(row.prediction_timestamp),
      featureSchemaVersion: row.feature_schema_version,
      home: {
        restDays: scheduleNumber(row.feature_payload, "home", "schedule.rest_days"),
        nextMatchDays: scheduleNumber(row.feature_payload, "home", "schedule.next_match_days"),
        fixtureCount14d: scheduleNumber(row.feature_payload, "home", "schedule.fixture_count_14d"),
        restAsymmetry: scheduleNumber(row.feature_payload, "home", "schedule.rest_asymmetry"),
      },
      away: {
        restDays: scheduleNumber(row.feature_payload, "away", "schedule.rest_days"),
        nextMatchDays: scheduleNumber(row.feature_payload, "away", "schedule.next_match_days"),
        fixtureCount14d: scheduleNumber(row.feature_payload, "away", "schedule.fixture_count_14d"),
        restAsymmetry: scheduleNumber(row.feature_payload, "away", "schedule.rest_asymmetry"),
      },
    } : null,
  };
}

export async function getFixtureDetail(
  id: string,
  mode: "PRODUCTION" | "SHADOW" | "RESEARCH" = "PRODUCTION",
): Promise<DataEnvelope<FixtureDetail | null>> {
  const base = await query<FixtureRow & {
    home_team_id: string;
    away_team_id: string;
    competition_id: string;
    competition_type: string;
  }>(
    `${fixtureSelect(mode)} WHERE fixture.id = $1::uuid LIMIT 1`,
    [id],
  );
  const row = base.data[0];
  if (!row) return { ...base, data: null };
  const predictionRole = mode === "PRODUCTION" ? "CHAMPION" : mode === "SHADOW" ? "CHALLENGER" : "RESEARCH";
  const [prediction, markets, intelligence, decisions, homeHistory, awayHistory, homeNext, awayNext, h2h, schedule, xi, context] =
    await Promise.all([
      query<PredictionRow>(
        `SELECT prediction.id, prediction.prediction_timestamp,
                prediction.prediction_stage, prediction.registry_role,
                calibration_state, raw_probabilities, calibrated_probabilities,
                raw_lambdas, prediction.data_class, feq_snapshot,
                prediction.model_diagnostics,
                prediction.model_specification_version,
                prediction.model_artifact_id::text,
                artifact.fitting_configuration->>'fit_sample_count' AS fit_sample_count,
                artifact.fitting_configuration->>'evidence_classification' AS evidence_classification,
                artifact.fitting_configuration->>'selection_basis' AS selection_basis,
                artifact.fitting_configuration->>'route_label' AS route_label,
                prediction.feature_snapshot_id::text, artifact.model_variant,
                jsonb_build_object(
                  'competition_intercepts', jsonb_build_object($3::text, artifact.fitted_parameters->'competition_intercepts'->$3::text),
                  'home_advantages', jsonb_build_object($3::text, artifact.fitted_parameters->'home_advantages'->$3::text),
                  'attack', jsonb_build_object($4::text, artifact.fitted_parameters->'attack'->$4::text, $5::text, artifact.fitted_parameters->'attack'->$5::text),
                  'defence', jsonb_build_object($4::text, artifact.fitted_parameters->'defence'->$4::text, $5::text, artifact.fitted_parameters->'defence'->$5::text)
                ) AS fitted_parameters,
                jsonb_build_object('route_kind', artifact.fitting_configuration->>'route_kind') AS fitting_configuration,
                xi.log_intensity_adjustments AS xi_adjustments,
                context.log_intensity_adjustments AS context_adjustments
         FROM prediction_snapshots AS prediction
         JOIN model_artifacts AS artifact ON artifact.id = prediction.model_artifact_id
         LEFT JOIN prediction_xi_adjustments AS xi ON xi.prediction_snapshot_id = prediction.id
         LEFT JOIN prediction_context_adjustments AS context ON context.prediction_snapshot_id = prediction.id
         WHERE prediction.fixture_id = $1::uuid AND prediction.registry_role = $2
         ORDER BY CASE WHEN artifact.fitting_configuration->>'route_kind' =
                            'DIXON_COLES_TEAM_SPECIFIC_STRICT' THEN 1 ELSE 0 END DESC,
                  prediction.prediction_timestamp DESC,
                  prediction.created_at DESC, prediction.id DESC LIMIT 1`,
        [id, predictionRole, row.competition_id, row.home_team_id, row.away_team_id],
      ),
      query<MarketRow>(
        `${MARKET_SELECT} WHERE market.fixture_id = $1::uuid
          ORDER BY COALESCE(market.provider_updated_at,market.retrieved_at) DESC,
                   market.observed_at DESC LIMIT 100`,
        [id],
      ),
      query<IntelligenceRow>(
        `SELECT DISTINCT ON (market, outcome)
                id, market, outcome, comparison_scope, comparison_state,
                probability_source, model_probability, market_fair_probability,
                offered_decimal_odds, model_fair_odds, edge_pp, expected_value,
                freshness_state
         FROM market_intelligence_snapshots WHERE fixture_id = $1::uuid
           AND comparison_scope = $2
           AND prediction_snapshot_id = (
             SELECT value.id FROM prediction_snapshots value
             JOIN model_artifacts artifact ON artifact.id=value.model_artifact_id
             WHERE value.fixture_id=$1::uuid AND value.registry_role=$3
             ORDER BY CASE WHEN artifact.fitting_configuration->>'route_kind'=
                                'DIXON_COLES_TEAM_SPECIFIC_STRICT' THEN 1 ELSE 0 END DESC,
                      value.prediction_timestamp DESC,value.created_at DESC,value.id DESC LIMIT 1
           )
         ORDER BY market, outcome, created_at DESC, id DESC LIMIT 100`,
        [id, mode, predictionRole],
      ),
      query<DecisionRow>(`${DECISION_SELECT} WHERE decision.fixture_id = $1::uuid AND decision.mode = $2 ORDER BY decision.decided_at DESC LIMIT 100`, [id, mode]),
      getHistory(row.home_team_id, iso(row.kickoff_at), false),
      getHistory(row.away_team_id, iso(row.kickoff_at), false),
      getHistory(row.home_team_id, iso(row.kickoff_at), true),
      getHistory(row.away_team_id, iso(row.kickoff_at), true),
      getH2H(row.home_team_id, row.away_team_id, iso(row.kickoff_at)),
      getSchedule(id),
      getLatestXi(id),
      getLatestContext(id),
    ]);
  const predictionRow = prediction.data[0];
  const predictionView: PredictionView | null = predictionRow
    ? {
        id: predictionRow.id,
        predictionTimestamp: iso(predictionRow.prediction_timestamp),
        stage: predictionRow.prediction_stage,
        role: predictionRow.registry_role,
        calibrationState: predictionRow.calibration_state,
        probabilitySource: predictionRow.calibrated_probabilities ? "CALIBRATED" : "RAW",
        probabilities: predictionRow.calibrated_probabilities ?? predictionRow.raw_probabilities,
        lambdas: predictionRow.raw_lambdas,
        dataClass: predictionRow.data_class,
        feq: predictionRow.feq_snapshot,
        modelVersion: predictionRow.model_specification_version,
        artifactId: predictionRow.model_artifact_id,
        fitSampleCount: numberOrNull(predictionRow.fit_sample_count),
        evidenceClassification: predictionRow.evidence_classification,
        selectionBasis: predictionRow.selection_basis,
        routeLabel: `${predictionRow.route_label ?? (
          predictionRow.model_variant === "DIXON_COLES"
            ? "Dixon–Coles · Team-specific"
            : "Independent Poisson · Pooled baseline"
        )}${predictionRow.data_class === "MODEL_BROAD" ? " · Broad evidence" : ""}`,
        featureSnapshotId: predictionRow.feature_snapshot_id,
        artifactVariant: predictionRow.model_variant,
        fittedParameters: predictionRow.fitted_parameters,
        fittingConfiguration: predictionRow.fitting_configuration,
        modelDiagnostics: predictionRow.model_diagnostics,
        xiAdjustments: predictionRow.xi_adjustments,
        contextAdjustments: predictionRow.context_adjustments,
      }
    : null;
  return {
    data: {
      fixture: {
        ...mapFixture(row),
        homeTeamId: row.home_team_id,
        awayTeamId: row.away_team_id,
        competitionId: row.competition_id,
        competitionType: row.competition_type,
      },
      prediction: predictionView,
      markets: markets.data.map(mapMarket),
      intelligence: intelligence.data.map(mapIntelligence),
      decisions: decisions.data.map(mapDecision),
      homeHistory: homeHistory.data,
      awayHistory: awayHistory.data,
      homeNext: homeNext.data,
      awayNext: awayNext.data,
      h2h: h2h.data,
      schedule: schedule.data,
      xi: {
        home: xi.data.find((item) => item.teamId === row.home_team_id) ?? null,
        away: xi.data.find((item) => item.teamId === row.away_team_id) ?? null,
      },
      context: context.data,
    },
    databaseState: "CONNECTED",
    message: null,
  };
}

interface CostRow extends QueryResultRow {
  provider: string;
  used_today: number;
  estimated_planned: number;
  known_remaining: number | null;
  reserve: number;
  cache_hit_count: number;
  real_request_count: number;
  blocked_count: number;
  monetary_cost_gbp: unknown;
  status: string;
}

export async function getCostSummary(): Promise<DataEnvelope<CostSummary[]>> {
  const result = await query<CostRow>(
    `SELECT cost.provider, cost.used_today, cost.estimated_planned,
            cost.known_remaining, cost.reserve, cost.cache_hit_count,
            cost.real_request_count, cost.blocked_count,
            cost.monetary_cost_gbp, cost.status
     FROM decision_cost_summaries AS cost
     JOIN daily_decision_runs AS run ON run.id = cost.run_id
     WHERE run.id = (SELECT id FROM daily_decision_runs ORDER BY as_of DESC LIMIT 1)
     ORDER BY cost.provider LIMIT 20`,
  );
  return {
    ...result,
    data: result.data.map((row) => ({
      provider: row.provider,
      usedToday: Number(row.used_today),
      estimatedPlanned: Number(row.estimated_planned),
      knownRemaining: row.known_remaining === null ? null : Number(row.known_remaining),
      reserve: Number(row.reserve),
      cacheHits: Number(row.cache_hit_count),
      realRequests: Number(row.real_request_count),
      blockedRequests: Number(row.blocked_count),
      monetaryCostGbp: Number(row.monetary_cost_gbp),
      status: row.status,
    })),
  };
}

export const getChampionStatus = cache(async function getChampionStatus(): Promise<DataEnvelope<ChampionStatus>> {
  const result = await query<{ active_count: string }>(
    `WITH latest AS (
       SELECT DISTINCT ON (data_class, prediction_stage, competition_id)
              model_artifact_id
       FROM champion_assignments
       WHERE effective_from <= CURRENT_TIMESTAMP
       ORDER BY data_class, prediction_stage, competition_id, effective_from DESC, created_at DESC
     ) SELECT count(*) FILTER (WHERE model_artifact_id IS NOT NULL)::text AS active_count FROM latest LIMIT 1`,
  );
  const active = Number(result.data[0]?.active_count ?? 0);
  const registryAvailable = result.databaseState === "CONNECTED";
  return {
    data: active > 0
      ? { availability: "CHAMPION_AVAILABLE", reason: "Promoted registry assignment" }
      : {
          availability: "NO_CHAMPION",
          reason: registryAvailable ? "Insufficient real history" : "Registry data not connected",
        },
    databaseState: result.databaseState,
    message: result.message,
  };
});

// One metadata row per request. Historical/research statistics are offline reports.
export const getSystemStatus = cache(async function getSystemStatus(): Promise<SystemStatus> {
  const result = await query<{ version: string | null; bytes: string; measured_at: Date }>(
    `SELECT (SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1) AS version,
            pg_database_size(current_database())::text AS bytes, CURRENT_TIMESTAMP AS measured_at
     LIMIT 1`,
  );
  const row = result.data[0];
  return {
    databaseState: result.databaseState,
    latestMigration: row?.version ?? null,
    storage: {
      bytes: row ? Number(row.bytes) : null,
      usedPercent: row ? Number(row.bytes) / 500_000_000 * 100 : null,
      measuredAt: row ? iso(row.measured_at) : null,
    },
  };
});

export const getProductShellStatus = cache(async function getProductShellStatus() {
  const result = await query<{ ready: number }>("SELECT 1 AS ready LIMIT 1");
  return { databaseState: result.databaseState };
});

// Production/local: once per Weekly request. Two bounded READ ONLY reads; no per-card query.
export async function getWeeklyBoard(): Promise<DataEnvelope<WeeklyBoard | null>> {
  const bulletin = await query(WEEKLY_BULLETIN_SQL);
  if (bulletin.databaseState !== "CONNECTED" || !bulletin.data[0]) {
    return { ...bulletin, data: null };
  }
  const meta = projectBulletin(bulletin.data[0]);
  const fixtures = await query<FixtureRow & WeeklyEvidenceRow>(
    `${fixtureSelect("SHADOW", true)}
     WHERE fixture.kickoff_at>=($1::date::timestamp AT TIME ZONE 'Europe/London')
       AND fixture.kickoff_at<(($1::date+7)::timestamp AT TIME ZONE 'Europe/London')
     ORDER BY fixture.kickoff_at, competition.canonical_name, home.canonical_name, fixture.id
     LIMIT 1001`, [meta.weekStart]);
  if (fixtures.databaseState !== "CONNECTED" || fixtures.data.length > 1000) {
    return { data: null, databaseState: "UNAVAILABLE", message: "Weekly fixtures could not be loaded within the read bound. Try again later." };
  }
  return { data: { ...meta, fixtures: fixtures.data.map(row => projectWeeklyFixture(mapFixture(row), row, meta.now)) }, databaseState: "CONNECTED", message: null };
}
