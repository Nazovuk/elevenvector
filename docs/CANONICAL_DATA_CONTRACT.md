# ElevenVector Canonical Data Contract

**Status:** Gate 1 design — canonical draft

## Purpose

ElevenVector must never expose provider-specific schemas to the prediction engine, UI, backtesting layer or long-term storage model. External APIs produce observations. ElevenVector owns canonical entities, canonical features and canonical current state.

This contract defines how fixture, team, player, availability, market, weather and context evidence are normalized before any prediction mathematics is applied.

## Core rule: every model input is evidence, not a naked value

A numerical or categorical model feature must retain the evidence needed to judge whether it is trustworthy.

Canonical feature envelope:

```text
FeatureObservation<T> {
  feature_key
  entity_scope
  entity_id
  fixture_id?
  value: T | null
  state
  provider
  provider_record_id?
  source_tier
  observed_at
  effective_at?
  expires_at?
  freshness_class
  confidence
  method
  raw_unit?
  canonical_unit?
  provenance_ref?
  conflict_group?
}
```

The prediction layer consumes resolved canonical features derived from these observations. It must not read provider payloads directly.

## Missingness is explicit

`null` is not sufficient to describe missing data. Each feature has an explicit state.

Canonical feature states:

- `OBSERVED` — directly supplied by a trusted structured or primary source.
- `DERIVED` — mathematically derived from observed inputs using a documented deterministic formula.
- `ESTIMATED` — model-based estimate where the underlying value is not directly observed.
- `INFERRED_CONTEXT` — contextual conclusion, normally from evidence synthesis, with uncertainty.
- `STALE` — previously valid evidence exceeds the feature-specific freshness threshold.
- `CONFLICTED` — credible sources materially disagree and resolution is not decisive.
- `MISSING_PROVIDER_GAP` — the provider/competition does not supply the feature.
- `MISSING_NOT_YET_AVAILABLE` — evidence normally exists but is not yet published, e.g. confirmed XI three hours before kickoff.
- `NOT_APPLICABLE` — feature has no meaning for this case.
- `UNRESOLVED_IDENTITY` — feature cannot be attached safely because entity mapping is uncertain.

A missing feature must never be converted to numeric zero merely to satisfy a model interface.

## Canonical entities

ElevenVector owns internal stable IDs for:

### Competition
- competition_id
- canonical_name
- country/association
- tier
- gender
- competition_type
- season_model
- covered_by_product
- coverage_exception flag

### CompetitionSeason
- competition_season_id
- competition_id
- season_key
- start/end dates when known
- provider coverage profile
- current data-quality profile

### Team
- team_id
- canonical_name
- country
- competition membership by season
- aliases

### Player
- player_id
- canonical/full name
- DOB where available
- nationality
- primary/secondary position
- preferred foot
- height
- team registrations over time

### Fixture
- fixture_id
- competition_season_id
- home_team_id
- away_team_id
- kickoff_utc
- venue_id?
- status
- round/stage
- neutral_venue
- official-result fields

Provider identifiers are stored only as aliases to these canonical entities.

## Identity rules

Provider alias tables:
- provider_competition_alias
- provider_team_alias
- provider_player_alias
- provider_fixture_alias

Exact external IDs are preferred. Cross-provider fixture matching uses, in order:
1. canonical competition-season;
2. canonical home and away teams;
3. kickoff time within a controlled tolerance;
4. stage/round when needed;
5. venue/date evidence as tie-breakers.

Fuzzy team-name matching is discovery-only. It cannot silently create a canonical mapping. Ambiguous mappings become `UNRESOLVED_IDENTITY` and require deterministic resolution or review.

## Canonical fixture intelligence domains

Every analysed fixture may expose the following domains. Domains are independent; one provider does not need to supply all of them.

### Results and schedule
- last official matches for each team, across competitions;
- home/away split;
- H2H history;
- next three official fixtures across competitions;
- rest days;
- travel/congestion indicators;
- fixture importance/stage.

### Team performance
Canonical rolling features should support multiple windows rather than only last-five snapshots:
- goals for/against;
- expected goals for/against where observed;
- big chances for/against;
- shots / shots on target;
- possession;
- final-third entries / key passes where available;
- passing efficiency;
- defensive actions;
- set-piece output where available;
- home and away strength;
- opponent-strength-adjusted form.

Raw match observations are stored first. Rolling features are derived from them so historical calculations remain reproducible.

### Player performance
Candidate features include:
- minutes;
- starts;
- goals/assists;
- xG/xA where observed;
- shots/key passes;
- match rating where provider methodology is accepted;
- defensive actions;
- goalkeeper saves/PSxG-style evidence where available;
- recent participation;
- position and role;
- contribution share to team attack/defence.

Provider ratings must not be treated as universally comparable unless calibrated.

