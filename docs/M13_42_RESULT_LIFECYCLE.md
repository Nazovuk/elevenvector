# M13.42 Completed-Result Freshness & Lifecycle Audit

**M13.42 BLOCKED — LIVE_LIFECYCLE_ACTIVATION_APPROVAL_REQUIRED**

The code defect is fixed and locally qualified. Production freshness is not restored: the automatic approval review rejected the additive production migration, one provider probe and canonical ingestion. None executed. No broad backfill is authorized by this report.

## Authority

Initial HEAD = origin/main = direct remote main = `bf4a5045e73631adec31696af995185468ab4a65`. Canonical checkout `/Users/nazov1907/Developer/elevenvector`, branch `main`, remote `https://github.com/Nazovuk/elevenvector.git`. Protected audit scripts remain untracked and untouched. Release SHA is recorded in the local closure receipt after qualification.

## Proven break

Root-cause classifications: **PAST_DATE_NOT_REFRESHED**, **DATE_WINDOW_EXCLUDES_RECENT_PAST**, **OTHER_EXACT_CAUSE: PROSPECTIVE_ONLY_OUTCOME_COLLECTION**.

`universe_population.london_horizon()` includes today through +7 days. `build_fixture_population_plan()` loads only checkpoints in that horizon. `plan_fixture_population()` never visits a prior date, even when discovery was COMPLETE and its refresh_after has expired. `product_refresh._refresh_fixture_horizon()` additionally rejects a response fixture before today's horizon start before attempting result ingestion. `_candidates()` in `outcome_collection` requires an existing prospective observation and has no global lifecycle coverage. Thus ordinary discovered fixtures fall out of refresh scope after their discovery day.

The specific Aug 22 v1.2 checkpoint is discovery COMPLETE, next offset 800, provider total 790; last successful observation Aug 20 04:10:22 UTC; refresh due Aug 21 04:10:22 UTC. It remains expired but is absent from the Sep 5 plan. This is a discovery/lifecycle finality conflation at the date-window boundary, not proof that the COMPLETE flag permanently disables TTL for upcoming dates.

No evidence establishes provider absence, a results-normalizer failure on post-Aug21 finished evidence, or scheduler nonexecution. Do not classify those as proven causes.

## Scheduler evidence

The deployed `bf4a504` commit is Vercel READY and includes product cron 03:17 UTC and outcomes cron 04:47 UTC. Sep 3–5 Highlightly ledger traffic exists, but trigger origin is not recorded in those rows. No product_refresh_runs or product_refresh_items entries exist after Aug 21. A bounded Vercel log search returned no matching cron logs in its last-24-hour window. Direct scheduler-settings REST inspection returned HTTP 403; scheduler enabled/runtime completion is therefore unverified, not asserted broken. No endpoint was invoked to manufacture a scheduler test.

## Canonical high-waters

All timestamps UTC. Latest final-result fixture kickoff: **2026-08-21 23:00**. Latest actual observed_at: **2026-09-05 07:50:08.476532**. Latest result creation: **2026-09-05 07:50:08.507825**. Fixture discovery kickoff high-water: **2026-09-05 22:00**; latest fixture creation: **2026-09-05 07:49:53.142638**.

Completed-result counts Aug15–Sep5: Aug15 **9**, Aug16 **12**, Aug18 **1**, Aug21 **18**; every other date in that interval **0**. Per-competition latest results are included below. Local immutable research snapshot remains `d33f63fa5d9b96cf483e1b86b150df2a98900b670f035971510ed89afc4b4d57`, 2698 results, max kickoff Aug21 23:00, derived availability Aug22 07:00. No snapshot rebuild, feature refresh or model research ran.

## Global fixture lifecycle

