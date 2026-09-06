# M13.51 football scheduler

The product cron previously coupled all due discovery pages, team-history acquisition,
markets, feature generation and prospective capture. The whole-horizon maximum was
preflighted before any work: M13.50's 78-unit ceiling exceeded 70 spendable units.
Forecasts could therefore remain absent despite persisted due fixtures. A partial page
or timeout left no durable product run record because that record was written at the end.

The Sep 6 offset-200 provider response has no ingestion receipt. Its originating run and
termination cause cannot be recovered from the available production logs. A timeout is
plausible, not proven. Seven later dates were serialized behind that incomplete first
date. No successful automatic invocation was found since Sep 5; the observed 401s were
acceptance probes and must not be called scheduler authentication failures.

## Canonical path and scope

`/api/cron/football` and the three existing daily cron routes use one football-only
handler and `run_football_scheduler`. Existing daily schedules remain intact; results and
outcomes routes no longer run independent acquisition pipelines. Page views remain read-only.

Policy: `football-scheduler-v1.0.0`.

- One shared session advisory lock prevents overlapping canonical runs.
- A durable RUNNING row is created before work, then phase/checkpoint evidence is saved.
  A killed run remains distinguishable from no invocation. Failed runs preserve error type
  and SQLSTATE, never exception messages or credentials.
- P0: one near-term discovery page, resuming a durable offset.
- P1: at most eight due EARLY feature/B3 fixtures, independent of discovery completeness.
- P2: up to two existing lifecycle requests (including its existing exact-ID fallback).
- P3: one unpopulated next/far date page before extra pagination of populated dates.
- If the last run stopped in P0/P1, lifecycle leads the next run; features still precede
  further discovery. Provider errors stop subsequent provider work.
- Each page commits via the existing identity-safe discovery writer and ingestion receipt.
  An owned page lacking an ingestion receipt is replayed before network access.
- Per-run global network ceiling: four Highlightly calls. Each call checks the current
  UTC-day ledger against 100 minus the unchanged 20-unit reserve. No retries.
- 45-second application deadline, 5-second DB statement timeout, 1-second lock timeout,
  3-second provider connect / 7-second socket-read timeout. Work that cannot finish
  remains resumable; actual throughput must be measured, not inferred from ceilings.
- Application query accounting stops at 750,000 estimated bytes. The final bounded
  response can exceed that soft stop; bounded reader limits remain authoritative.
- No history/team acquisition, markets, research, refit or champion mutation.

## Feature evidence and identity

`operational-feature-read-v1.0.0` reuses M4 arithmetic and existing B3 inference.
It reads only the closed opponent dependency component plus the complete target
competition. All chronological Elo and process dependencies must close before inference.
Limits: 512 resolved results, 128 teams, 16 expansion rounds, 2,048 statistic rows.
Overflow is explicit and retried after six hours, never truncated into fabricated
history or relabelled as a usable feature. Tests compare feature values, missingness,
data class and FEQ with the canonical full replay on a disposable database.

Result conflicts, supersession, canonical model-availability cutoffs and schedule
visibility keep their existing semantics. Read provenance declares the bounded scope;
feature configuration, goal mathematics, calibration and the certified artifact remain
unchanged. No neutral-venue assumption is added.

Only artifact hash
`6a30f3881b638257b79874dfbca6b575fce87ae4cde7d43d93250b36bf4abf10`
is routed. Structurally unsupported fixtures still persist their legitimate feature
snapshot/readiness. Missing or oversized evidence remains explicit in attempt state.
Existing B3 predictions for the same immutable fixture kickoff are retained; repeated
runs do not create another logical EARLY forecast. A real reschedule changes the
attempt key without mutating historical evidence. Prediction, feature, readiness and
prospective observation writes are atomic. Market-freeze state is explicitly UNAVAILABLE
with reason MARKET_NOT_EVALUATED_FOOTBALL_ONLY; no market request is implied.

Migration `0022_m13_51_football_scheduler.sql` adds only run and retry-state tables and
one recent-run index. Existing migration checksums must remain unchanged. The route
fails closed before provider work when migration 0022 is not installed.

## Cadence and activation gate

Existing daily Vercel fallbacks give three ticks/day: at most six discovery page slots,
six lifecycle request slots and 24 feature slots. They cannot keep a representative busy
horizon current. The hourly GitHub workflow adds 24 ticks/day, conditionally offering
48 discovery slots, 48 lifecycle request slots and 192 feature slots; the shared daily
80-unit allowance is still the tighter network ceiling. Deadline/egress stops reduce
actual throughput. These are capacities, not promises that every slot executes.

The hourly workflow is disabled unless repository variable
`FOOTBALL_FREE_SCHEDULER_ENABLED=true` and secret `FOOTBALL_CRON_SECRET` are configured.
Verify included Actions minutes, remaining allowance and zero-paid-usage policy before
activation. The workflow performs one authenticated canonical route call, without retries,
and has a two-minute job timeout and a concurrency lock. 24 one-minute billed ticks/day
would consume roughly 720 minutes/30 days; two-minute ticks would consume 1,440, in addition
to existing CI. That budget is NOT qualified merely because a free allowance often exists.
No credential is placed in source or logs.

Current Vercel documentation allows 100 cron jobs/project on all plans, but Hobby jobs
remain daily with hourly timing precision. The old skill's two-job limit is outdated.
References: [usage and pricing](https://vercel.com/docs/cron-jobs/usage-and-pricing),
[100-job change](https://vercel.com/changelog/cron-jobs-now-support-100-per-project-on-every-plan).

`MANUAL_CANONICAL`, `VERCEL_CRON_CLAIMED`, and `GITHUB_SCHEDULE_CLAIMED` are deliberately
separate. A user agent/header is only a claim. Automatic proof requires correlation of
request/run ID and exact deployed SHA with Vercel execution logs or a GitHub Actions run
whose event is `schedule`. A manual dispatch must never count as automatic proof.

## Economics and acceptance

A baseline complete-checkpoint scenario gives about four date refreshes/day, at horizon
ages 7,4,1,0 with persisted TTLs: 4–12 discovery calls/day at 1–3 pages/date. A busy scenario
of 24–40 discovery pages plus 6–10 lifecycle pages uses 30–50 units/day, leaving 30–50
above reserve. Separate legacy outcomes acquisition is removed from these scheduled routes.
48 daily discovery slots can handle the representative 40-page scenario; three daily
fallbacks cannot. Initial missing-horizon catch-up is separate from steady-state demand.
No all-horizon completion in a single invocation is promised.

Compact page-read measurements from M13.50 remain 47,618 application bytes/root render
and 6,575/System render. At 100 root and 10 System reads/day this is 4.82755 MB/day,
0.144827 GB/30 days. Scheduler ceiling accounting is 27 ticks × 0.75 MB/day = 20.25 MB/day,
0.6075 GB/30 days before final-response overshoot/protocol overhead; this is a soft-budget
scenario, not measured billing. Combined baseline is approximately 0.752 GB/month before
overshoot, with no recurring hosted research. At ten times the user traffic, approximately
2.056 GB/month before overshoot. Real throughput and billing remain live acceptance gates.

Required live acceptance: source/remote/deployment equality; migration authority; fresh
quota; two bounded canonical runs; checkpoint advance beyond 200; a new horizon checkpoint;
due feature/B3 forecasts; reduced lifecycle backlog; browser provider delta zero. Then
correlate an actual scheduled invocation. Deployment or manual runs alone cannot earn
M13.51 PASS.
