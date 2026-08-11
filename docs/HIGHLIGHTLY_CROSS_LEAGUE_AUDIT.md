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
The first direct-league Wave 2 query returned no completed fixture.

This is **not** evidence of unsupported coverage. Before assigning any league-grade interpretation, Gate 1 must verify the provider's exact country/league naming and season mapping via the Highlightly `/leagues` catalogue, then retry fixture discovery with the returned canonical identifiers/names.

### Norway — Eliteserien
The first direct-league Wave 2 query returned no completed fixture.

This is **not** evidence of unsupported coverage. Exact league/country/season identity must be verified from the provider catalogue before retrying.

### South Korea — K League 1
The first direct-league Wave 2 query returned no completed fixture.

This is **not** evidence of unsupported coverage. Exact league/country/season identity must be verified from the provider catalogue before retrying.

## Audit-harness correction

The first cross-league harness used repeated date queries to discover completed fixtures. That is quota-inefficient and can create false `NOT_FOUND` results when no match exists inside the chosen date window.

Highlightly's `/matches` route supports direct filtering by country/league/season, and the `/leagues` route exposes provider competition identity and seasons. Future cross-league discovery must first resolve exact provider league identity and season mapping, then query matches once. Date-by-date scanning is deprecated for this audit.

A `NO FINISHED FIXTURE` result from an unverified free-text country/league name is classified as `IDENTITY_UNRESOLVED`, not `UNSUPPORTED`.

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

Identity/sample unresolved:
- Türkiye Süper Lig;
- Norway Eliteserien;
- South Korea K League 1.

No final league grade is assigned from one match. Repeated samples and coverage consistency remain mandatory. League-level data quality must ultimately influence prediction confidence rather than allowing missing detailed data to be silently treated as complete.
