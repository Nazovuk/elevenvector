# M9.6 Hosted Data Plane

Status: implementation and controlled production bootstrap

## Hosted PostgreSQL decision

ElevenVector uses the dedicated Neon project `elevenvector` as its replaceable,
Postgres-compatible hosted data plane. It is not a model dependency.

- Plan: Neon Free; expected monetary cost `£0.00`.
- Region: AWS Europe West 2 (London).
- Storage budget: 0.5 GB, treated as a hard operating limit.
- Compute budget shown by Neon: 100 CU-hours/month, autoscaling from 0.25 to 2 CU.
- Scale-to-zero: enabled by the Free plan.
- Network transfer shown by Neon: 5 GB.
- Neon Auth: disabled.
- Paid storage and automatic plan upgrades: not authorised.

The existing Supabase projects are outside ElevenVector scope and are not
modified, paused, archived, deleted, or used by this milestone.

## Connection architecture

The existing Neon account is connected to the Vercel project `elevenvector`
through the Neon/Vercel integration with access restricted to that Vercel
project. Vercel production receives:

- `DATABASE_URL`: pooled runtime connection for server-side Next.js reads;
- `DATABASE_URL_UNPOOLED`: direct connection for controlled migrations and
  operator-run bootstrap jobs.

Neither variable is public or client-prefixed. Values must never be printed,
committed, copied into chat, or exposed by the UI. `.env.local` remains the
existing ignored local provider configuration and is not overwritten by the
Vercel integration workflow.

The web DB adapter opens an explicit `BEGIN READ ONLY` transaction for every
query. The web tree has no provider adapter, HTTP acquisition route, mutation
endpoint, or provider refresh action. Rendering any page therefore consumes
zero provider requests and costs `£0.00`.

Local development and database tests continue to use Docker PostgreSQL at the
repository's explicit loopback URL. `make db-test` does not use Neon.

## Migration and production safety

The ordered migration runner remains authoritative. The current chain is:

1. `0001_m1_identity_persistence.sql`
2. `0002_m2_acquisition_cache.sql`
3. `0003_m3_historical_ingestion.sql`
4. `0004_m4_feature_snapshots.sql`
5. `0005_m7_model_registry.sql`
6. `0006_m8_market_intelligence.sql`
7. `0007_m9_decision_engine.sql`

Run hosted migration without writing a secret file:

```bash
npx vercel env run --environment=production -- \
  .venv/bin/python tools/db/migrate.py \
  --environment production \
  --database-url-env DATABASE_URL_UNPOOLED \
  --allow-production-migration
```

The runner rejects a hosted URL in `local`/`test`, a loopback URL in
`production`, and production migration without the explicit flag. Production
reset is unsupported. The reset guard accepts only a local PostgreSQL host and
rejects `production` unconditionally.

## Controlled bootstrap policy

The reusable command defaults to a network-free dry run:

```bash
npx vercel env run --environment=production -- \
  .venv/bin/python -m elevenvector_quantitative.bootstrap \
  --environment production --window-days 7 --dry-run
```

Live acquisition is impossible without the explicit `--live` flag. The dry run
reports target competitions, provider operations, request units, known quota,
reserve, cache reuse, expected canonical writes, and monetary cost before any
provider request.

The first bounded slice is deliberately small:

- current fixtures for today through seven days, filtered after acquisition to
  the exact approved Highlightly identities for Championship, 2. Bundesliga,
  Ligue 2, and K League 1;
- at most ten recent completed fixtures split across the empirically rich
  2. Bundesliga and broad Ligue 2 samples;
- completed result, lineup, team-statistics, and player-box completeness through
  M3, with durable completeness states preventing ordinary refetch;
- broad William Hill event discovery and at most three ten-event Odds-API.io
  moneyline batches;
- zero The Odds API binary-market requests in the first bootstrap because no
  production survivor/champion justifies scarce BTTS/O-U credits.

The initial cold plan ceiling is 40 Highlightly requests (eight date discovery,
two historical pages, and at most thirty completed-domain calls), four
Odds-API.io requests (one discovery plus at most three batches), and zero The
Odds API requests. Provider hard limits and reserves are applied before M2 can
use the transport:

| Provider | Design limit | Preserved reserve | Initial maximum |
|---|---:|---:|---:|
| Highlightly | 100/day | 20 | 40 |
| Odds-API.io | 500/day | 100 | 4 |
| The Odds API | 500/month | 250 | 0 |

