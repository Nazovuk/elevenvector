# M13.38 — Global gap taxonomy and product reads

Evidence date: 2026-09-05; canonical checkout Developer/elevenvector.
Initial HEAD/origin/remote: `5341bc2d80daf9b34f09608c6b85ca9f68916a77`.
Primary universe: all 64 governed fixtures, Sep 5–12. No diagnostic subset drove implementation or ranking.

## Read contracts

All web SQL runs in a read-only transaction with a five-second statement timeout.
Production is a persistence plane. The web application has no football-provider transport.

| Path / function | Before | After / contract |
|---|---|---|
| Root layout / getSystemStatus | **P0**: historical results high-water scans, all-table evidence counts, provider ledger totals, historical feature/M6 cohort reconstruction and prospective evaluations on every render | **P2**: getProductShellStatus, one `SELECT 1` row, request memoized, no historical dependency |
| System / getSystemStatus, getProspectivePerformance | **P0**: repeated broad historical/research scans | **P2**: one schema/storage metadata row, registry status, one compact current-horizon aggregate; historical report explicitly unavailable |
| Performance and Cost inherited System/prospective calls | **P0**: full evaluation and attribution aggregation during rendering | **P2**: current coverage or latest persisted daily cost summary (20 provider rows); unloaded historical reports shown as unavailable, never zero |
| Today / All matches / getDailyFixtures | **P1**: date-scoped result without positive row bound; generic missing-feature CASE; unnecessary artifact compatibility scan | **P2**: date or explicit eight-day horizon, 1,001-row overflow sentinel, at most 1,000 visible rows; overflow returns explicit unavailable state, never silent truncation. One latest prediction, feature metadata, compact readiness and candidate route per fixture; no historical features or full artifact payload |
| Opportunities / getTopSelections | **P1**: wildcard CTE projections and unbounded future date when no date selected | **P2**: explicit columns, current horizon or selected dates, five ranked persisted selections; original ranking/mode semantics retained |
| Coverage / getProductCoverage | **P1**: wildcard fixture CTE and separate collapsed reason CASE | **P2**: bounded 1,001-row current-horizon CTE, scalar counts; same SQL classifier and readiness joins as cards/drawer; explicit overflow failure |
| Drawer / getFixtureDetail | **P1**: full fitted team vectors/configuration and feature payload; unbounded per-fixture markets/decisions | **P2**: one fixture/prediction, only its competition intercept/advantage and two teams' effects; four schedule fields per side; market/intelligence/decision bounds 100 each, latest XI two teams; recent form and H2H five rows, upcoming schedule three rows per team |
| Market monitor | **P1**: global wildcard/latest comparison reads | **P2**: explicit projected columns, recent/current fixture dates, 100 markets and 300 comparisons; no provider fetch |

Purpose and frequency: board reads once per requested day/horizon; detail reads once per opened fixture; metadata once per React request. Exact projection SQL is in `apps/web/src/lib/db.ts`. No `SELECT *` remains there. The role-specific prediction selection order and probabilities are unchanged.

## Canonical precedence: forecast-readiness-v1.0.0

An existing selected forecast wins and has no unavailable reason. Production retains its explicit champion gate. For a genuinely unavailable Shadow forecast, the database function `forecast_blocker_v1` is the only analytical precedence authority:

1. Closed pre-kickoff safety window / non-scheduled fixture.
2. No current materialized feature assessment (`FEATURE_SNAPSHOT_UNAVAILABLE` literally means assessment absent).
3. Proven zero admissible owned history: both teams, home, away.
4. Unknown history counts (never converted into zero).
5. Missing attack/defence features despite nonzero history: `TEAM_HISTORY_INSUFFICIENT`.
6. Other `MODEL_DEGRADED` state; missing competition priors.
7. No compatible eligible artifact.
8. Explicit finite-support competition exclusion.
9. Competition outside fitted scope; either team outside exact competition membership.
10. Otherwise `FORECAST_NOT_CAPTURED`.

Finite-support exclusion must precede generic competition-scope rejection, otherwise it can never be displayed. Primary history reasons can coexist with secondary scope exclusions; the matrix preserves both. Membership is exact canonical UUID membership within the competition, never name-based or global-team substitution. Applicable eligible team-specific artifacts are ranked by exact pair membership before recency, so a newer incompatible route cannot hide an older valid route.

## Materialization and freshness

Migration 0018 adds append-only `fixture_feature_readiness`. Its payload is limited to canonical identity, kickoff, feature cutoff/hash, optional immutable local source snapshot hash, data class, both admissible history counts and readiness booleans. It does not contain probabilities, fitted effects or research rows.

`FeatureEngine.persist` writes compact evidence in the same transaction. Product routing also persists compact evidence immediately after feature construction, including incompatible/unavailable fixtures **before** artifact selection can return early. No provider calls, M6 or inference are needed to write these facts.

