# William Hill Odds & Actionability Layer

**Status:** Gate 1 design — empirical validation in progress

## Product role

William Hill does not define the ElevenVector competition universe. ElevenVector first applies its canonical competition allowlist; William Hill evidence is then used to determine bookmaker actionability and price.

Allowed lower-tier exceptions are:
- England — Championship
- France — Ligue 2
- Germany — 2. Bundesliga

All other lower divisions remain excluded from the default prediction universe even if William Hill lists them.

## Evidence states

- `WH_CONFIRMED` — live William Hill evidence exists for the fixture/market.
- `WH_ASSUMED` — fixture is in the ElevenVector allowlist but William Hill evidence is unavailable, unsupported, quota-limited or absent from the odds provider. The fixture remains analysable but the UI must not falsely claim bookmaker confirmation.
- `WH_UNAVAILABLE` — reliable live evidence explicitly establishes that William Hill does not currently offer the fixture/market. This state must not be inferred merely from provider catalogue gaps.

Market-level evidence is separate from fixture-level evidence. A fixture may be confirmed for 1X2 while BTTS is unknown/unavailable.

## The Odds API empirical finding — 2026-08-11

The Odds API Starter/free account was tested using the active J League competition and explicit `bookmakers=williamhill&markets=h2h` filtering.

Observed result:
- 10 J League events returned by the endpoint;
- 8 contained William Hill H2H/1X2 markets;
- decimal home/draw/away prices were returned;
- response quota headers reported `x-requests-last: 1`, `x-requests-used: 1`, `x-requests-remaining: 499`.

Therefore The Odds API is empirically verified as a working William Hill UK 1X2 source for at least J League current-season events.

The fact that 8 of 10 returned events had William Hill does **not** prove the other two are unavailable at William Hill. Provider/bookmaker timing and mapping can differ. Absence from a single response is not sufficient evidence for `WH_UNAVAILABLE`.

## The Odds API competition catalogue finding

The current soccer catalogue exposed 42 active competitions. It includes useful ElevenVector competitions such as:
- EPL;
- Championship;
- Bundesliga;
- 2. Bundesliga;
- Ligue 1;
- Ligue 2;
- Austria Bundesliga;
- Belgium First Division;
- Brazil Serie A;
- Denmark Superliga;
- Eredivisie;
- Finland Veikkausliiga;
- Greece Super League;
- Italy Serie A;
- Japan J League;
- South Korea K League 1;
- Mexico Liga MX;
- MLS;
- Norway Eliteserien;
- Poland Ekstraklasa;
- Portugal Primeira Liga;
- Argentina Primera División;
- Chile Primera División;
- Russia Premier League;
- Spain La Liga;
- Sweden Allsvenskan;
- China Super League;
- Türkiye Super League.

However it does not currently expose the complete ElevenVector universe. Examples absent from the observed catalogue include Bulgaria First League, Serbia Super Liga, Switzerland Super League, Uruguay Primera División and Bolivia Primera División.

Therefore The Odds API must be treated as a **William Hill overlay**, not as the canonical fixture-discovery provider.

## Required market coverage

Priority markets:
1. H2H / 1X2;
2. BTTS Yes/No;
3. Over/Under 2.5 as a useful secondary benchmark.

The existence and cost of BTTS/alternate market access must be empirically tested. A provider-level statement that additional markets exist is not enough to mark William Hill BTTS as operationally supported.

## Price transformation

Raw bookmaker decimal odds must never be compared directly with ElevenVector probabilities without removing bookmaker overround.

For a three-way 1X2 market:

`raw_i = 1 / decimal_odds_i`

`fair_i = raw_i / sum(raw_home, raw_draw, raw_away)`

The normalized fair probabilities become a market benchmark, not ground truth.

ElevenVector may later calculate:
- model probability;
- William Hill normalized fair probability;
- probability edge in percentage points;
- offered decimal odds;
- model-implied fair odds;
- expected value, subject to the final decision-model design.

## Quota rule

The observed free account exposes 500 monthly request credits. Odds requests must therefore be cached and demand-driven. The product must not poll every league continuously.

Intended flow:
1. Highlightly/current fixture source discovers the canonical daily fixture universe.
2. ElevenVector filters to the competition allowlist.
3. The Odds API is queried only for supported competitions and useful refresh moments.
4. William Hill odds are cached with timestamps.
5. Unsupported catalogue competitions remain `WH_ASSUMED` unless another reliable William Hill source is available.
6. Deep odds/market refreshes occur for user-selected or shortlisted matches rather than every global fixture.

## Open Gate 1 questions

- William Hill H2H coverage rate across representative major/small competitions.
- BTTS market availability through The Odds API and its request-credit economics.
- Over/Under 2.5 availability and cost.
- Odds freshness/timestamps and appropriate cache TTL.
- Whether a second free source can cover William Hill in competitions missing from The Odds API catalogue.
- Mapping quality between Highlightly fixtures and The Odds API event identities/team names.
- Handling postponements, neutral venues and renamed teams.

No final production provider decision is made until these are tested.
