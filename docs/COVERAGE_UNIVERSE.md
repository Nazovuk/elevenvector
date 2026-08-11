# ElevenVector Coverage Universe

Status: Design Gate 1 — Draft

## Primary prediction universe

ElevenVector does **not** mirror the full William Hill football catalogue. The product applies its own competition allowlist first; bookmaker availability/odds are an enrichment and actionability layer on top of that allowlist.

Default prediction coverage is senior men's domestic top-flight football, with three explicit second-tier exceptions:

- England — Championship
- France — Ligue 2
- Germany — 2. Bundesliga

All other domestic second tiers, lower leagues, reserve leagues, youth leagues and women's competitions are excluded from the default prediction universe even if William Hill lists them.

### Europe

Europe is defined by football geography, not political EU membership. The baseline universe is the senior men's top domestic league of each of the 55 UEFA member associations:

Albania; Andorra; Armenia; Austria; Azerbaijan; Belarus; Belgium; Bosnia and Herzegovina; Bulgaria; Croatia; Cyprus; Czechia; Denmark; England; Estonia; Faroe Islands; Finland; France; Georgia; Germany; Gibraltar; Greece; Hungary; Iceland; Israel; Italy; Kazakhstan; Kosovo; Latvia; Liechtenstein; Lithuania; Luxembourg; Malta; Moldova; Montenegro; Netherlands; North Macedonia; Northern Ireland; Norway; Poland; Portugal; Republic of Ireland; Romania; Russia; San Marino; Scotland; Serbia; Slovakia; Slovenia; Spain; Sweden; Switzerland; Türkiye; Ukraine; Wales.

In addition to those top flights, the only lower domestic leagues included by explicit product rule are:

- England — Championship
- France — Ligue 2
- Germany — 2. Bundesliga

Special handling is required for associations without a conventional standalone senior men's national top flight, most notably Liechtenstein, whose clubs participate in the Swiss league system. Gate 1 must classify such cases explicitly rather than inventing a league.

International suspension or geopolitical status does not automatically remove a domestic top flight from the personal analysis universe; availability and user preference may later determine inclusion.

### North America

The baseline universe includes senior men's top domestic leagues in North America where meaningful bookmaker coverage and usable structured data exist. Gate 1 must enumerate and audit the exact country/league mapping rather than treating all lower divisions as eligible. Lower domestic tiers are excluded unless explicitly added later.

### East Asia

- Japan — J1 League
- South Korea — K League 1
- China — Chinese Super League

Lower Japanese, Korean and Chinese domestic divisions are excluded from the prediction universe.

### South America

Baseline universe is the senior men's top domestic competition for each of CONMEBOL's ten member countries:

- Argentina
- Bolivia
- Brazil
- Chile
- Colombia
- Ecuador
- Paraguay
- Peru
- Uruguay
- Venezuela

Lower domestic divisions are excluded. League naming and seasonal formats must be mapped per season because several South American countries use Apertura/Clausura, multi-stage, annual-table or changing competition structures.

## William Hill filtering rule

William Hill integration is applied **after** the ElevenVector competition allowlist.

The intended order is:

1. Discover today's fixtures in the ElevenVector competition universe.
2. Exclude all competitions outside the allowlist, regardless of whether William Hill offers them.
3. If live William Hill evidence is available, mark eligible fixtures/markets as `WH_CONFIRMED` and attach odds.
4. If William Hill evidence is unavailable, quota-limited or unsupported, keep eligible fixtures in the universe as `WH_ASSUMED` rather than dropping them.

Therefore, a William Hill League One, Serie B, J2, reserve, youth or other lower-league market does not enter ElevenVector merely because the bookmaker lists it. The only default lower-tier exceptions are the English Championship, French Ligue 2 and German 2. Bundesliga.

## Supporting-context competition universe

A team in the primary prediction universe must have its official matches in other competitions available to the context engine whenever possible, because ElevenVector's last-five form, workload, rotation and next-three schedule depend on all official matches.

Supporting competitions include:
- domestic cups;
- domestic super cups;
- domestic league cups where relevant;
- UEFA Champions League;
- UEFA Europa League;
- UEFA Conference League;
- UEFA qualifying rounds;
- CONMEBOL Libertadores;
- CONMEBOL Sudamericana;
- Recopa and equivalent material club competitions;
- AFC Champions League Elite / Two and other material AFC club competitions affecting Japan, South Korea or China;
- FIFA/continental club competitions when they create workload or rotation context.

The system does not need to predict all supporting-context fixtures by default. They are ingested because they alter the state of teams that ElevenVector does predict.

## Last-five definition across coverage

For a covered team, the last five matches must be drawn from all completed official first-team competitions, not just the domestic league. Friendlies are excluded by default. If a provider cannot reconstruct cross-competition form reliably, the Data Coverage Grade must reflect that limitation.

## Next-three definition across coverage

For a covered team, next three means the next three scheduled official first-team fixtures across all competitions. This schedule powers:
- rest-day calculations;
- fixture congestion;
- rotation probability;
- match-importance trade-offs;
- travel burden.

## Competition identity rule

Competition names are not stable enough to be canonical keys. ElevenVector must assign its own competition identity and map provider-specific IDs/names by season. Format changes, sponsor names, renames and split-stage structures must not create duplicate logical competitions accidentally.

## Inclusion status

Each association/top flight receives one of:
- ACTIVE — full default prediction coverage;
- LIMITED — prediction available with reduced data grade;
- CONTEXT_ONLY — tracked for supporting context but not default prediction;
- UNSUPPORTED — insufficient reliable data;
- SPECIAL_CASE — association structure requires explicit rule;
- UNAUDITED — not yet tested.

At the start of Gate 1, all competitions are UNAUDITED regardless of whether a provider lists them.

## Gate 1 validation principle

Provider catalogue presence is not sufficient to mark a league ACTIVE. A league must pass empirical tests for fixtures, history, cross-competition schedules, identity consistency and enough modelling inputs to justify its declared Data Coverage Grade.