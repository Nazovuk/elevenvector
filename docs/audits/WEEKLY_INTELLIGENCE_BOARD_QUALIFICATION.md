# Weekly Intelligence Board — local delivery qualification

WEEKLY_INTELLIGENCE_BOARD = PASS

Qualified 2026-11-03. Production activation required: **YES**. No push or deployment.

## Authority and preservation

- Starting HEAD: `26f4b48ede68e22782b6dff6394045bba92302c3`.
- Local origin/main, direct remote main and canonical Production:
  `e4674f983d93a2e6edd59cf8c2ecdf17d0941270`.
- Canonical alias: `elevenvector.vercel.app`; deployment
  `dpl_FE26kCQ5h8Vjg1yas59DVUTECh6N`, READY, verified with authenticated Vercel metadata.
- Tracked worktree was clean. The qualified local authority commit remains the
  unchanged ancestor. No recovery, authority, scheduler, model or acquisition source changed.
- Existing unrelated untracked files were left unstaged and unchanged.

## Delivered behavior

- `/weekly`, dedicated primary **Weekly** entry, seven London Monday–Sunday dated
  groups with local kickoff, competition, teams, persisted counts and existing
  `/matches/<fixture-id>?mode=SHADOW` navigation.
- Database clock chooses the current week. London boundaries use timezone-aware
  SQL; summer/DST weeks retain eight physical UTC provider partitions when needed.
- Existing bulletin status remains visible as stored COMPLETE/PARTIAL. Operational
  ACQUIRING requires a current RUNNING near phase within its 45-second bound;
  BLOCKED requires the current partition's retained-evidence quarantine or a
  current-week persisted blocked acquisition receipt. PARTIAL is the fallback.
- Acquired London-date coverage, pending UTC partitions and last acquisition are
  independent of fixture counts. Unacquired weekend dates are explicitly unknown;
  counts are provisional. No completion estimate or additional acquisition job.
- Fixture, feature, Shadow, 1X2 market, assessed decision and complete aligned
  intelligence are independent evidence indicators.
- H/D/A, B3 hash/ID attribution, RAW/calibrated source and forecast time come from
  persisted predictions. No prediction, odds or quality score is manufactured.
- William Hill 1X2 states distinguish NOT_ATTEMPTED, NOT_YET_ASSESSED, NO_QUOTE,
  RETRYABLE_FAILURE, TERMINAL_FAILURE, MATCHING_FAILED, STALE and AVAILABLE.
  Legacy attempt markers do not become invented NO_QUOTE outcomes. Source,
  provider event, observation/retrieval times, last attempt and retry-after remain visible.
- FEQ/BAQ use persisted compatible decision assessments. Missing scalar scores stay
  unavailable. The 70/70 floor is displayed only for the known provisional policy
  version; unknown versions remain unassessed/unknown. Scores do not imply actionability.
- Complete intelligence requires a feature, forecast, fresh/aging complete 1X2
  snapshot, aligned prediction/market intelligence and the matching assessed decision.
- Existing champion registry supplies Production model status. B3 stays Shadow-only.
  PASS_DATA/PASS_MARKET are labelled abstentions.
- Artifact team/competition scope, artifact scope and prediction incompatibility
  labels are distinct from insufficient history. Canonical reason codes remain visible.
- Today's empty-market banner is conditional on actual persisted price presence.

## Read contract and real evidence

Weekly content uses three constant bounded server reads: current-week bulletin
metadata, at most 1001 fixture projections (1000 display ceiling plus overflow
sentinel), and the existing champion registry read. The existing shell status read is unchanged.
All use the existing database-
enforced READ ONLY adapter, five-second statement timeout and server-only access.
No per-card database round trip, provider call, new inventory, migration or write.
Overflow/unavailable evidence renders an error state rather than partial success.

Two authenticated Neon Production SELECT operations qualified the real projections:
project `frosty-meadow-86426142`, production branch `br-late-field-za45nub7`, `neondb`.
The first combined the actual weekly SQL and capped fixture projection (about 1s).
The second used the existing match-detail projection for one current-week fixture's
persisted prediction and only its two teams' model drivers (441ms). No provider
bodies, credentials, historical recovery capture or unrelated records were exported.

At **2026-11-03T10:22:32.706466Z**, London week **November 2–8**:

| Fixture-level evidence | Count |
|---|---:|
| Governed fixtures, provisional | 115 |
| Feature present | 22 |
| Persisted Shadow forecast | 8 |
| William Hill 1X2 snapshot | 0 |
| Compatible assessed decision | 75 |
| Complete aligned intelligence | 0 |

The 75 decisions were PASS_DATA. Acquired dates: November 2–6; November 7–8
pending. Last successful acquisition: 2026-11-03T09:23:29.844448Z. These are
capture-time values; the deployed route will read current persisted evidence.

