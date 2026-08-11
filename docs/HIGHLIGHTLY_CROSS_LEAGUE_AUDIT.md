# Highlightly Cross-League Coverage Audit

**Status:** Gate 1 — empirical validation in progress

## Purpose

A successful sample in one league is not sufficient to promote Highlightly to the primary structured-data source. ElevenVector must verify whether lineup, match-statistics and player box-score depth remain usable across harder/smaller target leagues.

## Wave 1 — 2026-08-11

### Bulgaria — First League
Sample fixture: Botev Plovdiv vs Spartak Varna, 2026-08-10, fixture `1319959652`.

Observed:
- confirmed lineup endpoint returned 22 starters total;
- match statistics returned data, but only 11 statistics per team in the sampled match;
- player box score returned empty.

Interpretation: current fixture/lineup coverage is operational, but modelling depth is materially lower than in the Argentina sample. Bulgaria must not inherit an A-grade merely because the endpoint exists. Additional samples are required to determine whether this is systematic or match/provider-specific.

### Serbia — Super Liga
Sample fixture: OFK Beograd vs Železničar Pančevo, 2026-08-09, fixture `1322311816`.

Observed:
- confirmed lineup endpoint returned 22 starters total;
- 38 match statistics per team;
- player box score returned data with 22 players for the sampled team.

Interpretation: strong operational depth, close to the Argentina sample.

### Brazil — Serie A
Sample fixture: Flamengo vs Vitoria, 2026-08-09, fixture `1269969359`.

Observed:
- confirmed lineup endpoint returned 22 starters total;
- 39 match statistics per team;
- player box score returned data with 23 players for the sampled team.

Interpretation: strong operational depth, close to the Argentina sample.

### Switzerland — Super League
Corrected direct-league discovery found FC Sion vs FC Vaduz, 2026-08-09, fixture `1323614697`.

Observed:
- 22 starters total;
- 38 match statistics per team;
- player box score returned 20 players for the sampled team.

Interpretation: strong operational depth.

### Japan — J1 League
Corrected direct-league discovery found Kawasaki Frontale vs Sanfrecce Hiroshima, 2026-06-06, fixture `1315993141`.

Observed:
- 22 starters total;
- 38 match statistics per team;
- player box score returned 20 players for the sampled team.

Interpretation: strong operational depth.

## Wave 2 — 2026-08-11

### Austria — Bundesliga
Sample fixture: Austria Wien vs LASK Linz, 2026-08-09, fixture `1329181939`.

Observed:
- 22 starters total;
- 38 match statistics per team;
- player box score returned 20 players for the sampled team.

Interpretation: strong operational depth.

### China — Super League
Sample fixture: Shandong Taishan vs Tianjin Teda, 2026-08-09, fixture `1296272918`.

Observed:
- 22 starters total;
- 38 match statistics per team;
- player box score returned 22 players for the sampled team.

Interpretation: strong operational depth.

### Türkiye — Süper Lig
Provider identity was resolved to league ID `173537`, country `Turkey`, and season `2026` is present.

A direct `/matches?leagueId=173537&season=2026&limit=100` query returned 100 records, all `Not started`, spanning 2026-09-06 through 2026-12-13. Response pagination reported `totalCount=135`, `offset=0`, `limit=100`.

Interpretation: the earlier zero-finished result was a pagination artifact, not a coverage failure. The remaining 35 records must be fetched with `offset=100`; only after pagination is exhausted may a true no-finished-fixture conclusion be made.

### Norway — Eliteserien
Provider identity was resolved to league ID `88437`, country `Norway`, and season `2026` is present.

A direct `/matches?leagueId=88437&season=2026&limit=100` query returned 100 records, all `Not started`, spanning 2026-08-30 through 2026-12-13. Response pagination reported `totalCount=240`, `offset=0`, `limit=100`.

Interpretation: the earlier zero-finished result was a pagination artifact, not a coverage failure. Additional pages must be fetched with `offset=100` and, if needed, `offset=200` until a finished sample is found or pagination is exhausted.

### South Korea — K League 1
Provider identity was resolved to league ID `249276`, country `South Korea`. The returned season list showed 2020–2025 but did not include 2026.

Interpretation: this remains a genuine season/freshness anomaly requiring separate investigation. It is not equivalent to the Türkiye/Norway pagination issue.

## Audit-harness corrections

The first cross-league harness used repeated date queries to discover completed fixtures. That is quota-inefficient and can create false `NOT_FOUND` results when no match exists inside the chosen date window.

Highlightly's `/matches` route supports direct filtering by country/league/season, and the `/leagues` route exposes provider competition identity and seasons. Future cross-league discovery must first resolve exact provider league identity and season mapping, then query matches by canonical league ID.

A second correction is now mandatory: **pagination must be exhausted or intentionally traversed until the desired evidence is found.** A `NO FINISHED FIXTURE` result from the first page alone is invalid whenever `pagination.totalCount > offset + returned_count`.

Therefore:
- free-text identity failures are `IDENTITY_UNRESOLVED`, not `UNSUPPORTED`;
- first-page zero-finished results with more pages are `PAGINATION_INCOMPLETE`, not `UNSUPPORTED`;
- only after canonical identity and relevant pagination are exhausted may a true unsupported/no-data conclusion be considered.

## Current provisional picture

High-depth first samples:
- Argentina Liga Profesional — 40 team stats in prior sample, rich player box score;
- Serbia Super Liga — 38 stats, 22-player box sample;
- Brazil Serie A — 39 stats, 23-player box sample;
- Switzerland Super League — 38 stats, 20-player box sample;
- Japan J1 League — 38 stats, 20-player box sample;
- Austria Bundesliga — 38 stats, 20-player box sample;
- China Super League — 38 stats, 22-player box sample.

Reduced-depth first sample:
- Bulgaria First League — 22 starters, only 11 team stats, empty player box score.

Pagination/sample unresolved:
- Türkiye Süper Lig;
- Norway Eliteserien.

Season/freshness unresolved:
- South Korea K League 1.

No final league grade is assigned from one match. Repeated samples and coverage consistency remain mandatory. League-level data quality must ultimately influence prediction confidence rather than allowing missing detailed data to be silently treated as complete.
