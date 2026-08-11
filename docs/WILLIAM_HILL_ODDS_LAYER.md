# William Hill Odds & Actionability Layer

**Status:** Gate 1 design — core market access empirically verified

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

Market-level evidence is separate from fixture-level evidence. A fixture may be confirmed for 1X2 while BTTS or totals are unknown.

## The Odds API empirical findings — 2026-08-11

The Odds API free account was tested using the current J League competition and explicit William Hill filtering.

Verified on Tokyo Verdy vs Kashiwa Reysol:
- H2H / 1X2: YES;
- BTTS Yes/No: YES;
- Over/Under 2.5: YES.

Observed William Hill prices in the tests:
- 1X2: Tokyo Verdy 4.20, Draw 3.20, Kashiwa Reysol 1.85;
- BTTS: Yes 2.00, No 1.73;
- O/U 2.5: Over 2.20, Under 1.60.

Each single-market request consumed exactly one credit. After all three market tests the response headers showed `x-requests-used: 3` and `x-requests-remaining: 497` from the 500-credit monthly allowance.

Therefore The Odds API is empirically verified as a working William Hill source for all three ElevenVector priority benchmark markets where its competition catalogue supports the fixture.

## Odds-API.io empirical findings — 2026-08-11

A William Hill-filtered `/events` request returned 725 events across 117 leagues. The result included many ElevenVector target competitions, including Bulgaria Parva Liga, England Championship, Germany 2. Bundesliga, France Ligue 2, Austria Bundesliga, Norway Eliteserien, Japan J League, South Korea K League 1, China Super League, Brazil Serie A, Argentina top flight and Uruguay Primera División.

The full league catalogue also contains:
- Serbia — Super Liga;
- Switzerland — Super League;
- Bolivia — División Profesional.

A direct William Hill odds request for Tokyo Verdy vs Kashiwa Reysol returned one market under the current free entitlement:
- `ML` with home/draw/away prices.

No BTTS or totals market was empirically returned from Odds-API.io for that event under the current free setup. Therefore market breadth must not be inferred from provider-level claims.

Current role:
- Odds-API.io: primary candidate for broad William Hill event discovery and 1X2;
- The Odds API: verified source for 1X2 plus selected-event BTTS and O/U 2.5;
- `WH_ASSUMED`: fallback when an allowed fixture cannot be confirmed through available odds providers.

## Competition identity safety rule

Provider league names must never be matched by broad substring rules such as `serie a` or `premier league`. Empirical audit demonstrated that such matching can accidentally include women's, youth, amateur or lower-division competitions.

Production mapping must use exact canonical provider league slug/ID mappings maintained by ElevenVector.

## Price transformation

Raw bookmaker decimal odds must never be compared directly with ElevenVector probabilities without removing bookmaker overround.

For a three-way 1X2 market:

`raw_i = 1 / decimal_odds_i`

`fair_i = raw_i / sum(raw_home, raw_draw, raw_away)`

The normalized fair probabilities become a market benchmark, not ground truth.

Equivalent margin-removal policy for BTTS and totals will be defined in the modelling gate.

ElevenVector may later calculate:
- model probability;
- William Hill normalized fair probability;
- probability edge in percentage points;
- offered decimal odds;
- model-implied fair odds;
- expected value, subject to final model design.

## Quota and routing rule

The product must be demand-driven and cache-aware.

Intended flow:
1. Highlightly/current football source discovers the canonical daily fixture universe.
2. ElevenVector filters by exact canonical competition allowlist.
3. Odds-API.io is used for broad William Hill confirmation and 1X2 where available.
4. The Odds API is used selectively for supported fixtures, especially BTTS and O/U 2.5 on user-selected or shortlisted matches.
5. Odds are cached with provider timestamp and retrieval timestamp.
6. Missing odds evidence does not remove an otherwise eligible fixture; it remains `WH_ASSUMED` unless explicit unavailability is proven.

## Remaining Gate 1 odds questions

- Cross-provider fixture/team identity mapping quality against Highlightly.
- Odds freshness and appropriate cache TTL.
- Representative William Hill coverage rate across major and smaller target competitions.
- Handling postponements, neutral venues, renamed teams and duplicate provider competitions.

Core William Hill market accessibility is now sufficiently proven to move the main Gate 1 effort back to football-data coverage and quality.