Scope includes every governed persisted fixture and retained discovery identity in Aug22–Sep5; no selected competition diagnostic cohort. Retained discovery contains 307 unique provider fixtures (301 Not started, 6 Postponed), 256 mapped. Nine additional canonical identities produce a union of **316 discovered**, **265 persisted**, **51 discovered but not persisted**. Of persisted fixtures, **201 kickoff-passed**, **0 final results**, **265 missing results** (201 past; 64 upcoming). Canonical statuses: **259 SCHEDULED**, **6 POSTPONED**. Kickoff-passed is a refresh trigger, not evidence of a final match outcome. The 51 discovery-ingestion gaps are retained metadata evidence; this result-only fix does not silently expand acquisition or canonical discovery.

Audit denominator/time is fixed at 2026-09-05 12:40:28 UTC. Zero discovered rows on a date means no owned discovery evidence, not no real-world football fixtures.

| UTC date | Discovered union | Persisted | Kickoff passed | Final results | Missing results |
|---|---:|---:|---:|---:|---:|
| 2026-08-22 | 124 | 124 | 124 | 0 | 124 |
| 2026-08-23 | 18 | 15 | 15 | 0 | 15 |
| 2026-08-24 | 1 | 0 | 0 | 0 | 0 |
| 2026-08-25 | 3 | 0 | 0 | 0 | 0 |
| 2026-08-26 | 3 | 0 | 0 | 0 | 0 |
| 2026-08-27 | 0 | 0 | 0 | 0 | 0 |
| 2026-08-28 | 7 | 0 | 0 | 0 | 0 |
| 2026-08-29 | 11 | 0 | 0 | 0 | 0 |
| 2026-08-30 | 9 | 0 | 0 | 0 | 0 |
| 2026-08-31 | 0 | 0 | 0 | 0 | 0 |
| 2026-09-01 | 0 | 0 | 0 | 0 | 0 |
| 2026-09-02 | 0 | 0 | 0 | 0 | 0 |
| 2026-09-03 | 14 | 14 | 14 | 0 | 14 |
| 2026-09-04 | 48 | 48 | 48 | 0 | 48 |
| 2026-09-05 | 78 | 64 | 0 | 0 | 64 |

Full by-day/by-competition classifications, including canonical status counts and after-kickoff date-page attempt indicators, are retained in `data/recovery/m13_42/global-by-day-competition.json`. An attempted date page does not itself prove that every fixture appeared on that page.

## Date checkpoints and request ledger

Only Aug22, Sep3, Sep4 and Sep5 have relevant checkpoints; Aug23–Sep2 have none. Aug22 also retains an older registry checkpoint. All relevant cached pages are expired at audit time. Every past date is ineligible in the old discovery planner regardless of TTL.

| Date | Registry | Discovery state | Next offset | Provider total | Last fetched UTC | Refresh due UTC |
|---|---|---|---:|---:|---|---|
| 2026-08-22 | canonical-football-universe-v1.1.0 | PARTIAL_RESUMABLE | 100 | 816 | 2026-08-15 03:38:53.483413+00:00 | None |
| 2026-08-22 | canonical-football-universe-v1.2.0 | COMPLETE | 800 | 790 | 2026-08-20 04:10:22.592285+00:00 | 2026-08-21 04:10:22.592285+00:00 |
| 2026-09-03 | canonical-football-universe-v1.2.0 | COMPLETE | 200 | 130 | 2026-09-03 03:53:52.812218+00:00 | 2026-09-03 05:53:52.812218+00:00 |
| 2026-09-04 | canonical-football-universe-v1.2.0 | COMPLETE | 400 | 340 | 2026-09-04 03:53:59.101992+00:00 | 2026-09-04 05:53:59.101992+00:00 |
| 2026-09-05 | canonical-football-universe-v1.2.0 | PARTIAL_RESUMABLE | 400 | 933 | 2026-09-05 03:33:49.086132+00:00 | None |