The initial 64 rows were derived from hash-verified owned M13.36 feature snapshots and checked against the current 64 canonical identities before writing. Original evidence cutoffs are retained; creation time is actual database time. No prediction, feature snapshot or artifact was overwritten. Future-dated assessments are not materialized. The UI rejects identity/kickoff mismatches and an assessment superseded by a newer feature cutoff. Artifact membership is projected from current eligible registry metadata on each bounded read; it cannot be pinned to an obsolete artifact by the local materialization.

## Global matrix and recovery ceilings

See `M13_38_GLOBAL_GAP_MATRIX.csv` for all 64 fixtures, identities, cutoffs, feature/history states, exact scope flags and primary reasons.

| Primary blocker | Fixtures | Unique participating teams | Competitions |
|---|---:|---:|---:|
| TEAM_HISTORY_UNAVAILABLE_BOTH | 14 | 28 | 9 |
| TEAM_HISTORY_UNAVAILABLE_HOME | 4 | 8 | 4 |
| TEAM_HISTORY_UNAVAILABLE_AWAY | 8 | 16 | 7 |
| TEAM_HISTORY_INSUFFICIENT | 3 | 6 | 3 |
| ARTIFACT_TEAM_SCOPE_INCOMPATIBLE | 5 | 10 | 4 |
| Other primary reasons | 0 | 0 | 0 |

Thirty forecasts, all team-specific, remain unchanged. All 34 were previously mislabeled `FEATURE_SNAPSHOT_UNAVAILABLE`. Labels are “History unavailable · Both/Home/Away team(s)”, “History insufficient”, and “Model scope unavailable”. No Production champion or current decision was introduced.

Owned immediate recovery = **0**. The 125 retained-page plans remain suppressed: 33 already canonical, 90 without completed history, one excluded identity, one prior attempt without retained response. The last category is unknown, not a fabricated zero-row response. Unsupported penalty results and the Grotta–ÍR identity mismatch remain excluded.

`REFIT_ONLY_RECOVERY_CEILING = 0`. The certified artifact already contains the exact membership union of all 1,862 finite-admissible owned fit rows. The five ready-feature scope gaps have **zero owned result rows in their exact current competition**: Wisla Krakow/Ekstraklasa, Racing Santander/La Liga, Hull City/Premier League, Le Mans/Ligue 1, Deportivo La Coruña/La Liga. Their history in other competitions cannot create current-competition fitted membership. No refit was run.

All **34** remaining fixtures require new admissible history for recovery; some will additionally require a governed refit. There are zero primary or secondary finite-support exclusions in this current gap set and zero unresolved analytical classifications. Request yield remains unresolved.

Conditional global package exposure, highest first:

- Eredivisie and Primeira Liga: up to 4 fixtures each.
- Jupiler Pro League and Norwegian First Division: up to 3 each.
- Bulgarian First League, La Liga, Segunda Division and Superettan: up to 2 each.
- Allsvenskan, Bundesliga, Challenger Pro League, Danish Superliga, Ekstraklasa, Liga Profesional Argentina, Ligue 1, Premier League, Scottish Championship, Serie B, Super Lig and Urvalsdeild: up to 1 each.

These are **conditional upper bounds**, not predicted successful acquisitions. No unseen offset/date/season has a qualified completed-result yield or a known request denominator; gain/request is therefore **unavailable**, with guaranteed gain zero. Repeating known future-only pages is forbidden. Full package details are retained in the local recovery evidence.

A read-model repair explains 34 gaps but creates zero forecasts. Owned replay and a refit alone both have zero proven gain. Acquisition is not yet legitimate. The next systemic move, recommended **M13.39**, is qualification of an exact shared completed-history package against the largest global exposure, using retained or independently supplied page/membership proof. Do not acquire or refit automatically.

## Verification and operational evidence

Local evidence directory: `data/recovery/m13_38/` (ignored, never a product runtime dependency). It contains current authority, immutable manifest hashes, byte ledgers, exact web-query proof, 64-card browser DOM, both drawer states, System and Opportunities captures, provider deltas and final closure.

Executable gates: required focused Make targets and full verify; typecheck/build; all 18 migrations on fresh disposable PostgreSQL 17; SQL precedence cases and transaction/idempotency/immutability tests; agent-browser single session against the production build with read-only Neon evidence. The browser sees 64 cards, 30 forecasts and 34 correctly labeled unavailable cards. Historical performance reports now require a separately governed materialized report; the page makes no invented cumulative metrics.

Qualification results: **305 non-database tests passed; 51 fresh PostgreSQL tests passed**. Required feature/model/registry/shadow targets, typecheck, production build and diff check passed. A single agent-browser session used the final local production build against read-only production Neon, verified 64/30/34, both drawer states (including model parity), Opportunities and System; console/browser errors and provider request deltas were zero. This browser proof is for the tested local build, not a claim of public-host deployment verification.

Estimated application request/response transfer, including additive migration and 64 compact writes, exact web queries, all instrumented browser SQL and post-browser provider delta checks: **832,322 bytes (0.832322 MB)**. TLS framing is not measured; preferred <1 MB and hard <2 MB application estimates both pass. Football provider requests, market requests, M6 runs, model refits, promotions and monetary cost are all zero.
