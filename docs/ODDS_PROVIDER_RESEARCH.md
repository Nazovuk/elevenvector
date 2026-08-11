# ElevenVector Odds Provider Research

**Status:** Gate 1 research — current as of 2026-08-11

## Objective

Find the best low/no-cost bookmaker-odds source for ElevenVector, with William Hill UK as the primary bookmaker of interest and 1X2 plus BTTS as the priority markets.

The odds provider is an overlay on the canonical ElevenVector fixture universe. It does not define which competitions enter the product.

## Provider ranking

### 1. Odds-API.io — strongest free William Hill discovery/1X2 source

Empirical result on 2026-08-11:
- authenticated William Hill-filtered event discovery returned **725 events across 117 leagues**;
- observed William Hill coverage included many ElevenVector target competitions, including EPL, Championship, Ligue 1, Ligue 2, 2. Bundesliga, Austria Bundesliga, Belgium First Division, Bulgaria Parva Liga, Croatia HNL, Czech 1. Liga, Denmark Superliga, Finland Veikkausliiga, Iceland top flight, Netherlands Eredivisie, Northern Ireland Premiership, Norway Eliteserien, Poland Ekstraklasa, Portugal Liga Portugal, Romania Superliga, Scotland Premiership, Slovakia Superliga, Slovenia PrvaLiga, Spain LaLiga, Sweden Allsvenskan, Türkiye Super Lig, Japan J League, South Korea K League 1, China Super League, Argentina, Brazil, Chile, Colombia, Ecuador, Paraguay, Peru, Uruguay, MLS and Liga MX;
- provider catalogue inspection with `all=true` also confirmed Serbia Super Liga, Switzerland Super League and Bolivia División Profesional exist in the data universe even though no William Hill events for those leagues appeared in the sampled WH snapshot;
- exact J League test returned a current William Hill ML market with timestamp and home/draw/away prices;
- `/odds/multi` returned 10 events in one request, demonstrating batch capability.

Critical empirical limitation:
- in the sampled free entitlement, William Hill odds responses exposed only a single `ML` market;
- a dedicated J League all-markets request still returned only `ML`;
- therefore Odds-API.io must **not** currently be assumed to supply William Hill BTTS or totals under the free plan, regardless of the provider's broader 500+ market catalogue.

Strengths:
- exceptionally broad event/league coverage;
- William Hill works on the current free account;
- 500 requests/day and 100 requests/hour are materially more generous than The Odds API's monthly budget;
- up to 10 events can be batched for odds;
- event discovery can directly filter by William Hill;
- strong candidate for `WH_CONFIRMED` fixture discovery and 1X2 pricing.

Role: `PRIMARY_WH_DISCOVERY_AND_1X2_CANDIDATE`.

### 2. The Odds API — verified William Hill 1X2 + BTTS source

Empirical result on 2026-08-11:
- William Hill J League 1X2 data returned successfully;
- 8 William Hill-priced events were observed from 10 events in the response;
- one `h2h` request consumed exactly one monthly usage credit;
- free account quota observed: 500 credits/month;
- a dedicated William Hill J League BTTS request returned **Yes 2.00 / No 1.73**;
- that BTTS request consumed exactly one additional credit.

Strengths:
- William Hill supported directly;
- clean event and bookmaker model;
- current odds available on free usage plans;
- BTTS is empirically verified, not merely documented;
- ideal as a market-depth verifier/fallback for selected matches.

Important limitation:
- non-featured markets such as BTTS are event-level and consume precious monthly credits;
- competition catalogue is materially narrower than ElevenVector's global league universe.

Role: `PRIMARY_WH_BTTS_SOURCE` and `SECONDARY_WH_1X2_VERIFIER`.

### 3. UK Odds API — excellent William Hill focus, not free for William Hill

Strengths:
- specialised in UK football bookmakers;
- William Hill supported;
- core markets explicitly include match winner, over/under, BTTS, double chance, draw-no-bet and handicaps;
- very high request rates on paid tiers.

Free limitation:
- free plan provides only 10Bet and BetFred, 300 requests/month;
- William Hill therefore requires a paid tier;
- Starter is £49/month and includes 10 UK bookmakers/core markets.