The bounded ledger after Aug21 contains 28 successful Highlightly `/matches` requests: 25 date-page requests and three previously governed league/season pages. Cache hits 0, blocked calls 0, units 28, monetary cost 0. Date-page requests target Aug14 (3), Aug15 (3), Aug16 (3), Aug21 (3), Sep3 (2), Sep4 (6), Sep5 (5). No Aug22/Aug23 result-refresh request is recorded in this interval. Latest success: Sep5 05:10:04.324910 UTC, querying Aug21. Today's use: 8/100, remaining 92, protected reserve 20. Exact request fingerprints and timestamps are retained in `audit.json`; no provider credentials were exported.

## Provider contract and retained replay

Existing `HighlightlyAdapter.matches`, retained `/matches` responses and `normalize_highlightly_result` establish that the same date-page endpoint supplies state.description and final scores (including state.score.current). Dedicated per-team or market endpoints are unnecessary. Finished/Completed map to canonical COMPLETED; exact team orientation, league and active fixture mappings remain mandatory. The existence of old finished responses proves endpoint result capability, not that it now supplies post-Aug21 finals.

All 28 ledger fingerprints are represented in the existing retained overall-status inventory. Its governed finished-result groups contain **0** fixtures after Aug21 23:00. The current bounded identity/status projection also contains **0** finished post-Aug21 matches. Zero-network recovered results: **0**. Live qualification: **0 calls**, blocked by automatic approval review. Provider truth about later final results remains unverified.

## Minimal generic fix

`completed-result-lifecycle-v1.0.0` adds an independent result-only cron at **02:47 UTC daily**, separate from market, forecast and prospective evaluation work. It queries bounded metadata for all existing active governed pending fixtures whose kickoff is at least three hours old. It has no rolling history download or N-league/date fan-out. UTC fixture dates are the provider query dates; London discovery labels do not suppress past UTC dates.

The additive `0019_m13_42_result_lifecycle.sql` stores durable per-date next offset, provider total, lifecycle state, actual observation, next refresh time and fingerprint. PARTIAL resumes the next page. A fully scanned date with unresolved fixtures retries from offset zero after one day. Once every eligible canonical fixture on the date has a final result or terminal no-result state, it leaves the queue. A newly missing fixture can reopen a prior COMPLETE lifecycle checkpoint after its cooldown. Unknown totals never invent exhaustion; page requests stop at ten per date per cycle. A total beyond that bound creates durable BLOCKED state requiring review; it does not repeatedly redownload the same ten pages. Pending-date metadata overflow fails closed at 366 dates.

Only existing exact mapped fixtures are updated. Conflicting team/league identity, future completed kickoff and out-of-query-date rows are rejected. Ingestion and fixture-status changes share a transaction; a missing final score rolls back rather than leaving false COMPLETED finality. Identical final results are skipped without changing their observation/hash. Cached evidence retains actual acquired observed_at; nothing is backdated. Existing penalty/extra-time semantics are unchanged.

Final-state policy:

- Finished/Completed with valid scores and FINAL canonical result: terminal; no normal refetch.
- CANCELLED / ABANDONED: terminal without a result.
- POSTPONED: remains refreshable for rescheduling, one-day retry cooldown.
- SCHEDULED / IN_PROGRESS / UNKNOWN and COMPLETED without FINAL evidence: refreshable.
- Unsupported penalty/extra-time states: unresolved; no invented regulation score or result.

At most **two global date-page calls per daily run**, one page per eligible date with oldest observation first; reserve 20, FREE_ONLY, one attempt and stop on provider/quota errors. A session advisory lock prevents overlapping result runs. This bounds new scheduler demand at **2 units/day**, with zero requests on terminal dates. It is a conservative initial throughput cap, not a claim that a peak global backlog can be cleared daily; capacity must be measured after provider qualification. Two sequential page calls and canonical writes are not yet Vercel runtime-duration qualified.

If the checkpoint table is absent, cron returns **BLOCKED_SCHEMA_NOT_INSTALLED with provider units 0** before acquisition or writes. This permits a safe code deployment while the separately rejected migration awaits explicit approval. Existing product/outcomes jobs are unchanged.

