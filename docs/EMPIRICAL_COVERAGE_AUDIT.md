# ElevenVector Empirical Coverage Audit

**Status:** Gate 1 — in progress
**Source:** Live API-Football `/leagues?current=true` response captured by the project owner on 2026-08-11.

## Important interpretation rule

`current=true` league metadata is useful for discovery but must not be treated as final evidence of practical data quality. During season transitions, some major competitions can temporarily report many coverage flags as false even when historical/current-season fixture data exists or later becomes active. A league is not graded solely from this metadata.

The audit therefore distinguishes:

1. **Metadata coverage** — provider-declared league-season flags.
2. **Empirical fixture coverage** — what real fixture, squad, player, lineup, injury, transfer and H2H requests actually return.
3. **Operational coverage** — freshness, completeness and consistency at the moments ElevenVector needs the data.

## First live findings

### Strong metadata candidates

The following target top flights currently advertise strong structured coverage, including fixture events, lineups, fixture statistics, player statistics, standings and player leaderboards. Injury coverage varies.

| Competition | API-Football ID | Fixture stats | Player stats | Lineups | Injuries | Odds | Initial status |
|---|---:|---:|---:|---:|---:|---:|---|
| Norway — Eliteserien | 103 | Yes | Yes | Yes | Yes | Yes | Strong candidate |
| Japan — J1 League | 98 | Yes | Yes | Yes | No | Yes | Strong, availability gap |
| South Korea — K League 1 | 292 | Yes | Yes | Yes | No | Yes | Strong, availability gap |
| China — Super League | 169 | Yes | Yes | Yes | No | Yes | Strong, availability gap |
| Brazil — Serie A | 71 | Yes | Yes | Yes | Yes | Yes | Strong candidate |
| Argentina — Liga Profesional | 128 | Yes | Yes | Yes | No | Yes | Strong, availability gap |
| Serbia — Super Liga | 286 | Yes | Yes | Yes | No | Yes | Strong, availability gap |
| Switzerland — Super League | 207 | Yes | Yes | Yes | No | Yes | Strong, availability gap |
| Austria — Bundesliga | 218 | Yes | Yes | Yes | No | Yes | Strong, availability gap |
| Colombia — Primera A | 239 | Yes | Yes | Yes | No | Yes | Strong, availability gap |
| Chile — Primera División | 265 | Yes | Yes | Yes | No | Yes | Strong, availability gap |
| Peru — Primera División | 281 | Yes | Yes | Yes | No | Yes | Strong, availability gap |
| Ecuador — Liga Pro | 242 | Yes | Yes | Yes | No | Yes | Strong, availability gap |
| Bolivia — Primera División | 344 | Yes | Yes | Yes | No | Yes | Strong, availability gap |
| Paraguay — División Profesional | 250/252 | Yes | Yes | Yes | No | mixed | Strong, availability gap |

### Medium metadata candidates

These top flights have fixtures/lineups and useful player or standings data, but lack full fixture/player-stat depth or injury coverage in current metadata.

| Competition | ID | Key limitation |
|---|---:|---|
| Bulgaria — First League | 172 | No fixture/player statistics, no injuries, players flag false |
| Uruguay — Primera División | 268 | No fixture/player statistics, no injuries |
| Venezuela — Primera División | 299 | No fixture/player statistics, no injuries |

### Season-transition anomalies requiring direct tests

The following major top flights currently advertise unexpectedly weak or empty coverage metadata and MUST be tested against actual season-specific fixture endpoints before any conclusion is drawn:

| Competition | ID | Metadata anomaly |
|---|---:|---|
| England — Premier League | 39 | fixture events/lineups/stats/players false; standings true |
| Germany — Bundesliga | 78 | fixture events/lineups/stats/players false; standings true |
| Turkey — Süper Lig | 203 | fixture events/lineups/stats/players false; standings true |

This is consistent with a season-transition/activation issue because adjacent competitions in the same countries currently expose richer coverage. These flags are not accepted as proof that the provider cannot support the competitions.

## Availability finding

`injuries=true` is currently rare in the live metadata. Among the benchmark top flights observed, Brazil Serie A and Norway Eliteserien advertise injury coverage; many otherwise high-quality leagues do not.

Therefore ElevenVector must assume from design day one that **injuries/suspensions require a multi-source evidence layer**. API-Football injury data can be used where available but cannot be the universal source of truth for the target league universe.

## Market-value finding

The live API metadata confirms no direct market-value capability. Market value remains a user-facing enrichment field only. Core team/player strength must be independently derived from performance, role, expected minutes, replacement quality and other measurable features.

## Next empirical test set

The next stage must make real endpoint requests for representative top flights rather than reading metadata only. Benchmark set:

- Norway — Eliteserien (ID 103)
- Serbia — Super Liga (286)
- Bulgaria — First League (172)
- Turkey — Süper Lig (203)
- Austria — Bundesliga (218)
- Switzerland — Super League (207)
- Japan — J1 League (98)
- South Korea — K League 1 (292)
- China — Super League (169)
- Brazil — Serie A (71)
- Argentina — Liga Profesional (128)
- Uruguay — Primera División (268)
- Bolivia — Primera División (344)
- England — Premier League (39), season-transition control
- Germany — Bundesliga (78), season-transition control

For each benchmark league, test:

- current-season fixture discovery;
- completed fixture payload quality;
- upcoming fixture payload quality;
- team last five official fixtures across competitions;
- next three official fixtures across competitions;
- H2H;
- squad endpoint;
- player season statistics;
- fixture player statistics;
- lineups for a completed fixture;
- injuries/suspensions;
- sidelined history if available;
- transfers;
- venue/stadium identifiers;
- response freshness and missing-data semantics.

## Gate 1 rule

No league receives an A/B/C/D operational grade until real endpoint tests are complete. Provider metadata is discovery evidence, not final quality evidence.
