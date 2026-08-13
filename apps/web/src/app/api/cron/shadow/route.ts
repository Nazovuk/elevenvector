import { createHash } from "node:crypto";
import { Pool } from "pg";

export const dynamic = "force-dynamic";
export const maxDuration = 10;

const policy = {
  version: "stage-scheduler-v1.0.0",
  earlyHours: 48,
  preXiHours: 2,
  confirmedXiEarliestHours: 2,
  finalMinutes: 30,
  safetyBufferMinutes: 10,
};

function hash(value: unknown): string {
  return createHash("sha256").update(JSON.stringify(value)).digest("hex");
}

export async function GET(request: Request) {
  const expected = process.env.CRON_SECRET?.trim();
  const authorization = request.headers.get("authorization");
  if (!expected || authorization !== `Bearer ${expected}`) {
    return new Response("Unauthorized", { status: 401 });
  }

  const databaseUrl = process.env.DATABASE_URL?.trim();
  if (!databaseUrl) {
    return Response.json({ status: "DATABASE_NOT_CONFIGURED", providerCalls: 0 }, { status: 503 });
  }

  const pool = new Pool({ connectionString: databaseUrl, max: 1, connectionTimeoutMillis: 4_000 });
  const client = await pool.connect();
  try {
    await client.query("BEGIN");
    await client.query("SET LOCAL statement_timeout = '5s'");
    const due = await client.query<{ count: string }>(
      `WITH due AS (
         SELECT id, kickoff_at, 'EARLY' AS stage FROM fixtures
         WHERE fixture_status IN ('SCHEDULED','POSTPONED')
           AND kickoff_at > CURRENT_TIMESTAMP
           AND kickoff_at <= CURRENT_TIMESTAMP + INTERVAL '48 hours'
           AND kickoff_at > CURRENT_TIMESTAMP + INTERVAL '10 minutes'
         UNION ALL
         SELECT id, kickoff_at, 'PRE_XI' FROM fixtures
         WHERE fixture_status IN ('SCHEDULED','POSTPONED')
           AND kickoff_at > CURRENT_TIMESTAMP + INTERVAL '10 minutes'
           AND kickoff_at <= CURRENT_TIMESTAMP + INTERVAL '2 hours'
         UNION ALL
         SELECT id, kickoff_at, 'FINAL_PRE_KICKOFF' FROM fixtures
         WHERE fixture_status IN ('SCHEDULED','POSTPONED')
           AND kickoff_at > CURRENT_TIMESTAMP + INTERVAL '10 minutes'
           AND kickoff_at <= CURRENT_TIMESTAMP + INTERVAL '30 minutes'
         UNION ALL
         SELECT fixture.id, fixture.kickoff_at, 'CONFIRMED_XI'
         FROM fixtures AS fixture
         WHERE fixture.fixture_status IN ('SCHEDULED','POSTPONED')
           AND fixture.kickoff_at > CURRENT_TIMESTAMP + INTERVAL '10 minutes'
           AND fixture.kickoff_at <= CURRENT_TIMESTAMP + INTERVAL '2 hours'
           AND EXISTS (
             SELECT 1 FROM expected_xi_snapshots AS xi
             WHERE xi.fixture_id = fixture.id
               AND xi.confirmation_state = 'CONFIRMED'
               AND xi.evidence_observed_at <= CURRENT_TIMESTAMP
           )
       ) SELECT count(*)::text AS count FROM due`,
    );
    const dueCount = Number(due.rows[0]?.count ?? 0);
    const now = new Date().toISOString();
    const content = { runKind: "DISPATCH", triggerSource: "VERCEL_CRON", scheduledAt: now, policy, dueCount };
    const status = dueCount ? "COMPLETED" : "NO_STAGE_DUE";
    const run = await client.query<{ id: string }>(
      `INSERT INTO prospective_scheduler_runs
       (run_kind, trigger_source, scheduled_at, started_at, ended_at, status,
        plan_version, stage_policy, fixtures_considered, fixtures_eligible,
        snapshots_created, snapshots_skipped, acquisition_requests, cache_hits,
        failures, monetary_cost_gbp, warnings, content_hash)
       VALUES ('DISPATCH','VERCEL_CRON',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP,
               CURRENT_TIMESTAMP,$1,$2,$3,$4,$4,0,$4,0,0,0,0,'[]'::jsonb,$5)
       RETURNING id`,
      [status, policy.version, policy, dueCount, hash(content)],
    );
    await client.query("COMMIT");
    return Response.json({ status, runId: run.rows[0]?.id, dueStages: dueCount, providerCalls: 0, monetaryCostGbp: 0 });
  } catch {
    await client.query("ROLLBACK").catch(() => undefined);
    return Response.json({ status: "FAILED", providerCalls: 0, monetaryCostGbp: 0 }, { status: 500 });
  } finally {
    client.release();
    await pool.end();
  }
}
