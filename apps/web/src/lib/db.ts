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
  ProductCoverage,
  ProspectivePerformance,
  ScheduleView,
  SystemStatus,
  XiPlayerView,
  XiTeamView,
} from "@/lib/types";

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

function fixtureSelect(mode: "PRODUCTION" | "SHADOW" | "RESEARCH"): string {
  const role = mode === "PRODUCTION" ? "CHAMPION" : mode === "SHADOW" ? "CHALLENGER" : "RESEARCH";
  return `
  SELECT fixture.id, fixture.kickoff_at, fixture.fixture_status,
         fixture.home_team_id, fixture.away_team_id, competition.id AS competition_id,
         competition.competition_type,
         competition.canonical_name AS competition, competition.association_code,
         home.canonical_name AS home_team, away.canonical_name AS away_team,
         COALESCE(prediction.data_class, feature.data_class) AS data_class,
         prediction.prediction_stage,
         prediction.registry_role AS prediction_role,
         prediction.route_label,
         prediction.probability_source, prediction.probabilities, prediction.raw_lambdas,
         COALESCE(wh.evidence_state, 'WH_ASSUMED') AS wh_state,
         market.freshness_state AS market_freshness,
         market.odds AS market_odds,
         market.fair_probabilities AS market_fair_probabilities,
         market.observed_at AS market_observed_at,
         decision.state AS decision_state, decision.mode AS decision_mode,
         decision.reason_codes, decision.feq, decision.baq
         , market.freshness_state IS NOT NULL AS market_available
         , opportunity.market AS opportunity_market
         , opportunity.outcome AS opportunity_outcome
         , opportunity.edge_pp AS opportunity_edge_pp
         , opportunity.expected_value AS opportunity_expected_value
         , xi.confirmation_state AS xi_state
         , context.context_state AS context_state
         , CASE
             WHEN prediction.registry_role IS NOT NULL THEN NULL
             WHEN '${mode}' = 'PRODUCTION' THEN 'NO_PRODUCTION_CHAMPION'
             WHEN feature.data_class = 'MODEL_DEGRADED' THEN 'TEAM_HISTORY_UNAVAILABLE'
             WHEN feature.id IS NULL THEN 'FEATURE_SNAPSHOT_UNAVAILABLE'
             WHEN NOT EXISTS (
               SELECT 1 FROM model_artifacts artifact
               WHERE artifact.status IN ('SHADOW_ELIGIBLE','PRODUCTION_ELIGIBLE')
                 AND (
                   artifact.data_class = feature.data_class
                   OR (artifact.data_class = 'MODEL_BASIC'
                       AND feature.data_class = 'MODEL_BROAD'
                       AND artifact.model_specification_version = 'goal-model-v1.0.0')
                 )
                 AND artifact.prediction_stage = 'EARLY'
             ) THEN 'NO_COMPATIBLE_SHADOW_ARTIFACT'
             ELSE 'FORECAST_NOT_CAPTURED'
           END AS forecast_unavailable_reason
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
           raw_lambdas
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
           snapshot.fair_probabilities, snapshot.observed_at,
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
      AND (prediction.prediction_timestamp IS NULL OR (
        (snapshot.provider_updated_at IS NULL
          OR snapshot.provider_updated_at <= prediction.prediction_timestamp)
        AND snapshot.observed_at <= prediction.prediction_timestamp
        AND snapshot.retrieved_at <= prediction.prediction_timestamp
        AND snapshot.created_at <= prediction.prediction_timestamp
      ))
    ORDER BY COALESCE(snapshot.provider_updated_at,snapshot.retrieved_at) DESC,
             snapshot.observed_at DESC, snapshot.created_at DESC LIMIT 1
  ) AS market ON TRUE
  LEFT JOIN LATERAL (
    SELECT market, outcome, edge_pp, expected_value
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
    SELECT state, mode, reason_codes, feq, baq
    FROM decision_snapshots
    WHERE fixture_id = fixture.id AND mode = '${mode}'
      AND ((prediction.id IS NOT NULL AND prediction_snapshot_id = prediction.id)
        OR (prediction.id IS NULL AND prediction_snapshot_id IS NULL))
    ORDER BY decided_at DESC, created_at DESC LIMIT 1
  ) AS decision ON TRUE`;
}

export async function getDailyFixtures(
  day: string,
  mode: "PRODUCTION" | "SHADOW" | "RESEARCH" = "PRODUCTION",
): Promise<DataEnvelope<DailyFixture[]>> {
  const result = await query<FixtureRow>(
    `${fixtureSelect(mode)}
     WHERE (fixture.kickoff_at AT TIME ZONE 'Europe/London')::date = $1::date
     ORDER BY fixture.kickoff_at, competition.canonical_name, home.canonical_name`,
    [day],
  );
  return { ...result, data: result.data.map(mapFixture) };
}

