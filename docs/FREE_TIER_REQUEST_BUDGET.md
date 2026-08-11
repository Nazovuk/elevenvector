# ElevenVector Free-Tier Request Budget

Status: Gate 1 preliminary design

## Goal

Test whether a personal-use ElevenVector can operate within API-Football's current free allowance of 100 requests/day by using global/batched discovery, durable caching and selective deep analysis rather than naive polling.

## Core rule

Do not spend one request per league or one request per team unless the data cannot be obtained more efficiently.

## Cheap global discovery

API-Football supports a date-scoped fixture query that returns all fixtures scheduled globally for a date. Therefore today's worldwide match discovery can conceptually cost one request rather than one request per competition.

A local filter then restricts the response to ElevenVector's primary prediction universe while retaining supporting-context competitions for covered teams.

## Durable historical cache

Completed fixture data should be ingested once, reconciled, then retained locally. Last-five form, home/away form, player minutes, cards and model features should normally be computed from ElevenVector's own stored history rather than re-requested every time the user opens a card.

Likewise:
- competition metadata is cached;
- teams are cached;
- venue data is cached;
- squad data is refreshed weekly/event-driven;
- completed lineups and player fixture stats are persisted;
- transfers are refreshed on a low-frequency schedule;
- provider coverage flags are cached per competition-season.

## Preliminary daily request envelope

This is a design envelope, not yet validated usage.

### Baseline day
- global today's fixtures: 1
- global tomorrow/near-future fixture discovery if needed: 1–3
- current league/coverage metadata refresh: normally 0, cached
- transfer updates: batched/selective, target 0–5 average
- injury/availability discovery: target 1–5 if date/batch queries are sufficient
- post-match refresh of priority completed fixtures: target 5–15 via batched fixture IDs
- squad refresh: amortised, target 0–10/day across the universe

Target baseline consumption: roughly 10–35 requests/day.

### User-selected deep analysis
For a match whose historical inputs are already cached:
- H2H if not cached: 1
- missing recent/team schedule data: 0–4, ideally cached
- fixture-specific injury check: 0–1
- lineup check near kickoff: 0–2 depending on polling/result
- optional provider benchmark/odds: 0–1+ depending on pagination

Target incremental cost: roughly 1–8 requests per newly analysed match, much lower when cached.

### Today's Best scan

The global ranking engine should NOT call deep endpoints for every match.

Stage A — cheap screening:
- use stored team-strength/form/player-history features plus today's fixture feed;
- generate baseline probabilities for all in-scope matches locally;
- score data quality and uncertainty;
- shortlist perhaps 10–20 candidates.

Stage B — selective enrichment:
- availability/context queries only for shortlisted candidates;
- recalculate context-adjusted probabilities;
- reduce to final Top 5 / traps.

Stage C — near kickoff:
- confirmed-lineup polling only for user-selected matches and/or the final Top Picks candidates.

This funnel is essential to keep the free tier viable.

## Quota guard

The application should eventually maintain an explicit daily provider budget with reserved capacity.

Draft policy:
- 0–60 requests: normal operation;
- 61–80: restrict low-value refreshes;
- 81–90: priority analysis only;
- 91–100: preserve remaining calls for selected/near-kickoff fixtures;
- exhausted: degrade gracefully to cached/local model and mark freshness limitations.

A provider quota failure must never break the local prediction engine.

## Do not use provider predictions as core truth

API-Football itself exposes a predictions endpoint. ElevenVector should not feed the provider's proprietary prediction directly into its core probability model, because that would obscure provenance, reduce reproducibility and potentially double-count similar inputs. It may later be stored as an external benchmark/consensus signal, clearly separated from ElevenVector's model.

## Odds budget

Odds endpoints can paginate heavily. Free-tier design must not assume global bookmaker odds can be polled freely. Market odds are optional benchmark data. Gate 1 must test whether selected-match or candidate-only odds retrieval is practical within quota.

## Failure modes to test

- date query returns too many fixtures or unexpected pagination;
- injuries-by-date response is incomplete or paginated;
- cross-competition last-five reconstruction misses cup/continental matches;
- supporting competitions require extra fixture discovery;
- confirmed lineups arrive too late or only post-match in smaller leagues;
- repeated retries burn quota;
- provider updates fixture IDs or schedules after postponements;
- squad refresh across hundreds of teams consumes too much daily quota.

## Gate 1 budget acceptance target

The free-tier architecture passes only if an empirical simulation using representative real match days demonstrates that:
1. all primary fixtures can be discovered;
2. cached historical features can be maintained;
3. at least a practical number of user-selected analyses and a daily Top 5 scan can be completed;
4. adequate quota remains for near-kickoff critical updates;
5. the system degrades safely when quota is exhausted.

If 100/day fails, ElevenVector should first add additional legitimate free/fallback sources and smarter caching before requiring a paid provider.