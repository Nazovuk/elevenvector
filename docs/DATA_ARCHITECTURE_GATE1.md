# ElevenVector Data Architecture — Gate 1

Status: Draft, empirical validation in progress

## Architectural principle

ElevenVector must be provider-independent. No prediction, team card, or model feature may be structurally tied to one external API. External identifiers are aliases; ElevenVector owns canonical internal Team, Player, Competition and Fixture identities.

## Proposed source stack

### Primary structured bootstrap provider: API-Football / API-Sports

Why it is currently the leading candidate:
- 1,200+ football leagues and cups globally;
- free plan exposes all endpoint families and competitions, subject to a 100-request/day quota and limited seasons;
- fixtures, H2H, standings, teams, squads, transfers, player stats, lineups, injuries, sidelined history, odds and predictions are available as endpoint families;
- competition-season responses expose coverage flags so ElevenVector can avoid requesting unsupported data;
- fixture IDs can be batched for some endpoints, reducing request cost;
- injury endpoint can return both injury and suspension-related missing-fixture information;
- lineup data can arrive shortly before kickoff for competitions where pre-match coverage exists.

Critical limitation:
Coverage flags vary by league, season and fixture. A provider claiming a league does not mean every desired field is complete. Smaller leagues must be empirically audited.

### Secondary/fallback metadata provider: TheSportsDB

Useful for:
- team/league metadata;
- logos/artwork where licensing permits;
- basic event lookup and schedule redundancy;
- supplemental identity matching.

Limitations:
- crowd-sourced;
- free API has low returned-item limits on several v1 schedule endpoints;
- not suitable as the sole source of injuries, suspensions or model-critical player availability.

### Secondary verifier for selected major competitions: football-data.org

Useful for:
- fixtures/schedules;
- league tables;
- redundancy for the supported competition set.

Limitation:
Free plan covers only 12 competitions and does not include deep lineup/squad/card data, so it cannot satisfy ElevenVector's global coverage requirement alone.

### Weather: Open-Meteo

Candidate for kickoff weather:
- no API key for free non-commercial use;
- up to 10,000 calls/day under the published free non-commercial terms;
- global forecast models and consistent JSON interface.

### Official-source evidence layer

For critical context, structured providers are not sufficient. The architecture must support evidence from:
1. official club sites;
2. official league/competition sites;
3. national federations;
4. UEFA, CONMEBOL, AFC and equivalent primary bodies;
5. reliable secondary news sources as fallback.

This layer is especially important for:
- late injuries;
- manager press-conference statements;
- expected rotation;
- suspension clarification;
- squad registration issues;
- travel/disruption context;
- confirmed or likely return timelines.

AI may extract structured facts from these sources, but all material extracted facts must retain provenance and uncertainty.

## Provider abstraction

Each provider adapter must map external records into canonical domain objects rather than leaking provider-specific schemas throughout the application.

Conceptual adapters:
- CompetitionProvider
- FixtureProvider
- ResultProvider
- StandingsProvider
- TeamProvider
- SquadProvider
- PlayerStatsProvider
- LineupProvider
- AvailabilityProvider
- TransferProvider
- OddsProvider
- WeatherProvider
- ContextEvidenceProvider
- MarketValueProvider (unresolved / optional)

A provider can implement one or many capabilities. Multiple providers can implement the same capability.

## Canonical identity strategy

ElevenVector should own UUID-style internal IDs. Mapping tables associate external IDs with canonical entities:
- provider_team_alias;
- provider_player_alias;
- provider_competition_alias;
- provider_fixture_alias.

Identity matching must use deterministic evidence where possible: provider IDs, federation names, country, competition, date, opposing teams and kickoff time. Fuzzy name matching is fallback-only and should produce reviewable uncertainty.

## Source hierarchy

Suggested reliability tiers:

### Tier A — primary authority
Official club, league, federation, confederation or competition organiser.

### Tier B — high-quality structured provider
Established sports-data API with explicit structured fields and update semantics.

### Tier C — reputable reporting/secondary football source
Used for context and corroboration.

### Tier D — crowd-sourced or low-assurance source
Useful for discovery, metadata or fallback, but not sufficient alone for high-impact availability conclusions.

When sources conflict, recency alone does not automatically win; authority, specificity and timestamp all matter.

## Observation versus fact

ElevenVector must preserve the difference between a source observation and the current canonical state.

Example:
- Observation 1: API provider says Player A is Questionable at 08:00.
- Observation 2: club press conference says Player A trained fully at 12:30.
- Canonical state at 13:00 may become AVAILABLE or QUESTIONABLE with higher confidence depending on evidence rules.