export async function getNextFixtureDate(): Promise<DataEnvelope<string | null>> {
  const result = await query<{ fixture_date: string | null }>(
    `SELECT min((kickoff_at AT TIME ZONE 'Europe/London')::date)::text AS fixture_date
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
       AND fixture.kickoff_at > CURRENT_TIMESTAMP`,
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
  const result = await query<MarketRow>(
    `SELECT * FROM (
       SELECT DISTINCT ON (market_view.fixture_id, market_view.market) *
       FROM (${MARKET_SELECT}) AS market_view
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
  const result = await query<DecisionRow>(
    `${DECISION_SELECT} ORDER BY decision.decided_at DESC LIMIT $1`,
    [limit],
  );
  return { ...result, data: result.data.map(mapDecision) };
}

export async function getTopSelections(
  mode = "PRODUCTION",
  day?: string,
): Promise<DataEnvelope<DecisionView[]>> {
  if (mode === "SHADOW") {
    const result = await query<DecisionRow>(
      `WITH latest AS (
         SELECT DISTINCT ON (decision.fixture_id, decision.market, decision.outcome)
                decision.*
         FROM decision_snapshots AS decision
         JOIN fixtures AS fixture ON fixture.id = decision.fixture_id
         WHERE decision.mode = 'SHADOW'
           AND fixture.kickoff_at > CURRENT_TIMESTAMP
           AND ($1::date IS NULL OR
                (fixture.kickoff_at AT TIME ZONE 'Europe/London')::date = $1::date)
         ORDER BY decision.fixture_id, decision.market, decision.outcome,
                  decision.decided_at DESC, decision.created_at DESC, decision.id DESC
       ), eligible AS (
         SELECT * FROM latest WHERE edge > 0 AND expected_value > 0
       ), ranked AS (
         SELECT eligible.*, row_number() OVER (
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
      [day ?? null],
    );
    return { ...result, data: result.data.map(mapDecision) };
  }
  const result = await query<DecisionRow>(
    `${DECISION_SELECT}
     WHERE decision.mode = $1
       AND decision.state = 'ACTIONABLE'
       AND decision.is_primary
       AND ($2::date IS NULL OR (fixture.kickoff_at AT TIME ZONE 'Europe/London')::date = $2::date)
     ORDER BY decision.rank, decision.decided_at DESC
     LIMIT 5`,
    [mode, day ?? null],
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

export const getProspectivePerformance = cache(async function getProspectivePerformance(): Promise<DataEnvelope<ProspectivePerformance>> {
  const [aggregate, stages, skipReasons, models, recent, cost, modelEvidence, market, edgeBins, slices] = await Promise.all([
    query<ProspectiveAggregateRow>(
      `WITH latest_eval AS (
         SELECT DISTINCT ON (prospective_observation_id) *
         FROM prospective_evaluations ORDER BY prospective_observation_id, evaluation_version DESC
       )
       SELECT
         (SELECT count(*)::text FROM prospective_observations) AS observations,
         (SELECT count(*)::text FROM prospective_observations WHERE prospective_valid) AS valid_observations,
         (SELECT count(DISTINCT fixture_id)::text FROM prospective_outcomes) AS completed_fixtures,
         (SELECT count(*)::text FROM latest_eval) AS evaluated_observations,
         (SELECT count(*)::text FROM latest_eval WHERE valid_for_headline_metrics) AS headline_evaluations,
         (SELECT max(created_at) FROM latest_eval) AS latest_evaluated_at,
         avg((proper_scores->'ONE_X_TWO'->>'log_loss')::double precision) FILTER (WHERE valid_for_headline_metrics) AS one_x_two_log_loss,
         avg((proper_scores->'ONE_X_TWO'->>'brier')::double precision) FILTER (WHERE valid_for_headline_metrics) AS one_x_two_brier,
         avg((proper_scores->'ONE_X_TWO'->>'rps')::double precision) FILTER (WHERE valid_for_headline_metrics) AS one_x_two_rps,
         avg((proper_scores->'BTTS'->>'log_loss')::double precision) FILTER (WHERE valid_for_headline_metrics) AS btts_log_loss,
         avg((proper_scores->'BTTS'->>'brier')::double precision) FILTER (WHERE valid_for_headline_metrics) AS btts_brier,
         avg((proper_scores->'OVER_2_5'->>'log_loss')::double precision) FILTER (WHERE valid_for_headline_metrics) AS over_log_loss,
         avg((proper_scores->'OVER_2_5'->>'brier')::double precision) FILTER (WHERE valid_for_headline_metrics) AS over_brier,
         avg((proper_scores->>'scoreline_nll')::double precision) FILTER (
           WHERE valid_for_headline_metrics AND proper_scores->>'scoreline_nll' IS NOT NULL
         ) AS scoreline_nll,
         CASE WHEN count(*) FILTER (WHERE valid_for_headline_metrics) = 0 THEN 'NO_SAMPLES'
              WHEN count(*) FILTER (WHERE valid_for_headline_metrics) >= 200
                THEN 'READY_FOR_CALIBRATION_ASSESSMENT'
              ELSE 'INSUFFICIENT_EVIDENCE' END AS calibration_state,
         NULL::double precision AS one_x_two_ece,
         NULL::double precision AS btts_ece,
         NULL::double precision AS over_ece
       FROM latest_eval`,
    ),
    query<{ stage: string; observations: string; valid: string; evaluated: string; skipped: string; missing_evidence: string; quota_blocked: string }>(
      `WITH stages AS (SELECT unnest(ARRAY['EARLY','PRE_XI','CONFIRMED_XI','FINAL_PRE_KICKOFF']) AS stage)
       SELECT stages.stage,
         (SELECT count(*) FROM prospective_observations o WHERE o.stage = stages.stage)::text AS observations,
         (SELECT count(*) FROM prospective_observations o WHERE o.stage = stages.stage AND o.prospective_valid)::text AS valid,
         (SELECT count(*) FROM prospective_evaluations e JOIN prospective_observations o ON o.id = e.prospective_observation_id WHERE o.stage = stages.stage)::text AS evaluated,
         (SELECT count(*) FROM prospective_scheduler_run_items i WHERE i.stage = stages.stage AND i.state = 'SKIPPED')::text AS skipped,
         (SELECT count(*) FROM prospective_scheduler_run_items i WHERE i.stage = stages.stage AND i.funnel_step = 'HISTORICAL_EVIDENCE')::text AS missing_evidence,
         (SELECT count(*) FROM prospective_scheduler_run_items i WHERE i.stage = stages.stage AND i.state = 'BLOCKED')::text AS quota_blocked
       FROM stages ORDER BY array_position(ARRAY['EARLY','PRE_XI','CONFIRMED_XI','FINAL_PRE_KICKOFF'], stages.stage)`,
    ),
    query<{ funnel_step: string; reason: string; count: string }>(
      `WITH latest_run AS (
         SELECT id FROM prospective_scheduler_runs ORDER BY started_at DESC, id DESC LIMIT 1
       )
       SELECT i.funnel_step, i.reason, count(*)::text AS count
       FROM prospective_scheduler_run_items i JOIN latest_run r ON r.id = i.run_id
       WHERE i.state IN ('SKIPPED','BLOCKED','FAILED')
       GROUP BY i.funnel_step, i.reason ORDER BY count(*) DESC, i.funnel_step, i.reason`,
    ),
    query<{ artifact: string; role: string; matched_samples: string; log_loss: number | null; brier: number | null; rps: number | null; btts_log_loss: number | null; btts_brier: number | null; over_log_loss: number | null; over_brier: number | null; scoreline_nll: number | null; data_class: string; route: string; status: string }>(
       `WITH latest_eval AS (
         SELECT DISTINCT ON (prospective_observation_id) * FROM prospective_evaluations ORDER BY prospective_observation_id, evaluation_version DESC
       ), matched AS (
         SELECT o.fixture_id, o.stage, o.data_class, o.prediction_cutoff
         FROM prospective_observations o JOIN latest_eval e ON e.prospective_observation_id = o.id
         JOIN model_artifacts candidate ON candidate.id = o.model_artifact_id
         WHERE e.valid_for_headline_metrics
         GROUP BY o.fixture_id, o.stage, o.data_class, o.prediction_cutoff
         HAVING count(*) FILTER (WHERE candidate.model_variant = 'DIXON_COLES') > 0
            AND count(*) FILTER (WHERE candidate.model_variant = 'INDEPENDENT_POISSON') > 0
       )
       SELECT o.model_artifact_id::text AS artifact, o.registry_role AS role,
         count(*)::text AS matched_samples,
         avg((e.proper_scores->'ONE_X_TWO'->>'log_loss')::double precision) AS log_loss,
         avg((e.proper_scores->'ONE_X_TWO'->>'brier')::double precision) AS brier,
         avg((e.proper_scores->'ONE_X_TWO'->>'rps')::double precision) AS rps,
         avg((e.proper_scores->'BTTS'->>'log_loss')::double precision) AS btts_log_loss,
         avg((e.proper_scores->'BTTS'->>'brier')::double precision) AS btts_brier,
         avg((e.proper_scores->'OVER_2_5'->>'log_loss')::double precision) AS over_log_loss,
         avg((e.proper_scores->'OVER_2_5'->>'brier')::double precision) AS over_brier,
         avg((e.proper_scores->>'scoreline_nll')::double precision) FILTER (
           WHERE e.proper_scores->>'scoreline_nll' IS NOT NULL
         ) AS scoreline_nll,
         o.data_class,
         CASE WHEN artifact.model_variant = 'DIXON_COLES'
              THEN 'Dixon–Coles · Team-specific'
              ELSE 'Independent Poisson · Pooled baseline' END AS route,
         CASE WHEN count(*) > 0 THEN 'EARLY_SIGNAL_ONLY'
              ELSE 'INSUFFICIENT_MATCHED_EVIDENCE' END AS status
       FROM prospective_observations o JOIN latest_eval e ON e.prospective_observation_id = o.id
       JOIN model_artifacts artifact ON artifact.id = o.model_artifact_id
       JOIN matched m ON m.fixture_id = o.fixture_id AND m.stage = o.stage
         AND m.data_class = o.data_class AND m.prediction_cutoff = o.prediction_cutoff
       WHERE e.valid_for_headline_metrics
       GROUP BY o.model_artifact_id, o.registry_role, o.data_class, artifact.model_variant
       ORDER BY matched_samples DESC`,
    ),
    query<{ fixture_id: string; fixture_label: string; stage: string; artifact: string; evaluated_at: Date; valid: boolean }>(
      `SELECT o.fixture_id::text, home.canonical_name || ' · ' || away.canonical_name AS fixture_label,
              o.stage, o.model_artifact_id::text AS artifact, e.created_at AS evaluated_at,
              e.valid_for_headline_metrics AS valid
       FROM prospective_evaluations e JOIN prospective_observations o ON o.id = e.prospective_observation_id
       JOIN fixtures f ON f.id = o.fixture_id JOIN teams home ON home.id = f.home_team_id JOIN teams away ON away.id = f.away_team_id
       ORDER BY e.created_at DESC LIMIT 20`,
    ),
    query<{ provider: string; stage: string | null; requests: string; units: string; cache_hits: string; blocked: string; monetary_cost_gbp: number }>(
      `SELECT provider, stage, sum(request_count)::text AS requests, sum(quota_units)::text AS units,
              sum(cache_hits)::text AS cache_hits, sum(blocked_calls)::text AS blocked,
              sum(monetary_cost_gbp)::double precision AS monetary_cost_gbp
       FROM prospective_cost_attributions GROUP BY provider, stage ORDER BY provider, stage`,
    ),
    query<{ team_specific: string; pooled: string; matched: string }>(
      `WITH latest_eval AS (
         SELECT DISTINCT ON (prospective_observation_id) *
         FROM prospective_evaluations ORDER BY prospective_observation_id, evaluation_version DESC
       ), evaluated AS (
         SELECT observation.*, artifact.model_variant
         FROM prospective_observations observation
         JOIN latest_eval evaluation ON evaluation.prospective_observation_id = observation.id
         JOIN model_artifacts artifact ON artifact.id = observation.model_artifact_id
         WHERE evaluation.valid_for_headline_metrics
       ), matched AS (
         SELECT fixture_id, stage, data_class, prediction_cutoff
         FROM evaluated GROUP BY fixture_id, stage, data_class, prediction_cutoff
         HAVING count(*) FILTER (WHERE model_variant = 'DIXON_COLES') > 0
            AND count(*) FILTER (WHERE model_variant = 'INDEPENDENT_POISSON') > 0
       )
       SELECT count(*) FILTER (WHERE model_variant = 'DIXON_COLES')::text AS team_specific,
              count(*) FILTER (WHERE model_variant = 'INDEPENDENT_POISSON')::text AS pooled,
              (SELECT count(*)::text FROM matched) AS matched
       FROM evaluated`,
    ),
    query<{ evaluated: string; comparisons: string; realized_wins: string }>(
      `WITH latest_eval AS (
         SELECT DISTINCT ON (prospective_observation_id) *
         FROM prospective_evaluations ORDER BY prospective_observation_id, evaluation_version DESC
       ), comparisons AS (
         SELECT comparison
         FROM latest_eval evaluation,
              LATERAL jsonb_array_elements(
                CASE WHEN jsonb_typeof(evaluation.market_diagnostics->'comparisons') = 'array'
                     THEN evaluation.market_diagnostics->'comparisons' ELSE '[]'::jsonb END
              ) comparison
         WHERE evaluation.valid_for_headline_metrics
       )
       SELECT (SELECT count(*) FROM latest_eval
               WHERE market_diagnostics->>'state' = 'DESCRIPTIVE_ONLY')::text AS evaluated,
              count(*)::text AS comparisons,
              count(*) FILTER (WHERE (comparison->>'realized')::boolean)::text AS realized_wins
       FROM comparisons`,
    ),
    query<{ bin: string; sample_count: string; realized_wins: string }>(
      `WITH latest_eval AS (
         SELECT DISTINCT ON (prospective_observation_id) *
         FROM prospective_evaluations ORDER BY prospective_observation_id, evaluation_version DESC
       ), comparisons AS (
         SELECT comparison
         FROM latest_eval evaluation,
              LATERAL jsonb_array_elements(
                CASE WHEN jsonb_typeof(evaluation.market_diagnostics->'comparisons') = 'array'
                     THEN evaluation.market_diagnostics->'comparisons' ELSE '[]'::jsonb END
              ) comparison
         WHERE evaluation.valid_for_headline_metrics
       )
       SELECT comparison->>'absolute_edge_bin' AS bin, count(*)::text AS sample_count,
              count(*) FILTER (WHERE (comparison->>'realized')::boolean)::text AS realized_wins
       FROM comparisons GROUP BY comparison->>'absolute_edge_bin' ORDER BY bin`,
    ),
    query<{ dimension: string; value: string; sample_count: string; log_loss: number | null; brier: number | null; rps: number | null }>(
      `WITH latest_eval AS (
         SELECT DISTINCT ON (prospective_observation_id) *
         FROM prospective_evaluations ORDER BY prospective_observation_id, evaluation_version DESC
       ), evidence AS (
         SELECT observation.stage, observation.data_class, competition.canonical_name AS competition,
                CASE WHEN artifact.model_variant = 'DIXON_COLES'
                     THEN 'Dixon–Coles · Team-specific'
                     ELSE 'Independent Poisson · Pooled baseline' END AS route,
                evaluation.proper_scores
         FROM latest_eval evaluation
         JOIN prospective_observations observation ON observation.id = evaluation.prospective_observation_id
         JOIN model_artifacts artifact ON artifact.id = observation.model_artifact_id
         JOIN fixtures fixture ON fixture.id = observation.fixture_id
         JOIN competition_seasons season ON season.id = fixture.competition_season_id
         JOIN competitions competition ON competition.id = season.competition_id
         WHERE evaluation.valid_for_headline_metrics
       ), dimensions AS (
         SELECT 'STAGE' AS dimension, stage AS value, proper_scores FROM evidence
         UNION ALL SELECT 'DATA_CLASS', data_class, proper_scores FROM evidence
         UNION ALL SELECT 'COMPETITION', competition, proper_scores FROM evidence
         UNION ALL SELECT 'ROUTE', route, proper_scores FROM evidence
       )
       SELECT dimension, value, count(*)::text AS sample_count,
              avg((proper_scores->'ONE_X_TWO'->>'log_loss')::double precision) AS log_loss,
              avg((proper_scores->'ONE_X_TWO'->>'brier')::double precision) AS brier,
              avg((proper_scores->'ONE_X_TWO'->>'rps')::double precision) AS rps
       FROM dimensions GROUP BY dimension, value ORDER BY dimension, value`,
    ),
  ]);
  const row = aggregate.data[0];
  const valid = Number(row?.valid_observations ?? 0);
  const data: ProspectivePerformance = {
    sampleState: Number(row?.evaluated_observations ?? 0) === 0 ? "NO_EVALUATED_MATCHES" : Number(modelEvidence.data[0]?.matched ?? 0) > 0 ? "EARLY_SIGNAL_ONLY" : "INSUFFICIENT_MATCHED_EVIDENCE",
    observations: Number(row?.observations ?? 0),
    validObservations: valid,
    completedFixtures: Number(row?.completed_fixtures ?? 0),
    evaluatedObservations: Number(row?.evaluated_observations ?? 0),
    headlineEvaluations: Number(row?.headline_evaluations ?? 0),
    calibrationMinimum: 200,
    calibration: {
      state: row?.calibration_state ?? "NO_SAMPLES",
      oneXTwoEce: numberOrNull(row?.one_x_two_ece),
      bttsEce: numberOrNull(row?.btts_ece),
      overEce: numberOrNull(row?.over_ece),
    },
    properScoring: {
      oneXTwoLogLoss: numberOrNull(row?.one_x_two_log_loss), oneXTwoBrier: numberOrNull(row?.one_x_two_brier), oneXTwoRps: numberOrNull(row?.one_x_two_rps),
      bttsLogLoss: numberOrNull(row?.btts_log_loss), bttsBrier: numberOrNull(row?.btts_brier), overLogLoss: numberOrNull(row?.over_log_loss), overBrier: numberOrNull(row?.over_brier), scorelineNll: numberOrNull(row?.scoreline_nll),
    },
    modelEvidence: { teamSpecific: Number(modelEvidence.data[0]?.team_specific ?? 0), pooled: Number(modelEvidence.data[0]?.pooled ?? 0), matched: Number(modelEvidence.data[0]?.matched ?? 0) },
    stages: stages.data.map((item) => ({ stage: item.stage, observations: Number(item.observations), valid: Number(item.valid), evaluated: Number(item.evaluated), skipped: Number(item.skipped), missingEvidence: Number(item.missing_evidence), quotaBlocked: Number(item.quota_blocked) })),
    skipReasons: skipReasons.data.map((item) => ({ funnelStep: item.funnel_step, reason: item.reason, count: Number(item.count) })),
    models: models.data.map((item) => ({ artifact: item.artifact, role: item.role, matchedSamples: Number(item.matched_samples), logLoss: numberOrNull(item.log_loss), brier: numberOrNull(item.brier), rps: numberOrNull(item.rps), bttsLogLoss: numberOrNull(item.btts_log_loss), bttsBrier: numberOrNull(item.btts_brier), overLogLoss: numberOrNull(item.over_log_loss), overBrier: numberOrNull(item.over_brier), scorelineNll: numberOrNull(item.scoreline_nll), dataClass: item.data_class, route: item.route, status: item.status })),
    market: { evaluatedObservations: Number(market.data[0]?.evaluated ?? 0), comparisons: Number(market.data[0]?.comparisons ?? 0), realizedWins: Number(market.data[0]?.realized_wins ?? 0) },
    edgeBins: edgeBins.data.map((item) => ({ bin: item.bin, sampleCount: Number(item.sample_count), realizedWins: Number(item.realized_wins) })),
    slices: slices.data.map((item) => ({ dimension: item.dimension, value: item.value, sampleCount: Number(item.sample_count), logLoss: numberOrNull(item.log_loss), brier: numberOrNull(item.brier), rps: numberOrNull(item.rps) })),
    recent: recent.data.map((item) => ({ fixtureId: item.fixture_id, fixtureLabel: item.fixture_label, stage: item.stage, artifact: item.artifact, evaluatedAt: iso(item.evaluated_at), valid: item.valid })),
    cost: cost.data.map((item) => ({ provider: item.provider, stage: item.stage, requests: Number(item.requests), units: Number(item.units), cacheHits: Number(item.cache_hits), blocked: Number(item.blocked), monetaryCostGbp: Number(item.monetary_cost_gbp ?? 0) })),
  };
  return { data, databaseState: aggregate.databaseState, message: aggregate.message };
});

export async function getProductCoverage(): Promise<DataEnvelope<ProductCoverage>> {
  const result = await query<{
    upcoming_fixtures: string;
    shadow_forecasts: string;
    shadow_comparisons: string;
    william_hill_priced: string;
    unavailable: unknown;
  }>(
    `WITH upcoming AS (
       SELECT fixture.* FROM fixtures AS fixture
       JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
       JOIN competitions AS competition ON competition.id = season.competition_id
       JOIN canonical_competition_registry AS registry
         ON registry.competition_id = competition.id
        AND registry.registry_version = (
          SELECT registry_version FROM canonical_country_registry
          ORDER BY created_at DESC, registry_version DESC LIMIT 1
        )
        AND registry.product_enabled AND registry.registry_status = 'ACTIVE'
       WHERE fixture.fixture_status IN ('SCHEDULED','POSTPONED')
         AND fixture.kickoff_at > CURRENT_TIMESTAMP
         AND fixture.kickoff_at <= CURRENT_TIMESTAMP + INTERVAL '7 days'
     ), matrix AS (
       SELECT fixture.id, prediction.id AS prediction_id, feature.data_class,
              EXISTS (SELECT 1 FROM market_snapshots market
                      WHERE market.fixture_id = fixture.id) AS priced,
              EXISTS (SELECT 1 FROM market_intelligence_snapshots intelligence
                      WHERE intelligence.fixture_id = fixture.id
                        AND intelligence.comparison_scope = 'SHADOW'
                        AND intelligence.comparison_state = 'COMPARISON_AVAILABLE'
                        AND intelligence.prediction_snapshot_id = prediction.id) AS compared,
              CASE
                WHEN prediction.id IS NOT NULL THEN NULL
                WHEN feature.data_class = 'MODEL_DEGRADED' THEN 'TEAM_HISTORY_UNAVAILABLE'
                WHEN feature.id IS NULL THEN 'FEATURE_SNAPSHOT_UNAVAILABLE'
                ELSE 'FORECAST_NOT_CAPTURED'
              END AS unavailable_reason
       FROM upcoming AS fixture
       LEFT JOIN LATERAL (
         SELECT prediction.id FROM prediction_snapshots prediction
         JOIN model_artifacts artifact ON artifact.id = prediction.model_artifact_id
         WHERE prediction.fixture_id = fixture.id AND prediction.registry_role = 'CHALLENGER'
         ORDER BY CASE WHEN artifact.fitting_configuration->>'route_kind' =
                            'DIXON_COLES_TEAM_SPECIFIC_STRICT' THEN 1 ELSE 0 END DESC,
                  prediction.prediction_timestamp DESC, prediction.created_at DESC LIMIT 1
       ) AS prediction ON TRUE
       LEFT JOIN LATERAL (
         SELECT id, data_class FROM feature_snapshots
         WHERE fixture_id = fixture.id
         ORDER BY prediction_timestamp DESC, created_at DESC LIMIT 1
       ) AS feature ON TRUE
     )
     SELECT count(*)::text AS upcoming_fixtures,
            count(prediction_id)::text AS shadow_forecasts,
            count(*) FILTER (WHERE compared)::text AS shadow_comparisons,
            count(*) FILTER (WHERE priced)::text AS william_hill_priced,
            COALESCE((SELECT jsonb_agg(jsonb_build_object('reason', reason, 'count', count)
                                      ORDER BY reason)
                      FROM (SELECT unavailable_reason AS reason, count(*) AS count
                            FROM matrix WHERE unavailable_reason IS NOT NULL
                            GROUP BY unavailable_reason) reasons), '[]'::jsonb) AS unavailable
     FROM matrix`,
  );
  const row = result.data[0];
  const unavailable = Array.isArray(row?.unavailable) ? row.unavailable : [];
  return {
    data: {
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
     ORDER BY fixture_id, market, outcome, created_at DESC`,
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
       SELECT DISTINCT ON (team_id) *
       FROM expected_xi_snapshots
       WHERE fixture_id = $1::uuid
       ORDER BY team_id, prediction_timestamp DESC, created_at DESC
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
              xi.expected_starter_changes, xi.xi_continuity, xi.lineup_entropy`,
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
    `SELECT id, prediction_timestamp, feature_schema_version, feature_payload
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
    `${fixtureSelect(mode)} WHERE fixture.id = $1::uuid`,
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
                artifact.fitted_parameters, artifact.fitting_configuration,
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
        [id, predictionRole],
      ),
      query<MarketRow>(
        `${MARKET_SELECT} WHERE market.fixture_id = $1::uuid
          ORDER BY COALESCE(market.provider_updated_at,market.retrieved_at) DESC,
                   market.observed_at DESC`,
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
         ORDER BY market, outcome, created_at DESC, id DESC`,
        [id, mode, predictionRole],
      ),
      query<DecisionRow>(`${DECISION_SELECT} WHERE decision.fixture_id = $1::uuid AND decision.mode = $2 ORDER BY decision.decided_at`, [id, mode]),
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
     ORDER BY cost.provider`,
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
     ) SELECT count(*) FILTER (WHERE model_artifact_id IS NOT NULL)::text AS active_count FROM latest`,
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

export const getSystemStatus = cache(async function getSystemStatus(): Promise<SystemStatus> {
  const [migration, fixture, historical, quote, providerUsage, coverage, universe, research, scheduler, storage, largestTables, champion, m10, m11, prospective, shadowRegistry, product] = await Promise.all([
    query<{ version: string }>("SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"),
    query<{ latest: Date | null }>("SELECT max(updated_at) AS latest FROM fixtures"),
    query<{ latest: Date | null }>(
      `SELECT max(observed_at) AS latest FROM (
         SELECT observed_at FROM fixture_results
         UNION ALL SELECT observed_at FROM fixture_ingestion_states
       ) AS historical_evidence`,
    ),
    query<{ latest: Date | null }>("SELECT max(observed_at) AS latest FROM market_quote_observations"),
    query<{ request_count: string; usage_units: string }>(
      `SELECT (SELECT count(*)::text FROM provider_requests) AS request_count,
              (SELECT COALESCE(sum(actual_units), 0)::text FROM usage_ledger) AS usage_units`,
    ),
    query<{
      competitions: string; teams: string; fixtures: string; upcoming: string;
      completed: string; feature_snapshots: string; feature_fixtures: string;
      shadow_predictions: string; wh_evidence: string; scheduler_runs: string;
      latest_acquisition_at: Date | null;
    }>(
      `SELECT
         (SELECT count(*)::text FROM competitions) AS competitions,
         (SELECT count(*)::text FROM teams) AS teams,
         (SELECT count(*)::text FROM fixtures) AS fixtures,
         (SELECT count(*)::text FROM fixtures WHERE fixture_status IN ('SCHEDULED','POSTPONED') AND kickoff_at >= CURRENT_TIMESTAMP) AS upcoming,
         (SELECT count(*)::text FROM fixtures WHERE fixture_status = 'COMPLETED') AS completed,
         (SELECT count(*)::text FROM feature_snapshots) AS feature_snapshots,
         (SELECT count(DISTINCT fixture_id)::text FROM feature_snapshots) AS feature_fixtures,
         (SELECT count(*)::text FROM prediction_snapshots WHERE registry_role = 'CHALLENGER') AS shadow_predictions,
         (SELECT count(*)::text FROM william_hill_evidence_observations) AS wh_evidence,
         (SELECT count(*)::text FROM prospective_scheduler_runs) AS scheduler_runs,
         (SELECT max(completed_at) FROM provider_requests) AS latest_acquisition_at`,
    ),
    query<{
      registry_version: string | null; countries: string; active_competitions: string;
      europe_t1: string; europe_t2: string; south_america_t1: string;
      special_targets: string; review_required: string; provider_unavailable: string;
      pending_associations: string; catalogue_pages_complete: string;
      catalogue_pages_pending: string; population_status: string;
      expected_fixtures: string | null; provider_known_fixtures: string;
      canonical_fixtures: string; persisted_fixtures: string; visible_fixtures: string;
      forecasts: string; team_specific: string; pooled: string;
      unavailable_forecasts: string; market_priced: string;
    }>(
      `WITH latest AS (
         SELECT registry_version FROM canonical_country_registry
         ORDER BY created_at DESC,registry_version DESC LIMIT 1
       ), active AS (
         SELECT registry.* FROM canonical_competition_registry registry,latest
         WHERE registry.registry_version=latest.registry_version
           AND registry.registry_status='ACTIVE' AND registry.product_enabled
       ), horizon AS (
         SELECT fixture.id FROM fixtures fixture
         JOIN competition_seasons season ON season.id=fixture.competition_season_id
         JOIN active ON active.competition_id=season.competition_id
         WHERE (fixture.kickoff_at AT TIME ZONE 'Europe/London')::date
               BETWEEN (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date
                   AND (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date+7
       ), matrix AS (
         SELECT horizon.id,prediction.id AS prediction_id,prediction.route_kind,
                EXISTS (SELECT 1 FROM market_snapshots market
                        WHERE market.fixture_id=horizon.id) AS market_priced
         FROM horizon
         LEFT JOIN LATERAL (
           SELECT value.id,artifact.fitting_configuration->>'route_kind' AS route_kind
           FROM prediction_snapshots value
           JOIN model_artifacts artifact ON artifact.id=value.model_artifact_id
           WHERE value.fixture_id=horizon.id AND value.registry_role='CHALLENGER'
           ORDER BY CASE WHEN artifact.fitting_configuration->>'route_kind'=
                              'DIXON_COLES_TEAM_SPECIFIC_STRICT' THEN 1 ELSE 0 END DESC,
                    value.prediction_timestamp DESC,value.created_at DESC,value.id DESC LIMIT 1
         ) prediction ON TRUE
       ), catalogue AS (
         SELECT count(*) FILTER (WHERE state='COMPLETE')::int AS complete_pages,
                COALESCE(max(ceil(total_count::numeric/100)),0)::int AS required_pages
         FROM provider_catalogue_pages WHERE provider='highlightly' AND season=2026
       ), population AS (
         SELECT count(*) FILTER (WHERE state='COMPLETE')::int AS complete_dates,
                bool_or(state='BLOCKED_DEVELOPMENT_QUOTA') AS quota_blocked
         FROM fixture_discovery_checkpoints,latest
         WHERE fixture_discovery_checkpoints.registry_version=latest.registry_version
           AND discovery_date BETWEEN (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date
                                  AND (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date+7
       ) SELECT
         (SELECT registry_version FROM latest) AS registry_version,
         (SELECT count(*)::text FROM canonical_country_registry country,latest
          WHERE country.registry_version=latest.registry_version) AS countries,
         (SELECT count(*)::text FROM active) AS active_competitions,
         (SELECT count(*)::text FROM active WHERE confederation='UEFA' AND tier=1) AS europe_t1,
         (SELECT count(*)::text FROM active WHERE confederation='UEFA' AND tier=2) AS europe_t2,
         (SELECT count(*)::text FROM active WHERE confederation='CONMEBOL' AND tier=1) AS south_america_t1,
         (SELECT count(*)::text FROM active WHERE canonical_name IN
           ('MLS','J1 League','K League 1','Chinese Super League')) AS special_targets,
         (SELECT count(*)::text FROM canonical_competition_registry registry,latest
          WHERE registry.registry_version=latest.registry_version
            AND registry.registry_status='REVIEW_REQUIRED') AS review_required,
         (SELECT count(*)::text FROM canonical_country_registry country,latest
          WHERE country.registry_version=latest.registry_version
            AND country.tier_one_status='PROVIDER_UNAVAILABLE') AS provider_unavailable,
         (SELECT count(*)::text FROM canonical_country_registry country,latest
          WHERE country.registry_version=latest.registry_version
            AND country.tier_one_status='CATALOGUE_EVIDENCE_PENDING') AS pending_associations,
         (SELECT complete_pages::text FROM catalogue) AS catalogue_pages_complete,
         (SELECT greatest(required_pages-complete_pages,0)::text FROM catalogue)
           AS catalogue_pages_pending,
         CASE
           WHEN EXISTS (SELECT 1 FROM provider_catalogue_checkpoints
                        WHERE state='DEFERRED_BY_DEVELOPMENT_QUOTA')
             OR COALESCE((SELECT quota_blocked FROM population),FALSE)
             THEN 'BLOCKED_DEVELOPMENT_QUOTA'
           WHEN (SELECT required_pages=complete_pages AND required_pages>0 FROM catalogue)
             AND (SELECT complete_dates=8 FROM population) THEN 'COMPLETE'
           ELSE 'PARTIAL_RESUMABLE'
         END AS population_status,
         CASE WHEN (SELECT required_pages=complete_pages AND required_pages>0 FROM catalogue)
                    AND (SELECT complete_dates=8 FROM population)
              THEN (SELECT count(*)::text FROM horizon) ELSE NULL END AS expected_fixtures,
         (SELECT count(*)::text FROM horizon) AS provider_known_fixtures,
         (SELECT count(*)::text FROM horizon) AS canonical_fixtures,
         (SELECT count(*)::text FROM horizon) AS persisted_fixtures,
         (SELECT count(*)::text FROM horizon) AS visible_fixtures,
         count(prediction_id)::text AS forecasts,
         count(*) FILTER (WHERE route_kind='DIXON_COLES_TEAM_SPECIFIC_STRICT')::text AS team_specific,
         count(*) FILTER (WHERE prediction_id IS NOT NULL
                            AND route_kind IS DISTINCT FROM 'DIXON_COLES_TEAM_SPECIFIC_STRICT')::text AS pooled,
         count(*) FILTER (WHERE prediction_id IS NULL)::text AS unavailable_forecasts,
         count(*) FILTER (WHERE market_priced)::text AS market_priced
       FROM matrix`,
    ),
    query<{ samples: string; eligible: string; excluded: string; exclusion_counts: Record<string, number> }>(
      `WITH targets AS (
         SELECT fixture.id, fixture.kickoff_at
         FROM fixtures fixture
         JOIN competition_seasons season ON season.id = fixture.competition_season_id
         JOIN competitions competition ON competition.id = season.competition_id
         JOIN fixture_current_results result ON result.fixture_id = fixture.id AND result.result_finality = 'FINAL'
         WHERE fixture.fixture_status = 'COMPLETED' AND competition.is_official
       ), snapshots AS (
         SELECT target.id, feature.feature_payload
         FROM targets target LEFT JOIN LATERAL (
           SELECT * FROM feature_snapshots feature WHERE feature.fixture_id = target.id
             AND feature.prediction_timestamp = target.kickoff_at - INTERVAL '1 minute'
             AND feature.prediction_stage = 'EARLY'
             AND feature.feature_schema_version = 'features-v1.1.0'
             AND feature.data_contract_version = 'data-v1.1.0-historical-availability'
           ORDER BY feature.created_at DESC LIMIT 1
         ) feature ON TRUE
       ), classified AS (
         SELECT CASE
           WHEN feature_payload IS NULL THEN 'FEATURE_SNAPSHOT_UNAVAILABLE'
           WHEN feature_payload->'competition'->'competition.goal_rate_home'->>'value' IS NULL
             OR feature_payload->'competition'->'competition.goal_rate_away'->>'value' IS NULL
             OR feature_payload->'competition'->'competition.home_advantage_log'->>'value' IS NULL THEN 'COMPETITION_PRIOR_UNAVAILABLE'
           WHEN feature_payload->'home'->'team.attack_state'->>'value' IS NULL
             OR feature_payload->'home'->'team.defence_state'->>'value' IS NULL
             OR feature_payload->'away'->'team.attack_state'->>'value' IS NULL
             OR feature_payload->'away'->'team.defence_state'->>'value' IS NULL THEN 'TEAM_HISTORY_UNAVAILABLE'
           ELSE 'ELIGIBLE' END AS reason FROM snapshots
       ), grouped AS (SELECT reason, count(*)::int AS count FROM classified GROUP BY reason)
       SELECT (SELECT count(*)::text FROM classified) AS samples,
              (SELECT count(*) FILTER (WHERE reason = 'ELIGIBLE')::text FROM classified) AS eligible,
              (SELECT count(*) FILTER (WHERE reason <> 'ELIGIBLE')::text FROM classified) AS excluded,
              COALESCE((SELECT jsonb_object_agg(reason, count) FILTER (WHERE reason <> 'ELIGIBLE') FROM grouped), '{}'::jsonb) AS exclusion_counts`,
    ),
    query<{ last_run_at: Date | null; next_expected_run: Date | null }>(
      `SELECT max(started_at) AS last_run_at,
              CASE WHEN max(started_at) IS NULL THEN NULL
                   ELSE max(started_at) + INTERVAL '1 day' END AS next_expected_run
       FROM prospective_scheduler_runs`,
    ),
    query<{ bytes: string; measured_at: Date }>(
      "SELECT pg_database_size(current_database())::text AS bytes, CURRENT_TIMESTAMP AS measured_at",
    ),
    query<{ table_name: string; bytes: string }>(
      `SELECT relname AS table_name, pg_total_relation_size(relid)::text AS bytes
       FROM pg_catalog.pg_statio_user_tables
       ORDER BY pg_total_relation_size(relid) DESC, relname LIMIT 5`,
    ),
    getChampionStatus(),
    query<{
      player_impact_count: string;
      expected_xi_count: string;
      confirmed_xi_count: string;
      latest_xi_evidence_at: Date | null;
    }>(
      `SELECT
         (SELECT count(*)::text FROM player_impact_snapshots) AS player_impact_count,
         count(*)::text AS expected_xi_count,
         count(*) FILTER (WHERE confirmation_state = 'CONFIRMED')::text AS confirmed_xi_count,
         max(evidence_observed_at) AS latest_xi_evidence_at
       FROM expected_xi_snapshots`,
    ),
    query<{
      context_count: string;
      manager_count: string;
      weather_count: string;
      latest_context_evidence_at: Date | null;
    }>(
      `SELECT
         (SELECT count(*)::text FROM fixture_context_snapshots) AS context_count,
         (SELECT count(*)::text FROM manager_regime_observations) AS manager_count,
         (SELECT count(*)::text FROM fixture_weather_observations) AS weather_count,
         greatest(
           (SELECT max(observed_at) FROM fixture_context_observations),
           (SELECT max(observed_at) FROM manager_regime_observations),
           (SELECT max(observed_at) FROM fixture_weather_observations)
       ) AS latest_context_evidence_at`,
    ),
    getProspectivePerformance(),
    query<{
      shadow_count: string;
      active_artifact_id: string | null;
      active_artifact_version: string | null;
    }>(
      `SELECT
         count(*) FILTER (WHERE status = 'SHADOW_ELIGIBLE')::text AS shadow_count,
         (SELECT id::text FROM model_artifacts
          WHERE status = 'SHADOW_ELIGIBLE' AND prediction_stage = 'EARLY'
          ORDER BY created_at, id LIMIT 1) AS active_artifact_id,
         (SELECT model_specification_version FROM model_artifacts
          WHERE status = 'SHADOW_ELIGIBLE' AND prediction_stage = 'EARLY'
          ORDER BY created_at, id LIMIT 1) AS active_artifact_version
       FROM model_artifacts`,
    ),
    query<{
      status: string | null;
      ended_at: Date | null;
      next_scheduled_refresh: Date;
      live_upcoming: string;
      live_forecasts: string;
      live_synchronized_forecasts: string;
      live_team_specific: string;
      live_synchronized_wh: string;
      live_comparisons: string;
      live_decisions: string;
      feq_at_least_70: string;
      baq_sufficient: string;
      pass_data: string;
      pass_market: string;
      pass_no_edge: string;
      pass_uncertainty: string;
      watch: string;
      candidate: string;
      decision_ready: string;
      coverage_metrics: {
        registry_version?: string;
        covered_competitions?: number;
        persisted_upcoming_fixtures?: number;
        fixture_coverage?: { percent?: number };
        forecast_coverage?: { percent?: number };
        team_specific_coverage?: { percent?: number };
        wh_coverage?: { percent?: number };
        decision_coverage?: { percent?: number };
      } | null;
    }>(
      `WITH upcoming AS (
         SELECT fixture.id, fixture.kickoff_at
         FROM fixtures fixture
         JOIN competition_seasons season ON season.id=fixture.competition_season_id
         JOIN competitions competition ON competition.id=season.competition_id
         JOIN canonical_competition_registry registry
           ON registry.competition_id=competition.id
          AND registry.registry_version = (
            SELECT registry_version FROM canonical_country_registry
            ORDER BY created_at DESC, registry_version DESC LIMIT 1
          )
          AND registry.product_enabled AND registry.registry_status='ACTIVE'
         WHERE fixture.fixture_status IN ('SCHEDULED','POSTPONED')
           AND fixture.kickoff_at>CURRENT_TIMESTAMP
           AND fixture.kickoff_at<=CURRENT_TIMESTAMP+INTERVAL '7 days'
       ), matrix AS (
         SELECT upcoming.id, prediction.id AS prediction_id,
                prediction.route_kind, prediction.prediction_timestamp,
                NOT EXISTS (
                  SELECT 1 FROM market_snapshots newer
                  WHERE newer.fixture_id=upcoming.id AND newer.market='MATCH_RESULT_1X2'
                    AND ((newer.provider_updated_at IS NOT NULL
                          AND newer.provider_updated_at>prediction.prediction_timestamp)
                      OR newer.observed_at>prediction.prediction_timestamp
                      OR newer.retrieved_at>prediction.prediction_timestamp
                      OR newer.created_at>prediction.prediction_timestamp)
                ) AS synchronized_forecast,
                market.id AS market_id,
                EXISTS (
                  SELECT 1 FROM market_intelligence_snapshots intelligence
                  WHERE intelligence.fixture_id=upcoming.id
                    AND intelligence.prediction_snapshot_id=prediction.id
                    AND intelligence.market_snapshot_id=market.id
                    AND intelligence.comparison_scope='SHADOW'
                    AND intelligence.comparison_state='COMPARISON_AVAILABLE'
                ) AS compared
         FROM upcoming
         LEFT JOIN LATERAL (
           SELECT value.id,value.prediction_timestamp,
                  artifact.fitting_configuration->>'route_kind' AS route_kind
           FROM prediction_snapshots value
           JOIN model_artifacts artifact ON artifact.id=value.model_artifact_id
           WHERE value.fixture_id=upcoming.id AND value.registry_role='CHALLENGER'
           ORDER BY CASE WHEN artifact.fitting_configuration->>'route_kind'=
                              'DIXON_COLES_TEAM_SPECIFIC_STRICT' THEN 1 ELSE 0 END DESC,
                    value.prediction_timestamp DESC,value.created_at DESC,value.id DESC LIMIT 1
         ) prediction ON TRUE
         LEFT JOIN LATERAL (
           SELECT value.id FROM market_snapshots value
           WHERE value.fixture_id=upcoming.id AND value.market='MATCH_RESULT_1X2'
             AND prediction.id IS NOT NULL
             AND (value.provider_updated_at IS NULL
                  OR value.provider_updated_at<=prediction.prediction_timestamp)
             AND value.observed_at<=prediction.prediction_timestamp
             AND value.retrieved_at<=prediction.prediction_timestamp
             AND value.created_at<=prediction.prediction_timestamp
             AND value.evidence_state='WH_CONFIRMED'
             AND value.completion_state='COMPLETE'
             AND value.overround_state='NORMAL'
             AND value.evidence_quality_state IN ('SINGLE_SOURCE','CONSISTENT')
           ORDER BY COALESCE(value.provider_updated_at,value.retrieved_at) DESC,
                    value.observed_at DESC,value.created_at DESC,value.id DESC LIMIT 1
         ) market ON TRUE
       ), latest_decision AS (
         SELECT DISTINCT ON (decision.fixture_id,decision.market,decision.outcome)
                decision.fixture_id,decision.state,decision.feq,decision.baq
         FROM decision_snapshots decision
         JOIN matrix ON matrix.id=decision.fixture_id
         WHERE decision.mode='SHADOW'
           AND ((matrix.prediction_id IS NOT NULL
                 AND decision.prediction_snapshot_id=matrix.prediction_id)
             OR (matrix.prediction_id IS NULL AND decision.prediction_snapshot_id IS NULL))
         ORDER BY decision.fixture_id,decision.market,decision.outcome,
                  decision.decided_at DESC,decision.created_at DESC,decision.id DESC
       ), fixture_decision AS (
         SELECT fixture_id,max(feq) AS feq,max(baq) AS baq FROM latest_decision GROUP BY fixture_id
       ), live AS (
         SELECT count(*)::int AS upcoming,
                count(prediction_id)::int AS forecasts,
                count(*) FILTER (WHERE prediction_id IS NOT NULL AND synchronized_forecast)::int
                  AS synchronized_forecasts,
                count(*) FILTER (WHERE route_kind='DIXON_COLES_TEAM_SPECIFIC_STRICT')::int
                  AS team_specific,
                count(*) FILTER (WHERE market_id IS NOT NULL AND fixture_decision.baq>=70)::int
                  AS synchronized_wh,
                count(*) FILTER (WHERE compared)::int AS comparisons,
                count(fixture_decision.fixture_id)::int AS decisions,
                count(*) FILTER (WHERE fixture_decision.feq>=70)::int AS feq_at_least_70,
                count(*) FILTER (WHERE fixture_decision.baq>=70)::int AS baq_sufficient
         FROM matrix LEFT JOIN fixture_decision ON fixture_decision.fixture_id=matrix.id
       ), decision_state AS (
         SELECT count(*) FILTER (WHERE state='PASS_DATA')::int AS pass_data,
                count(*) FILTER (WHERE state='PASS_MARKET')::int AS pass_market,
                count(*) FILTER (WHERE state='PASS_NO_EDGE')::int AS pass_no_edge,
                count(*) FILTER (WHERE state='PASS_UNCERTAINTY')::int AS pass_uncertainty,
                count(*) FILTER (WHERE state='WATCH')::int AS watch,
                count(*) FILTER (WHERE state='CANDIDATE')::int AS candidate,
                count(*) FILTER (WHERE state='ACTIONABLE')::int AS decision_ready
         FROM latest_decision
       )
       SELECT latest.status, latest.ended_at, latest.coverage_metrics,
              live.upcoming::text AS live_upcoming,
              live.forecasts::text AS live_forecasts,
              live.synchronized_forecasts::text AS live_synchronized_forecasts,
              live.team_specific::text AS live_team_specific,
              live.synchronized_wh::text AS live_synchronized_wh,
              live.comparisons::text AS live_comparisons,
              live.decisions::text AS live_decisions,
              live.feq_at_least_70::text AS feq_at_least_70,
              live.baq_sufficient::text AS baq_sufficient,
              decision_state.pass_data::text AS pass_data,
              decision_state.pass_market::text AS pass_market,
              decision_state.pass_no_edge::text AS pass_no_edge,
              decision_state.pass_uncertainty::text AS pass_uncertainty,
              decision_state.watch::text AS watch,
              decision_state.candidate::text AS candidate,
              decision_state.decision_ready::text AS decision_ready,
              CASE WHEN CURRENT_TIMESTAMP < date_trunc('day', CURRENT_TIMESTAMP) + INTERVAL '3 hours 17 minutes'
                   THEN date_trunc('day', CURRENT_TIMESTAMP) + INTERVAL '3 hours 17 minutes'
                   ELSE date_trunc('day', CURRENT_TIMESTAMP) + INTERVAL '1 day 3 hours 17 minutes'
              END AS next_scheduled_refresh
       FROM (SELECT status, ended_at, coverage_metrics FROM product_refresh_runs
             ORDER BY ended_at DESC LIMIT 1) latest
       CROSS JOIN live CROSS JOIN decision_state`,
    ),
  ]);
  const databaseState = [migration, fixture, historical, quote, providerUsage, coverage, universe, research, scheduler, storage, largestTables, champion, m10, m11, prospective, shadowRegistry, product].find(
    (item) => item.databaseState !== "CONNECTED",
  )?.databaseState ?? "CONNECTED";
  const storageBytes = Number(storage.data[0]?.bytes ?? 0);
  return {
    databaseState,
    latestMigration: migration.data[0]?.version ?? null,
    latestFixtureAt: fixture.data[0]?.latest ? iso(fixture.data[0].latest) : null,
    latestHistoricalEvidenceAt: historical.data[0]?.latest
      ? iso(historical.data[0].latest)
      : null,
    latestQuoteAt: quote.data[0]?.latest ? iso(quote.data[0].latest) : null,
    providerRequestCount: Number(providerUsage.data[0]?.request_count ?? 0),
    providerUsageUnits: Number(providerUsage.data[0]?.usage_units ?? 0),
    coverage: {
      competitions: Number(coverage.data[0]?.competitions ?? 0),
      teams: Number(coverage.data[0]?.teams ?? 0),
      fixtures: Number(coverage.data[0]?.fixtures ?? 0),
      upcomingFixtures: Number(coverage.data[0]?.upcoming ?? 0),
      completedFixtures: Number(coverage.data[0]?.completed ?? 0),
      featureSnapshots: Number(coverage.data[0]?.feature_snapshots ?? 0),
      featureFixtures: Number(coverage.data[0]?.feature_fixtures ?? 0),
      shadowPredictions: Number(coverage.data[0]?.shadow_predictions ?? 0),
      williamHillEvidence: Number(coverage.data[0]?.wh_evidence ?? 0),
      schedulerRuns: Number(coverage.data[0]?.scheduler_runs ?? 0),
      latestAcquisitionAt: coverage.data[0]?.latest_acquisition_at ? iso(coverage.data[0].latest_acquisition_at) : null,
    },
    universe: {
      registryVersion: universe.data[0]?.registry_version ?? null,
      countries: Number(universe.data[0]?.countries ?? 0),
      activeCompetitions: Number(universe.data[0]?.active_competitions ?? 0),
      europeTierOne: Number(universe.data[0]?.europe_t1 ?? 0),
      europeTierTwo: Number(universe.data[0]?.europe_t2 ?? 0),
      southAmericaTierOne: Number(universe.data[0]?.south_america_t1 ?? 0),
      specialTargetsActive: Number(universe.data[0]?.special_targets ?? 0),
      reviewRequired: Number(universe.data[0]?.review_required ?? 0),
      providerUnavailableCountries: Number(universe.data[0]?.provider_unavailable ?? 0),
      pendingAssociations: Number(universe.data[0]?.pending_associations ?? 0),
      cataloguePagesComplete: Number(universe.data[0]?.catalogue_pages_complete ?? 0),
      cataloguePagesPending: Number(universe.data[0]?.catalogue_pages_pending ?? 0),
      populationStatus: universe.data[0]?.population_status ?? "PARTIAL_RESUMABLE",
      expectedFixtures: universe.data[0]?.expected_fixtures === null
        || universe.data[0]?.expected_fixtures === undefined
        ? null : Number(universe.data[0].expected_fixtures),
      providerKnownFixtures: Number(universe.data[0]?.provider_known_fixtures ?? 0),
      canonicalFixtures: Number(universe.data[0]?.canonical_fixtures ?? 0),
      persistedFixtures: Number(universe.data[0]?.persisted_fixtures ?? 0),
      visibleFixtures: Number(universe.data[0]?.visible_fixtures ?? 0),
      forecasts: Number(universe.data[0]?.forecasts ?? 0),
      teamSpecific: Number(universe.data[0]?.team_specific ?? 0),
      pooled: Number(universe.data[0]?.pooled ?? 0),
      unavailableForecasts: Number(universe.data[0]?.unavailable_forecasts ?? 0),
      marketPriced: Number(universe.data[0]?.market_priced ?? 0),
    },
    product: (() => {
      const row = product.data[0];
      const metrics = row?.coverage_metrics;
      const liveUpcoming = Number(row?.live_upcoming ?? 0);
      const liveForecasts = Number(row?.live_forecasts ?? 0);
      const liveSynchronizedForecasts = Number(row?.live_synchronized_forecasts ?? 0);
      const liveTeamSpecific = Number(row?.live_team_specific ?? 0);
      const liveSynchronizedWh = Number(row?.live_synchronized_wh ?? 0);
      const liveComparisons = Number(row?.live_comparisons ?? 0);
      const liveDecisions = Number(row?.live_decisions ?? 0);
      return {
        status: metrics?.registry_version === universe.data[0]?.registry_version
          ? row?.status ?? "NOT_RUN"
          : "REGISTRY_POPULATION_PENDING",
        coveredCompetitions: Number(universe.data[0]?.active_competitions ?? 0),
        upcomingFixtures: liveUpcoming,
        fixtureCoveragePercent: metrics?.registry_version === universe.data[0]?.registry_version
          ? Number(metrics?.fixture_coverage?.percent ?? 0)
          : 0,
        forecastCoveragePercent: liveUpcoming > 0 ? 100 * liveForecasts / liveUpcoming : 0,
        synchronizedForecastCoveragePercent: liveUpcoming > 0 ? 100 * liveSynchronizedForecasts / liveUpcoming : 0,
        teamSpecificCoveragePercent: liveUpcoming > 0 ? 100 * liveTeamSpecific / liveUpcoming : 0,
        whCoveragePercent: Number(metrics?.wh_coverage?.percent ?? 0),
        synchronizedWhCoveragePercent: liveUpcoming > 0 ? 100 * liveSynchronizedWh / liveUpcoming : 0,
        comparisonCoveragePercent: liveUpcoming > 0 ? 100 * liveComparisons / liveUpcoming : 0,
        decisionCoveragePercent: liveUpcoming > 0 ? 100 * liveDecisions / liveUpcoming : 0,
        feqAtLeast70: Number(row?.feq_at_least_70 ?? 0),
        baqSufficient: Number(row?.baq_sufficient ?? 0),
        decisionStates: {
          passData: Number(row?.pass_data ?? 0),
          passMarket: Number(row?.pass_market ?? 0),
          passNoEdge: Number(row?.pass_no_edge ?? 0),
          passUncertainty: Number(row?.pass_uncertainty ?? 0),
          watch: Number(row?.watch ?? 0),
          candidate: Number(row?.candidate ?? 0),
        },
        decisionReady: Number(row?.decision_ready ?? 0),
        latestRefreshAt: row?.ended_at ? iso(row.ended_at) : null,
        nextScheduledRefresh: row?.next_scheduled_refresh ? iso(row.next_scheduled_refresh) : null,
      };
    })(),
    research: (() => {
      const row = research.data[0];
      const eligibleSamples = Number(row?.eligible ?? 0);
      return {
        samples: Number(row?.samples ?? 0), eligibleSamples, excludedSamples: Number(row?.excluded ?? 0),
        requiredThreshold: 120, gapRemaining: Math.max(0, 120 - eligibleSamples),
        temporalPolicyVersion: "historical-availability-v1.0.0",
        state: eligibleSamples >= 120 ? "READY_FOR_MODEL_RESEARCH_RERUN" : "INSUFFICIENT_REAL_HISTORY_FOR_MODEL_SELECTION",
        exclusions: Object.entries(row?.exclusion_counts ?? {}).map(([reason, count]) => ({ reason, count: Number(count) })).sort((a, b) => b.count - a.count || a.reason.localeCompare(b.reason)),
      };
    })(),
    storage: {
      bytes: storageBytes,
      budgetBytes: 500_000_000,
      usedPercent: storageBytes ? (storageBytes / 500_000_000) * 100 : 0,
      measuredAt: storage.data[0]?.measured_at ? iso(storage.data[0].measured_at) : null,
      largestTables: largestTables.data.map((row) => ({
        table: row.table_name,
        bytes: Number(row.bytes),
      })),
    },
    champion: champion.data,
    m10: {
      playerImpactSnapshots: Number(m10.data[0]?.player_impact_count ?? 0),
      expectedXiSnapshots: Number(m10.data[0]?.expected_xi_count ?? 0),
      confirmedXiSnapshots: Number(m10.data[0]?.confirmed_xi_count ?? 0),
      latestXiEvidenceAt: m10.data[0]?.latest_xi_evidence_at
        ? iso(m10.data[0].latest_xi_evidence_at)
        : null,
    },
    m11: {
      contextSchemaVersion: "context-snapshot-v1.0.0",
      contextSnapshots: Number(m11.data[0]?.context_count ?? 0),
      managerRegimeObservations: Number(m11.data[0]?.manager_count ?? 0),
      weatherObservations: Number(m11.data[0]?.weather_count ?? 0),
      latestContextEvidenceAt: m11.data[0]?.latest_context_evidence_at
        ? iso(m11.data[0].latest_context_evidence_at)
        : null,
    },
    prospective: {
      schedulerStatus: prospective.data && prospective.data.observations >= 0 ? "OBSERVABLE" : "UNAVAILABLE",
      lastRunAt: scheduler.data[0]?.last_run_at ? iso(scheduler.data[0].last_run_at) : null,
      nextExpectedRun: scheduler.data[0]?.next_expected_run ? iso(scheduler.data[0].next_expected_run) : null,
      shadowArtifactCount: Number(shadowRegistry.data[0]?.shadow_count ?? 0),
      activeShadowArtifactId: shadowRegistry.data[0]?.active_artifact_id ?? null,
      activeShadowArtifactVersion: shadowRegistry.data[0]?.active_artifact_version ?? null,
      observations: prospective.data?.observations ?? 0,
      validObservations: prospective.data?.validObservations ?? 0,
      evaluated: prospective.data?.evaluatedObservations ?? 0,
      latestEvaluatedAt: prospective.data?.recent[0]?.evaluatedAt ?? null,
    },
  };
});