Local browser qualification replayed these exact bounded projections in a process-
local test adapter, with all remaining reads directed at disposable PostgreSQL 17.
The adapter is outside the repository; no replay switch was added to the application.
The existing match detail used genuine Preston–Sheffield United prediction
`fde6c11d-3f2c-519f-81a1-de26f98fd8e4`: 41.7/22.3/36.1%, deterministic Why
**Model parity verified**. Ancillary history was outside the local capture and remained
unavailable. An ephemeral in-memory local auth secret satisfied the existing local
match-detail prerequisite; no Production credential or secret changed.

Private qualification projection fingerprints (not product inputs or committed payloads):

- Weekly projection SHA256: `a58be2e3a3b158eeb13d58b04198abe07341bf102da23d523c0b1539148b47b0`.
- Single-fixture detail SHA256: `c95fa08920dd8addff9c9089b6a1f44276f280dfe1e7a5d596652750c5b31af1`.
- Local evidence directory: `/private/tmp/ev-weekly-board`; JSON files mode 0600.
  Routine tests do not depend on these temporary captures.

## Qualification results

- `make weekly-test`: **19 passed**, readiness/calendar/market-state and rendered UI tests.
- `EV_WEEKLY_TEST_DATABASE_URL=<disposable-local-url> make weekly-db-test`:
  **7 passed** on clean migrated PostgreSQL **17.11**. Local-only guard; seeded
  changes roll back. London midnight, BST/GMT/DST, seven vs eight provider dates,
  partial weekends, COMPLETE, active/stale acquisition and blocked receipts covered.
  A write inside READ ONLY was rejected with SQLSTATE 25006.
- Actual weekly fixture SQL compiled against the complete migrated schema and
  returned 115 real Production fixtures in the bounded live SELECT.
- `make verify PYTHON=.venv/bin/python`: **PASS**, 620 Python tests passed,
  342 database tests intentionally deselected by the standard target, 19 focused
  web tests passed; repository sanity, secret guard, Ruff lint/format, typecheck passed.
- `npm run build`: **PASS**, includes dynamic `/weekly`.
- `git diff --check`: **PASS**.
- Chromium: Weekly entry/current week/seven groups, partial coverage and unknown
  weekend, eight genuine B3 probability cards, market absence, exact reasons,
  FEQ/BAQ/floors, real fixture link, drawer Escape and direct detail/Why **PASS**.
- Today zero-price banner, Markets empty state, empty migrated database's seven
  unknown dates and unreachable database error state **PASS**.
- Responsive 320/640/1280px: **PASS**, no horizontal content overflow. Keyboard
  navigation has visible 2px focus. Automated axe WCAG A/AA tag checks on the
  final board: **zero violations**, 12 passing rules. This is not an exhaustive
  assistive-technology or field Core Web Vitals certification.
- Final acceptance session: **zero console errors**. Loading skeleton observed.
- No genuine current-week market price exists, so AVAILABLE/STALE and failure
  presentation are covered with labelled local UI tests; no real market chain is claimed.

Screenshots: `/private/tmp/ev-weekly-board/weekly-desktop.png`,
`weekly-mobile.png`, `weekly-why.png`.

## Files in this delivery

- `Makefile` — repeatable focused test targets, UI tests included in verify.
- `apps/web/src/app/weekly/page.tsx`, `weekly/loading.tsx` — current-week route/loading.
- `apps/web/src/components/weekly-board.tsx` — evidence presentation and existing links.
- `apps/web/src/lib/weekly.ts`, `weekly.test.ts` — bounded metadata projection and states.
- `apps/web/src/lib/db.ts` — reuse canonical fixture projection and READ ONLY adapter.
- `apps/web/src/components/shell-navigation.tsx` — Weekly entry.
- `apps/web/src/app/globals.css` — existing tokens, responsive layout and clear links.
- `apps/web/src/lib/format.ts` — corrected reason labels.
- `apps/web/src/app/page.tsx` — truthful conditional price banner.
- `python/tests/test_m12_web_product.py` — assert the corrected banner contract.
- `tools/tests/weekly-ui.cjs`, `weekly-read-model.mjs` — isolated render/local SQL tests.
- This qualification report.

## Delivery boundary

One local delivery commit only. Push/deploy/migration/Production mutation/QStash
change/provider or scheduler call/historical recovery/model or research change: **0**.
Protected audit script SHA256 hashes remain:

- highlightly_audit.py: `077a3977f4e1efd35184f2e1b13a9ae07f0b6903895f483257b774884418a508`
- highlightly_cross_league.py: `f07232658c0dcc8dae2a24b7d69785a6d8a4666ee6aafa95560174b60f5a4648`
- highlightly_final_wave.py: `ff94905eff701bf0cbaf0e395fa8ef83933e0696f2f05a3a065a4a814dd6bd63`

External incremental cost: **$0 / £0**. Separate authorization is required for
Production activation. Data/model/provider coverage limitations remain visible.