Never overwrite history. Store observations and derive current state.

## Snapshot architecture

Completed-match data should become effectively immutable after reconciliation. Pre-match context changes over time and must be snapshotted.

Important snapshots:
- daily fixture snapshot;
- squad snapshot;
- availability observation;
- transfer observation;
- weather snapshot;
- pre-XI prediction snapshot;
- confirmed-XI prediction snapshot;
- final pre-kickoff prediction snapshot;
- post-match evaluation snapshot.

This is required for honest backtesting. The system must not evaluate a prediction using information learned after the prediction timestamp.

## Free-tier request-budget strategy

The 100 API-Football requests/day quota is a hard design constraint for V1. The system therefore must avoid per-team/per-fixture naive polling.

Design direction:
- bootstrap static/reference data rarely;
- cache competition coverage metadata;
- fetch fixtures by date/league in bulk where possible;
- persist completed fixture data permanently;
- refresh squad data weekly rather than per match;
- refresh transfers on a schedule, concentrated in transfer windows;
- query injuries only for teams/fixtures that are relevant to the current day or user-selected analysis;
- query confirmed lineups only for selected or Top-Picks-candidate matches near kickoff;
- use multi-fixture/batched endpoints where supported;
- never call unsupported endpoints when league coverage flags say false;
- allow optional additional providers/API keys to raise capacity without changing core logic.

The daily global fixture discovery problem and exact request budget must be modelled quantitatively before Gate 1 closes.

## Model data quality classes

Every competition-season should receive a Data Coverage Grade, not a single global assumption.

Proposed draft grades:
- A: fixtures + player stats + lineups + availability + squad + sufficient history;
- B: fixtures + squad + good team/player statistics but partial availability/lineup coverage;
- C: reliable results/fixtures and basic squad context but limited player/availability depth;
- D: fixtures/results only or materially incomplete identity/data;
- U: unaudited/unknown.

Prediction capability should degrade gracefully by grade.

## Current preliminary findings (11 Aug 2026)

Public provider documentation confirms API-Football competition coverage includes representative target leagues such as Norway Eliteserien, Serbia Super Liga, Bulgaria First League, Austria Bundesliga, Switzerland Super League, Netherlands Eredivisie, Japan J1 League, South Korea K League 1, Brazil Serie A and Argentina Liga Profesional, alongside many domestic cups and international competitions. This is a strong coverage signal, not yet proof of full data quality.

API-Football documents per-league/season feature flags and explicitly warns that a true coverage flag does not guarantee 100% availability for every fixture, especially in smaller competitions. Therefore ElevenVector will not infer data completeness from competition presence alone.

## Market value problem

A legitimate, reliable, free and globally current squad-market-value source remains unresolved.

Design rule:
- market value is a display/enrichment field, not a mandatory core model feature;
- Internal Team Strength and Player Impact must be independent of market value;
- no prohibited or brittle scraping dependency may be introduced merely to satisfy this display field;
- optional manual/web-assisted enrichment may be considered later for personal use only after source/terms review.

## Gate 1 empirical audit protocol

For each representative league-season, audit at least several recent completed fixtures and upcoming fixtures.

Audit dimensions:
1. competition present;
2. fixtures complete and correctly timed;
3. last-five official matches reconstructable across competitions;
4. next-three official matches reconstructable across competitions;
5. teams/squads present;
6. player season statistics present;
7. fixture player statistics present;
8. lineup availability and whether it is genuinely pre-match;
9. injuries present and current;
10. suspensions present and current;
11. injury reason/start/end usefulness;
12. transfers current;
13. H2H reconstructable;
14. venue coordinates obtainable;
15. weather obtainable;
16. request count required;
17. obvious errors or missing records;
18. source freshness.

Representative audit set should include at minimum:
- England or Germany (large benchmark league);
- Norway;
- Serbia;
- Bulgaria;
- Turkey;
- Austria;
- Switzerland;
- a small European top flight;
- Japan;
- South Korea;
- China;
- Brazil;
- Argentina;
- one smaller South American top flight.

## Gate 1 unresolved decisions

- exact Europe association list;
- exact South America country/league list and seasonal format handling;
- whether domestic cups are ingested globally or only for teams currently in covered top flights;
- legitimate squad-market-value source;
- whether free API-Football 100/day is operationally sufficient after real request-budget simulation;
- whether another free/low-cost structured provider materially improves injury/lineup coverage;
- venue geocoding strategy when coordinates are absent;
- how official-source context discovery is automated without brittle scraping;
- exact retention policy for raw provider payloads versus normalised facts.

No implementation decision is authorised by this draft. Gate 1 closes only after empirical coverage testing and request-budget modelling.