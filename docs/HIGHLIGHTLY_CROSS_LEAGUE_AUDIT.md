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
Corrected direct league discovery found FC Sion vs FC Vaduz, 2026-08-09, fixture `1323614697`.

Observed:
- confirmed lineup endpoint returned 22 starters total;
- 38 match statistics per team;
- player box score returned data with 20 players for the sampled team.

Interpretation: strong operational depth in the first valid sample.

### Japan — J1 League
Corrected direct league discovery found Kawasaki Frontale vs Sanfrecce Hiroshima, 2026-06-06, fixture `1315993141`.

Observed:
- confirmed lineup endpoint returned 22 starters total;
- 38 match statistics per team;
- player box score returned data with 20 players for the sampled team.

Interpretation: strong operational depth in the first valid sample. The most recent returned finished sample was older than the current date, which may reflect schedule structure/provider response ordering and should be rechecked when grading freshness.

## Audit-harness correction

The first cross-league harness used repeated date queries to discover completed fixtures. That is quota-inefficient and can create false `NOT_FOUND` results when no match exists inside the chosen date window.

Highlightly's `/matches` route supports direct filtering by `countryName`, `leagueName` and `season`. Future cross-league discovery must use those canonical filters, request the league season once, and select the most recent finished fixture from the returned set. Date-by-date scanning is deprecated for this audit.

## Current provisional picture

- Argentina Liga Profesional: high depth verified previously.
- Serbia Super Liga: high depth in first sample.
- Brazil Serie A: high depth in first sample.
- Switzerland Super League: high depth in first valid sample.
- Japan J1 League: high depth in first valid sample.
- Bulgaria First League: lineup coverage strong, match-stat depth reduced, player box score absent in first sample.

No final league grade is assigned from one match. Repeated samples and coverage consistency remain mandatory. League-level data quality must later influence prediction confidence rather than allowing a sparse league to inherit the same confidence as a rich one.
