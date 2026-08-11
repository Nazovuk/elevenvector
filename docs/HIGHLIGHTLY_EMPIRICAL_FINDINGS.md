# Highlightly Empirical Findings

**Gate:** 1 — Coverage & Data Architecture
**Date:** 2026-08-11
**Status:** current structured-feed candidate; not yet approved as sole source of truth.

## Verified on current 2026 data

Using a completed Liga Profesional Argentina fixture (Unión Santa Fe vs Central Córdoba de Santiago), Highlightly Basic empirically returned:

- current 2026 fixtures;
- complete confirmed starting XI for both teams, nested by formation rows, exactly 11 starters per side;
- 12 substitutes per side;
- formations;
- 40 team match statistics per side including xG, xA, big chances, possession, shot families, final-third passing, crosses, long passing, dribbles, tackles, interceptions, aerial duels, cards and more;
- player box scores with match rating, minutes, position, starter/substitute state, goals, assists, passes, shots, duels, fouls, cards, xG/xA and goalkeeper advanced metrics;
- last five matches;
- H2H history (10 sampled matches);
- team statistics split into total/home/away by competition and season;
- future fixtures sufficient to derive next-three schedule;
- player profile and contract metadata;
- transfer history including from/to, type, season, transfer date, fee when known and market value at transfer;
- historical market-value series;
- player per-competition and per-club career statistics;
- populated historical injury records with reason, fromDate, toDate, missedGames and absentDurationInDays.

## Important limitations still open

Historical injury records do **not** prove reliable current squad-wide availability. Gate 1 must still solve and validate:

1. current injury/doubtful/returning status for an entire squad before a fixture;
2. suspension status, ban length, remaining games and return fixture;
3. timing/freshness of confirmed lineup publication before kickoff;
4. current squad completeness;
5. outfield-player season-stat depth across multiple leagues;
6. cross-league consistency across the full benchmark universe;
7. Basic-tier request economics under 100 requests/day;
8. silent partial data risks even where the Basic response says all returned data is available.

## Architectural consequence

Highlightly is currently the strongest candidate for ElevenVector's primary current structured feed, but it must not become the universal source of truth by assumption.

Current availability and suspension intelligence will require a multi-source evidence layer unless empirical testing proves a reliable structured endpoint. The expected hierarchy is:

1. structured provider evidence;
2. official club/league/federation/UEFA/CONMEBOL sources;
3. trusted secondary sources;
4. optional AI extraction/reconciliation;
5. explicit UNKNOWN when evidence is insufficient.

`UNKNOWN` must never be converted to `AVAILABLE`.