Role: `PAID_FALLBACK`, not suitable for ElevenVector's £0 target at V1.

### 4. SportsGameOdds — technically strong but free soccer coverage too narrow

Official free Amateur plan:
- William Hill included among nine bookmakers;
- 2,500 objects/month and 10 requests/minute;
- moneylines, totals, live/pregame and broad odds functionality;
- however free league access is limited to eight leagues and soccer is essentially Champions League + MLS in the published free-plan matrix.

Role: `LIMITED_FREE_VERIFIER`.

### 5. Sportmonks Odds / Premium Odds — high quality, economically unsuitable for V1

Sportmonks exposes bookmaker-specific odds and William Hill reference data. Premium Odds covers many bookmakers/markets with fast updates, but pricing is incompatible with the zero-cost V1 objective.

Role: `PREMIUM_FUTURE_OPTION` / quality benchmark.

### 6. Goalserve — broad professional feed, too expensive

William Hill and broad football markets are supported, but published soccer odds pricing is far beyond the V1 cost target.

Role: `ENTERPRISE_FUTURE_OPTION`.

## Canonical provider routing recommendation

Recommended free-tier mesh:

1. **Odds-API.io** — primary William Hill fixture discovery + 1X2 pricing where a current WH event exists.
2. **The Odds API** — BTTS source for user-selected / shortlist matches and independent 1X2 verification where its competition catalogue supports the event.
3. If live William Hill evidence is absent because of provider coverage/timing/quota, keep an eligible ElevenVector fixture as `WH_ASSUMED` rather than dropping it.
4. `WH_UNAVAILABLE` requires positive evidence of bookmaker non-availability and must never be inferred solely from one provider's absence.

## Exact competition identity rule

Bookmaker/provider league filtering must use **exact canonical provider IDs/slugs mapped to ElevenVector competition identities**.

Substring matching is prohibited. During empirical testing, a naive substring filter such as `premier league` or `serie a` incorrectly selected Northern Premier League, women's and U20 events. Production discovery must therefore use exact mapped identifiers only.

This rule is mandatory for:
- daily match-universe construction;
- William Hill filtering;
- odds refresh jobs;
- provider crosswalks;
- coverage auditing.

## Market strategy

Priority:
1. 1X2 / match winner;
2. BTTS Yes/No;
3. Over/Under 2.5.

Current empirical routing:
- Odds-API.io: William Hill `ML`/1X2;
- The Odds API: William Hill `h2h`/1X2 and empirically verified `btts`;
- O/U 2.5 remains to be empirically verified for the chosen free routing.

## Quota strategy

Odds-API.io's observed free allowance is suitable for broad daily WH discovery and 1X2 refreshes, especially with 10-event batching.

The Odds API's 500 monthly credits are much scarcer. It should therefore be demand-driven:
- do not fetch BTTS globally;
- fetch BTTS only when the user selects a match, a match enters a preliminary shortlist, or the final Best Picks process requires it;
- cache odds with provider timestamps and an appropriate TTL.

## Product flow supported by this architecture

1. Highlightly / canonical fixture source builds today's ElevenVector allowlist universe.
2. Odds-API.io overlays William Hill confirmation and 1X2 where available.
3. User browses the day's eligible match cards.
4. User selects a subset, or ElevenVector forms a shortlist using cheap structured features.
5. Only selected/shortlisted fixtures receive deeper William Hill market pulls such as BTTS through The Odds API.
6. Model probabilities are compared with vig-normalized William Hill fair probabilities.
7. Final report ranks actionable selections and preserves data provenance/confidence.

## Remaining Gate 1 odds questions

1. Empirically verify William Hill Over/Under 2.5 on The Odds API and exact one-request cost.
2. Measure Odds-API.io William Hill 1X2 coverage rate across representative large and small allowed leagues.
3. Measure freshness/timestamp behaviour and define cache TTLs.
4. Build exact league/provider crosswalks.
5. Verify fixture identity mapping between Highlightly and both odds providers.
6. Decide whether a second zero-cost source is needed specifically for WH evidence in rare leagues where Odds-API.io has catalogue coverage but no current WH snapshot.
7. Backtest whether William Hill market probability should be used only as benchmark/edge evidence or also as a calibrated model feature.
