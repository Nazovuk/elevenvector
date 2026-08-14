# ElevenVector Coverage Universe

Status: M13.18 canonical product policy

## Primary prediction universe

ElevenVector does **not** mirror the full William Hill football catalogue. The product applies its own competition allowlist first; bookmaker availability/odds are an enrichment and actionability layer on top of that allowlist.

The canonical target is senior men's professional domestic league football:

- Europe: Tier 1 and Tier 2 where an exact, current provider identity is audited;
- South America: Tier 1 for supported CONMEBOL countries;
- North America: MLS only;
- East Asia: J1 League, K League 1 and Chinese Super League.

Tier 3+, cups, continental/international competitions, friendlies, regional or
amateur leagues, reserve/youth leagues and women's competitions are excluded.
The versioned executable registry is
`python/src/elevenvector_quantitative/competition_universe.py`. Provider quota
may delay population, but cannot shrink this policy.

### Europe

Europe is defined by football geography, not political EU membership. The target
country registry contains all 55 UEFA member associations:

Albania; Andorra; Armenia; Austria; Azerbaijan; Belarus; Belgium; Bosnia and Herzegovina; Bulgaria; Croatia; Cyprus; Czechia; Denmark; England; Estonia; Faroe Islands; Finland; France; Georgia; Germany; Gibraltar; Greece; Hungary; Iceland; Israel; Italy; Kazakhstan; Kosovo; Latvia; Liechtenstein; Lithuania; Luxembourg; Malta; Moldova; Montenegro; Netherlands; North Macedonia; Northern Ireland; Norway; Poland; Portugal; Republic of Ireland; Romania; Russia; San Marino; Scotland; Serbia; Slovakia; Slovenia; Spain; Sweden; Switzerland; Türkiye; Ukraine; Wales.

For each association, both Tier 1 and Tier 2 are targeted. A tier becomes active
only after an exact provider league ID, exact provider name, country code and
current season are audited. Countries without a usable professional Tier 2 are
recorded explicitly rather than assigned a guessed competition.

Special handling is required for associations without a conventional standalone senior men's national top flight, most notably Liechtenstein, whose clubs participate in the Swiss league system. Gate 1 must classify such cases explicitly rather than inventing a league.

International suspension or geopolitical status does not automatically remove a domestic top flight from the personal analysis universe; availability and user preference may later determine inclusion.

### North America

MLS is the only North American target in M13.18. Lower US divisions are excluded.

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

Therefore, a William Hill market never defines the fixture universe. An in-scope
European Tier 2 fixture may enter only through the canonical provider mapping;
an out-of-scope Tier 3, J2, reserve, youth or cup market remains excluded.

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

Each target tier receives one of `ACTIVE`, `PROVIDER_UNAVAILABLE`,
`REVIEW_REQUIRED` or `NO_T2_IDENTIFIED`. `ACTIVE` means exact fixture identity is
safe for product discovery; it does not claim forecast, market, XI or context
coverage. Missing downstream evidence is displayed as unavailable and never
hides the canonical fixture.

## Gate 1 validation principle

Provider catalogue presence alone is not enough. Inclusion requires the exact
versioned mapping and current season. Modelling and market evidence grow behind
fixture coverage and retain their independent quality gates.