## Deferred backfill

Use only persisted kickoff-passed nonterminal/missing-result dates. No scan of every Aug22–Sep5 day. The exact fixture IDs are frozen in `data/recovery/m13_42/m13_43-backfill-manifest.json`.

| Date | Pending fixtures | Prior provider total | Page cap | Unit cap |
|---|---:|---:|---:|---:|
| 2026-08-22 | 124 | 790 | 8 | 8 |
| 2026-08-23 | 15 | None | 10 | 10 |
| 2026-09-03 | 14 | 130 | 2 | 2 |
| 2026-09-04 | 48 | 340 | 4 | 4 |

Total: **201 pending fixtures, up to 24 requests/units** under prior totals and the per-date guard; new provider totals could require explicit continuation. The total is not 24 guaranteed successful closure requests. With today's 8-unit baseline, nominal remaining would be 68, above reserve20, but this is a deferred estimate, not an executable acquisition approval. The number truly completed is unknown until provider evidence arrives. The 51 discovered-but-unpersisted fixtures require a separate exact-identity replay/discovery review and are excluded from this existing-fixture result manifest.

First live qualification is exactly **GET /matches?date=2026-09-03&limit=100&offset=0**, at most one request, expected 1 unit, remaining91. No pagination or broad backfill follows automatically. The actual response must be retained before ingesting any matching existing completed fixtures. A fresh quota/retained high-water check is required at execution time.

## Qualification and release gate

Focused lifecycle: **16 passed**, including four real disposable PostgreSQL 17 tests. Every migration applied to a fresh UTF-8 local database. Acquisition13, ingestion6, feature3 passed. Final `make verify`: **323 passed, 55 database tests deselected**, plus lint/format/repository/secret checks. Typecheck, production build and diff-check passed. No live B3 fitting or pooled evaluation occurred.

Automatic approval review rejected the proposed production migration, one live provider call and persistent canonical result ingestion, stating that the visible trusted transcript did not explicitly authorize those concrete live side effects. This rejection was respected. A read-only audit continued; no indirect endpoint invocation was used to bypass it. Production writes0, provider deltas0/0/0, external cost£0.00. Estimated application Neon transfer: **224097 bytes (0.224097 MB)**; no quota error or broad payload export. This is an application estimate, not a measured billable wire counter.

B3 artifact hash remains `6a30f3881b638257b79874dfbca6b575fce87ae4cde7d43d93250b36bf4abf10`; its30 known forecasts remain present. No application/model routing code or stored predictions changed. No champion is assigned. Latest result kickoff and research snapshot remain unchanged. **UNTOUCHED_WINDOW_STILL_UNAVAILABLE**; no validation research was run.

Next: **M13.43 — Approved Result Lifecycle Activation & Bounded Backfill Closure**. Approve the exact additive migration and single Sep3 probe/identity-safe ingestion first, verify provider truth and runtime/checkpoint behavior, then qualify the frozen four-date backfill manifest separately. No provider acquisition or scheduling outside this repository flow is authorized by the report.

## Latest canonical result by competition

