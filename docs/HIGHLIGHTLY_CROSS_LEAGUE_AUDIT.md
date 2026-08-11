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
Provider identity is league ID `173537`, country `Turkey`, season `2026`.

Pagination was fully inspected. Page 0 contained 100 `Not started` records spanning 2026-09-06 through 2026-12-13. The final page at `offset=100` contained the remaining 35 records, also all `Not started`, spanning 2026-08-14 through 2026-09-06.

Therefore the provider has the 2026 competition and schedule, but as of the audit date 2026-08-11 the league has no completed current-season fixture because its returned schedule begins on 2026-08-14.

Classification: `PRESEASON_NO_COMPLETED_SAMPLE_YET`, not unsupported and not a pagination problem. Current-season fixture discovery is operational. Match-depth quality should be sampled after the first completed round; a previous-season sample may be used only as structural evidence and must be labelled as such.

### Norway — Eliteserien
Provider identity is league ID `88437`, country `Norway`, season `2026`.

Page 0 contained 100 future fixtures. Page `offset=100` contained 100 records: 11 `Not started` and 89 `Finished`. The most recent completed fixture in that page was Kristiansund BK vs Molde, 2026-08-09, fixture `1272012610`.

Classification: current-season completed sample found. Lineup/statistics/box-score depth still needs to be measured on fixture `1272012610`.

### South Korea — K League 1
Provider identity was resolved to league ID `249276`, country `South Korea`. The returned season list showed 2020–2025 but did not include 2026.

Interpretation: this remains a genuine season/freshness anomaly requiring separate investigation. It is not equivalent to the Türkiye preseason state or the Norway pagination issue.

## Audit-harness corrections

The first cross-league harness used repeated date queries to discover completed fixtures. That is quota-inefficient and can create false `NOT_FOUND` results when no match exists inside the chosen date window.

Highlightly's `/matches` route supports direct filtering by country/league/season, and the `/leagues` route exposes provider competition identity and seasons. Future cross-league discovery must first resolve exact provider league identity and season mapping, then query matches by canonical league ID.

Pagination must be exhausted or intentionally traversed until the desired evidence is found. A `NO FINISHED FIXTURE` result from the first page alone is invalid whenever `pagination.totalCount > offset + returned_count`.

The audit must also distinguish a real preseason state from missing data. If all pages are exhausted, canonical league/season identity is valid, future fixtures are present, and the earliest fixture date is after the audit timestamp, the state is `PRESEASON_NO_COMPLETED_SAMPLE_YET` rather than unsupported.

Therefore:
- free-text identity failures are `IDENTITY_UNRESOLVED`, not `UNSUPPORTED`;
- first-page zero-finished results with more pages are `PAGINATION_INCOMPLETE`, not `UNSUPPORTED`;
- canonical future schedule with season not yet started is `PRESEASON_NO_COMPLETED_SAMPLE_YET`;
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

Current sample pending:
- Norway Eliteserien — fixture resolved, depth audit pending;
- Türkiye Süper Lig — current season has not yet produced a completed fixture as of 2026-08-11.

Season/freshness unresolved:
- South Korea K League 1.

No final league grade is assigned from one match. Repeated samples and coverage consistency remain mandatory. League-level data quality must ultimately influence prediction confidence rather than allowing missing detailed data to be silently treated as complete.