### Availability
Canonical availability state:
- `AVAILABLE`
- `LIKELY_AVAILABLE`
- `QUESTIONABLE`
- `DOUBTFUL`
- `OUT_INJURY`
- `OUT_SUSPENSION`
- `OUT_OTHER`
- `UNREGISTERED`
- `UNKNOWN`

Availability observations retain:
- reason;
- start date;
- expected return/date range;
- games expected to miss where available;
- evidence source;
- manager/club confirmation status;
- uncertainty.

Injury history and current injury status are separate concepts.

### Lineup and rotation
Lineup evidence states:
- `PROJECTED`
- `LIKELY`
- `CONFIRMED`

Each candidate XI observation records player, position/role, evidence timestamp and confidence.

Rotation is not a binary provider field. Canonical rotation features may include:
- projected starter change count;
- weighted starter-quality loss;
- minutes load over previous 7/14/21 days;
- days to/from adjacent fixtures;
- competition-priority context;
- manager rotation tendency where estimable;
- explicit manager statements.

A `rotation_risk` score must be derived from documented evidence and cannot be asserted merely because a stronger opponent is upcoming.

### Transfers and squad change
- arrivals/departures;
- loan status;
- registration date;
- transfer effective date;
- estimated squad continuity;
- recent minutes gained/lost through squad changes.

### Market value
Market value is enrichment, not a mandatory prediction feature. It must retain source and observation date. Team aggregate value cannot be used as a substitute for current football strength without explicit calibration.

### Weather
Kickoff-level canonical weather features:
- temperature;
- apparent temperature if useful;
- precipitation probability/rate;
- wind speed/gust;
- humidity;
- severe-weather flag.

Weather is location/time specific and requires a timestamped forecast snapshot. Historical backtests must use the forecast known at prediction time where evaluating operational prediction quality.

### Match context
Potential contextual features:
- title/relegation/playoff importance;
- first/second leg;
- aggregate score;
- qualification/elimination incentives;
- derby/rivalry flag only when reliably defined;
- travel disruption;
- manager change recency;
- disciplinary/squad-registration issues;
- explicit priority/rotation statements.

Context may be AI-assisted, but material claims require provenance and uncertainty.

## Odds and William Hill domain

William Hill availability is market-specific.

Fixture-level state:
- `WH_CONFIRMED`
- `WH_ASSUMED`
- `WH_UNAVAILABLE`

Market-level state is separate. A fixture may be confirmed at William Hill for 1X2 while BTTS remains unknown.

Canonical market types for V1:
- `MATCH_RESULT_1X2`
- `BTTS`
- `TOTAL_GOALS_2_5`

Each quote records:
- bookmaker;
- market;
- selections and decimal prices;
- provider source;
- provider event ID;
- quote timestamp / provider updatedAt where supplied;
- ingestion timestamp;
- market status.

### Market fair probabilities

Raw implied probability for decimal price `o_i`:

`q_i = 1 / o_i`

For mutually exclusive exhaustive outcomes, simple proportional overround removal:

`p_i_market = q_i / sum(q)`

This normalized market probability is a benchmark, not truth. Alternative vig-removal methods may be evaluated later, but the method used must be versioned and reproducible.

Model edge in percentage points:

`edge_pp = p_model - p_market`

Expected value for decimal odds `o`:

`EV = p_model * o - 1`

No recommendation layer may treat positive model edge as sufficient by itself; calibration error and data/model uncertainty must also be considered.

## Provenance hierarchy

Source tiers:
- `A_PRIMARY_AUTHORITY` — official club, league, federation, confederation, organiser.
- `B_STRUCTURED_PROVIDER` — vetted sports-data/odds/weather API.
- `C_REPUTABLE_SECONDARY` — reliable reporting/source used for context or corroboration.
- `D_LOW_ASSURANCE` — discovery-only or weakly verified source.

Canonical current state is resolved from observations using authority, specificity, recency and agreement. Newer evidence does not automatically override more authoritative evidence.

## Freshness policy

Freshness is feature-specific. One global TTL is invalid.

Examples of intended classes:
- completed result: effectively immutable after reconciliation;
- historical match statistics: immutable after reconciliation;
- squad membership: days to weeks outside transfer windows, faster in windows;
- current injury status: hours/day depending on proximity to kickoff;
- projected XI: hours;
- confirmed XI: valid from publication through kickoff;
- William Hill odds: minutes/hours depending on use case;
- weather forecast: refresh closer to kickoff;
- news/context: hours.

Exact TTLs remain a design decision and must be documented before implementation.

## Conflict resolution

Conflicts are resolved at feature level, never by overwriting raw observations.

Resolution inputs:
- source authority;
- evidence timestamp;
- specificity to the fixture/player;
- independent corroboration;
- known provider reliability for the competition/domain.

If no decisive resolution exists, canonical state remains `CONFLICTED` with reduced confidence.