Expected and permitted monetary cost is `£0.00`. Any non-zero monetary estimate
or reserve failure blocks live execution. Every live attempt is cache-first and
recorded through M2's request and usage ledgers. Provider-shaped payloads do not
write directly to web-facing canonical tables.

## Controlled production result

The 2026-08-12 bootstrap was executed once, only after the dry-run plan and the
complete network-free verification suite passed. The durable result is:

- all seven migrations from M1 through M9 applied, with no missing required
  tables;
- 22 canonical fixtures and 33 teams across three competitions;
- 10 completed fixture results and 10 research samples;
- all 10 result, team-statistics, and player-box domains complete; lineup data
  is complete for eight fixtures and explicitly partial for two;
- 40 successful Highlightly requests: 10 match discovery/history, 10 team
  statistics, 10 lineups, and 10 player box scores;
- one Odds-API.io William Hill discovery attempt, which failed safely and was
  recorded with zero usage units; no moneyline batch was attempted;
- zero The Odds API requests, zero William Hill observations or quotes, and no
  invented market evidence;
- 41 provider request records linked one-to-one to 41 usage records, with 40
  actual units and monetary cost `£0.00`;
- one production decision-run record plus three provider cost summaries, with
  no decision snapshot because no production model champion exists.

Quota headers were not observable, so no provider-reported before/after value
is claimed. The governed hard allowance accounting moved Highlightly from 100
to 60 units while preserving its 20-unit reserve. Odds-API.io recorded zero
actual units for the failed discovery; its 100-unit reserve remained protected.
The Odds API remained untouched with its full 250-unit reserve policy.

The resulting Neon database measured 12,279,808 bytes, or 2.4560% of the
500,000,000-byte operating budget. Research remains below the governed M6
threshold: 10 samples, zero currently eligible, 120 eligible required. This is
reported as `INSUFFICIENT_REAL_HISTORY_FOR_MODEL_SELECTION`; it does not trigger
model promotion or weaken the threshold.

Operators can obtain the same provider-free evidence without constructing a
new acquisition plan or calling a football provider:

```bash
npx vercel env run --environment=production -- \
  .venv/bin/python -m elevenvector_quantitative.bootstrap \
  --environment production --status-only
```

## Normalization and retention

The path is fixed:

`M2 acquisition -> M3/M8 normalizer -> identity reconciliation -> canonical PostgreSQL`

Completed evidence is append-only where required. Missing evidence remains
missing; unresolved/conflicted mappings do not attach to canonical entities.
The M3 `COMPLETE`, `PARTIAL`, `UNAVAILABLE`, and `NOT_REQUIRED` states are
durable skip facts. Expired `LOCAL_EPHEMERAL` provider cache rows are eligible
for deletion after normalized canonical evidence exists; redundant raw payloads
are not retained indefinitely.

## Storage observability

The System page reads `pg_database_size(current_database())`, displays the
percentage of the 500 MB budget in use, records the measurement timestamp as a
growth-trend hook, and lists the largest user tables. The bootstrap schema
status emits the same current-size and largest-table measurements. No storage
upgrade action exists.

Operators should investigate sustained growth before 70%, restrict optional raw
cache retention before 80%, and stop nonessential ingestion before 90%.

## Backup and restore

Use the unpooled production connection without displaying its value:

```bash
mkdir -p /private/tmp/elevenvector-backups
npx vercel env run --environment=production -- \
  sh -c 'exec pg_dump --format=custom --no-owner --no-acl \
  --file=/private/tmp/elevenvector-backups/elevenvector.dump \
  --dbname="$DATABASE_URL_UNPOOLED"'
```

Restore only into a new, explicitly selected non-production recovery database:

```bash
pg_restore --clean --if-exists --no-owner --no-acl \
  --dbname="$RECOVERY_DATABASE_URL" \
  /private/tmp/elevenvector-backups/elevenvector.dump
```

Dump files contain valuable production data and must never be committed. The
connection environment and any shell history containing credentials are also
sensitive. A production in-place destructive restore is not an approved M9.6
operation.

## Current limitations

- This milestone does not schedule cron jobs; refresh remains manual and
  controlled until M13 operational hardening.
- Ten completed fixtures cannot satisfy the M6 120-eligible-sample threshold by
  itself. Exact progress is reported after live bootstrap; champion promotion
  remains an M6/M7 governed action.
- William Hill BTTS and totals are intentionally not acquired globally.
- M10 now adds append-only player/XI tables via migration
  `0008_m10_player_xi_engine.sql`. It does not fabricate current XI data or
  alter the M9.6 provider bootstrap. M11 context, AI, paid data, automatic
  betting, staking, and authentication remain out of scope.
