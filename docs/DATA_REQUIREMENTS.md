# ElevenVector Data Requirements

Status: Design Gate 1 — Draft

## Scope definition

ElevenVector is a private personal football decision-support system. Prediction coverage targets the senior men's top domestic league in every European country/association in scope, plus the senior men's top domestic leagues of Japan, South Korea, China, and South American countries. Domestic cups and international club competitions are supporting-context competitions even when they are not primary prediction targets, because they affect form, player workload, rotation risk, suspensions, travel, and match importance.

For Europe, "all leagues" means national top flights across the European football ecosystem rather than political-EU membership only. Final association inclusion/exclusion rules will be fixed in the Coverage Matrix.

## Required match-level data

### Mandatory for a fixture to receive a full model prediction
- fixture identity, competition, season, stage/round;
- kickoff timestamp and timezone;
- home/away teams and venue;
- final scores for completed matches;
- last five official matches for each team across all competitions;
- upcoming three official fixtures for each team across all competitions;
- home/away split of team performance;
- league position/table where structurally meaningful;
- disciplinary events sufficient to identify red cards and relevant suspensions where available;
- current squad identity;
- current injuries/availability evidence or an explicit UNKNOWN state;
- current suspensions or an explicit UNKNOWN state;
- weather-at-kickoff inputs when location and forecast are available;
- provenance and observation timestamp for critical context.

### Strongly desired
- starting XI and substitutes for completed/recent fixtures;
- confirmed pre-match XI for upcoming fixtures;
- fixture-level player statistics;
- season player statistics;
- team match statistics such as shots, possession, corners and cards;
- expected-goals data where legitimately available;
- manager identity and recent managerial changes;
- transfer ins/outs;
- injury reason, start date, expected/known return date;
- suspension reason, ban length and return fixture;
- travel/location context;
- bookmaker market probabilities as an optional benchmark, never as the sole model.

### Display requirement with unresolved sourcing
- team/squad market value.

Market value is a user-facing requirement, but current candidate free structured providers do not provide a robust, clearly licensed global market-value field. ElevenVector must not make brittle or prohibited automated scraping of Transfermarkt or another site a core dependency. Gate 1 must either identify a legitimate source, define a safe optional enrichment workflow, or formally separate displayed market value from the core prediction engine. Internal Squad Strength must work without market-value data.

## Required team card data

Every team card should ultimately support:
- team name, crest, country and competition;
- league position and season record;
- last five official matches, competition-labelled;
- opponent-adjusted form score;
- home and away performance split;
- current squad;
- squad market value if a legitimate source is available;
- ElevenVector Squad Strength / Team Strength score;
- incoming transfers;
- outgoing transfers;
- injuries with status, reason, since-date and return estimate if known;
- suspensions with status and expected return if known;
- next three official fixtures across all competitions;
- fixture congestion and rotation-risk context.

## Required player data

For players who may affect the model:
- stable provider-independent internal identity;
- provider IDs as aliases;
- team, position, age where available;
- current squad status;
- season minutes and appearances;
- starts/substitute appearances where available;
- goals/assists for attacking contribution;
- cards/disciplinary information;
- recent fixture participation and minutes;
- recent match performance statistics/rating where available;
- injury/suspension status;
- transfer history relevant to current season;
- derived ElevenVector Player Impact Score.

Player Impact must not depend on market value.

## Form data rule

"Last five" means the five most recent completed official first-team matches in all competitions, not merely league matches. Friendly matches are excluded by default. The UI displays raw results; the model uses recency weighting and opponent-strength adjustment. Competition importance may also affect weighting after the modelling design is approved.

## Head-to-head rule

The UI should show recent official H2H meetings when they exist. H2H is contextual and receives low or zero direct model weight unless backtesting demonstrates incremental predictive value after controlling for team strength, venue and recency.

## Availability state model

Availability must never be binary by assumption. Canonical states should support at least:
- AVAILABLE;
- OUT_INJURY;
- OUT_SUSPENSION;
- DOUBTFUL;
- QUESTIONABLE;
- RETURNING;
- ROTATION_RISK;
- UNKNOWN.

UNKNOWN is materially different from AVAILABLE.

## Freshness targets

Initial design targets, to be validated against free-tier budgets:
- fixtures/results: daily baseline, more frequently on match day if needed;
- squad: weekly plus transfer-window/event-driven refresh;
- transfers: daily during active windows, lower frequency otherwise;
- injuries/suspensions: daily baseline and match-day refresh for analysed fixtures;
- lineup: poll only close to kickoff for selected/priority fixtures;
- weather: on demand at prediction time, refreshed near kickoff;
- player statistics: post-match or daily batch, cached permanently for completed fixtures;
- official/news context: on demand for selected matches and Top Picks candidates.

## Provenance requirements

Critical evidence should carry:
- source/provider;
- source-specific ID or URL where applicable;
- observed_at;
- effective_at if different;
- freshness class;
- confidence/reliability tier;
- raw or normalised evidence reference;
- conflict status when sources disagree.

## Missing-data rule

A league is not automatically excluded because one field is unavailable. The system should distinguish:
- FULL model eligibility;
- REDUCED model eligibility;
- BASELINE-only eligibility;
- NO-PREDICTION due to insufficient evidence.

Prediction confidence must decline when important inputs are missing. Missing fields must never be fabricated or silently set to neutral.

## Gate 1 acceptance condition

This document becomes approved only after a real coverage audit establishes which required fields can be supplied reliably for representative leagues across Europe, East Asia and South America using the planned free-tier source stack.