| Competition | Latest kickoff UTC | Latest observation UTC | Owned results |
|---|---|---|---:|
| 2. Bundesliga | 2026-08-09 11:30:00+00:00 | 2026-08-13 19:30:41.390692+00:00 | 109 |
| Belarusian Premier League | 2025-12-03 10:30:00+00:00 | 2026-08-20 15:50:38.617724+00:00 | 97 |
| Brazil Serie A | 2026-08-16 22:30:00+00:00 | 2026-09-05 07:49:58.580208+00:00 | 107 |
| Bulgarian First League | 2026-08-21 18:15:00+00:00 | 2026-09-05 07:50:02.604173+00:00 | 2 |
| Bulgarian Second League | 2026-05-23 15:00:00+00:00 | 2026-08-20 14:00:45.174465+00:00 | 100 |
| Challenger Pro League | 2026-08-21 18:00:00+00:00 | 2026-09-05 07:50:06.507724+00:00 | 100 |
| Championship | 2026-08-14 19:00:00+00:00 | 2026-08-15 05:01:17.931915+00:00 | 99 |
| Chinese Super League | 2025-11-22 07:30:00+00:00 | 2026-08-20 15:51:34.225072+00:00 | 100 |
| Coupe de France | 2025-12-20 17:00:00+00:00 | 2026-08-13 21:19:21.043285+00:00 | 3 |
| Danish 1st Division | 2026-05-31 13:00:00+00:00 | 2026-08-20 15:54:28.514253+00:00 | 100 |
| Eerste Divisie | 2026-08-21 18:00:00+00:00 | 2026-09-05 07:50:03.017847+00:00 | 105 |
| Ekstraklasa | 2026-08-21 18:30:00+00:00 | 2026-09-05 07:50:04.631903+00:00 | 102 |
| Eliteserien | 2026-08-09 17:15:00+00:00 | 2026-08-13 13:30:08.227717+00:00 | 89 |
| Eredivisie | 2026-08-15 19:00:00+00:00 | 2026-09-05 07:49:55.764312+00:00 | 1 |
| I Liga | 2026-08-21 18:30:00+00:00 | 2026-09-05 07:50:06.120765+00:00 | 100 |
| Icelandic 1. Deild | 2026-08-21 18:00:00+00:00 | 2026-09-05 07:50:02.123212+00:00 | 101 |
| J1 League | 2025-12-06 05:00:00+00:00 | 2026-08-15 09:38:39.123441+00:00 | 100 |
| Jupiler Pro League | 2026-08-21 18:45:00+00:00 | 2026-09-04 23:52:33.266641+00:00 | 2 |
| K League 1 | 2026-08-08 11:00:00+00:00 | 2026-08-13 13:25:35.816990+00:00 | 33 |
| La Liga | 2026-08-21 19:00:00+00:00 | 2026-09-05 07:50:07.302034+00:00 | 102 |
| League One | 2026-04-22 18:45:00+00:00 | 2026-08-13 21:19:21.519925+00:00 | 7 |
| Liga Portugal 2 | 2026-08-21 19:15:00+00:00 | 2026-09-05 07:50:07.705613+00:00 | 101 |
| Liga Profesional Argentina | 2026-08-21 23:00:00+00:00 | 2026-09-05 07:50:01.685364+00:00 | 106 |
| Ligue 1 | 2026-08-21 18:45:00+00:00 | 2026-09-05 07:50:04.228939+00:00 | 99 |
| Ligue 2 | 2026-08-21 18:00:00+00:00 | 2026-09-05 07:50:03.824918+00:00 | 120 |
| Pershaya Liga | 2025-11-26 15:00:00+00:00 | 2026-08-20 11:28:38.483508+00:00 | 100 |
| Premier League | 2026-08-21 19:00:00+00:00 | 2026-09-05 07:50:05.728890+00:00 | 101 |
| Primeira Liga | 2026-08-16 19:30:00+00:00 | 2026-09-05 07:50:00.495055+00:00 | 3 |
| Scottish Championship | 2026-08-21 18:30:00+00:00 | 2026-09-05 07:50:05.344974+00:00 | 100 |
| Scottish Premiership | 2026-05-25 19:00:00+00:00 | 2026-08-20 14:03:39.120138+00:00 | 100 |
| Segunda Division | 2026-08-21 19:00:00+00:00 | 2026-09-05 07:50:06.897540+00:00 | 104 |
| Serie A | 2026-05-24 18:45:00+00:00 | 2026-08-20 14:04:31.647728+00:00 | 100 |
| Serie B | 2026-08-21 18:30:00+00:00 | 2026-09-05 07:50:08.476532+00:00 | 101 |
| Super Lig | 2026-08-21 18:30:00+00:00 | 2026-09-05 07:50:08.098716+00:00 | 4 |
