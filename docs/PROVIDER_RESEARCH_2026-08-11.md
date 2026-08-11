# ElevenVector Provider Research — 2026-08-11

## Status
Gate 1 research note. No implementation authorised.

## Key finding
API-Football Free cannot serve ElevenVector's live/current-season production needs because the free plan rejected 2026 season fixture queries and only exposed 2022–2024 seasons. It remains useful for historical/backtest research only.

## Strongest current free-tier candidate: Highlightly
Official Highlightly documentation and pricing currently state:
- Basic plan: $0/month;
- 100 requests/day;
- current/live football data;
- 950+ leagues in 170+ countries;
- matches, standings, lineups, live events, match statistics and player data on the free plan;
- a dedicated last-five-games endpoint;
- player summary data model includes profile, transfer history, historical market values and injury history;
- player statistics endpoint includes minutes, goals, assists, cards and appearance information;
- odds are not available on the Basic/free plan.

Important caveat: Highlightly responses explicitly warn that some results may be hidden on the Basic tier. Therefore advertised feature availability is not sufficient. ElevenVector must empirically audit current-season data depth across representative target leagues before design approval.

## Secondary / fallback candidates

### football-data.org
Free forever, current fixtures/schedules/standings for 12 competitions (including major European leagues, Champions League and Brazilian Serie A), 10 calls/minute. Useful as an independent verifier for covered competitions. Insufficient as global primary source and free tier lacks deep player/lineup data.

### TheSportsDB
Free V1 API, 30 requests/minute, broad crowd-sourced league/team/event/player database. Useful for team/league metadata, logos, venues and low-risk fallback data. Free scheduling endpoints are restricted and data is crowd-sourced; not suitable as sole source of truth for critical availability or prediction inputs.

### Sportmonks
High-quality structured data with injuries, suspensions, lineups, advanced statistics and broad global coverage, but free-forever coverage is limited to Danish Superliga and Scottish Premiership. Useful as a benchmark/reference source, not as ElevenVector's global free primary provider.

## Emerging architecture hypothesis
The likely free-tier solution is not one provider. It is a layered source mesh:
1. Highlightly — candidate primary current structured feed.
2. football-data.org — verifier/fallback for its 12 free competitions.
3. TheSportsDB — metadata/venue/artwork and non-critical fallback.
4. API-Football Free — historical/backtest research where 2022–2024 coverage is useful.
5. Official club/league/federation/UEFA/CONMEBOL sources — critical availability, suspensions, squad announcements and context evidence.
6. Optional AI/search augmentation — extraction/reconciliation of official and reputable current information, never the sole probability generator.
7. Open-Meteo — weather context.

## Critical unresolved questions
Before Gate 1 can close, empirically verify Highlightly Basic for representative current-season leagues across:
- Western Europe;
- Balkans/Eastern Europe;
- Scandinavia;
- Turkey;
- Switzerland/Austria;
- Japan;
- South Korea;
- China;
- Brazil/Argentina;
- smaller South American top flights.

For each test league measure actual availability/freshness of:
- current fixtures/results;
- last five official matches;
- H2H;
- lineups;
- match statistics;
- player statistics/minutes;
- squad/team-player mapping;
- player summary;
- transfer history;
- market value history;
- injury history/current availability if available;
- suspensions/current card context;
- next fixtures;
- pagination/request cost;
- missing/hidden fields on Basic tier.

## Design rule reinforced
No provider marketing claim becomes a canonical coverage flag until a real current-season response has been tested. Empty response, plan restriction, unsupported field and provider error are distinct states.