## Data Quality Vector

A fixture does not receive a single boolean `data_complete` flag. It receives a vector that represents the evidence actually available at prediction time.

Initial canonical dimensions, each 0–100:

1. `fixture_history_quality`
2. `team_performance_quality`
3. `advanced_metrics_quality`
4. `player_performance_quality`
5. `lineup_quality`
6. `availability_quality`
7. `schedule_context_quality`
8. `weather_quality`
9. `market_quality`
10. `identity_provenance_quality`

The vector is calculated separately for home and away where appropriate, plus fixture-level components.

### Data-quality principles

- xG absent is a loss of advanced-metric quality, not xG=0.
- empty player box reduces player-performance quality.
- confirmed XI near kickoff raises lineup quality materially.
- fresh official injury evidence can compensate for weak provider injury coverage.
- WH-confirmed fresh odds raise market quality; `WH_ASSUMED` does not.
- stale data reduces quality even when a value exists.
- unresolved provider identity can cap overall confidence regardless of other data.

## Coverage classes

Provider/competition empirical classes inform priors but do not replace fixture-level quality.

- `A_RICH` — lineup + broad stats + player box + key advanced metrics substantially available.
- `B_BROAD` — lineup + player box + broad football statistics, but important advanced gaps exist.
- `C_BASIC` — fixture/lineup/basic match stats usable, but player/advanced depth is materially limited.
- `D_DEGRADED` — mostly fixtures/results/history/market/context; limited structured performance depth.
- `U_UNKNOWN` — not empirically audited.

A fixture can score above or below its competition prior depending on actual evidence.

Empirical examples as of 2026-08-11:
- rich samples: Argentina Liga Profesional, Serbia Super Liga, Brazil Serie A, Switzerland Super League, Japan J1, Austria Bundesliga, China Super League, Germany 2. Bundesliga;
- broad samples: Norway Eliteserien, France Ligue 2;
- basic samples: Bulgaria First League, South Korea K League 1;
- current-season depth pending: Türkiye Süper Lig, England Championship;
- Highlightly identity unresolved in the final audit: Uruguay and Bolivia; this is not equivalent to global product coverage failure because other providers cover these competitions.

## Prediction degradation policy

The prediction engine must support feature masks. It cannot require every possible input.

Principles:
- deterministic baseline features form the minimum viable model;
- advanced modules contribute only when their required evidence passes quality thresholds;
- missing modules do not insert zeros;
- weights may be re-normalized only according to a versioned model specification;
- uncertainty expands as critical domains disappear;
- final confidence is distinct from outcome probability.

Example:

A model may output `Home Win = 64%`, but if player availability and advanced metrics are poor, confidence may be low. Probability must not be cosmetically pushed toward 50% simply to express uncertainty; probability estimation and epistemic confidence are separate outputs.

## Prediction-time snapshots and anti-leakage

Every prediction snapshot records:
- generated_at;
- target fixture;
- prediction stage (`EARLY`, `PRE_XI`, `CONFIRMED_XI`, `FINAL_PRE_KICKOFF`);
- exact feature observations/resolved features used;
- source timestamps;
- model version;
- quality vector;
- probabilities and confidence;
- market quotes used, if any.

Post-match evaluation must use the frozen prediction snapshot. No evidence learned after `generated_at` may be retroactively inserted into historical backtests.

## Provider roles after empirical Gate 1 work

Current design direction, subject to later operational verification:

- **Highlightly:** leading structured football-intelligence source for fixtures, results, lineups, match/player statistics, player profiles, transfers, injury history and related football data where coverage is sufficient.
- **Odds-API.io:** primary William Hill fixture confirmation/discovery and 1X2 overlay candidate because empirical free-tier coverage is broad.
- **The Odds API:** verified William Hill BTTS and O/U 2.5 source plus 1X2 verifier/fallback for supported competitions.
- **Open-Meteo:** weather candidate.
- **Official/primary evidence layer:** critical current availability, rotation and squad-context evidence.
- **Additional providers:** optional capability adapters when they materially improve a weak domain or competition. No provider is a universal dependency.

API-Football remains useful historical research/evidence from Gate 1, but its free plan's current-season restriction prevents it from being the primary live 2026 source.

## Gate 1 contract exit criteria

Before this contract is considered implementation-ready, design must still define:
- exact canonical field list and units for V1 model features;
- feature-specific freshness thresholds;
- quality-vector scoring formulas and hard caps;
- conflict-resolution scoring;
- exact provider capability matrix by domain;
- fixture/team/player identity matching tolerances;
- raw payload retention policy;
- model feature-mask/degradation rules;
- prediction confidence calculation;
- versioning strategy for data contract, feature engineering and model output.

No production implementation should begin until these items and the prediction mathematics are frozen enough to serve as the project's permanent design brain.