# ElevenVector Odds Provider Research

**Status:** Gate 1 research — current as of 2026-08-11

## Objective

Find the best low/no-cost bookmaker-odds source for ElevenVector, with William Hill UK as the primary bookmaker of interest and 1X2 plus BTTS as the priority markets.

The odds provider is an overlay on the canonical ElevenVector fixture universe. It does not define which competitions enter the product.

## Provider ranking

### 1. The Odds API — verified working, current primary candidate

Empirical result on 2026-08-11:
- William Hill J League 1X2 data returned successfully;
- 8 William Hill-priced events were observed from 10 events in the response;
- one `h2h` request consumed exactly one monthly usage credit;
- free account quota observed: 500 credits/month.

Strengths:
- William Hill supported directly;
- clean event and bookmaker model;
- free `/sports` and `/events` discovery endpoints;
- current odds available on free usage plans;
- BTTS is an officially supported soccer market key (`btts`).

Important limitation:
- BTTS and other non-featured markets must be requested event-by-event through `/events/{eventId}/odds`;
- usage cost is the number of unique markets returned multiplied by regions requested;
- competition catalogue is materially narrower than ElevenVector's global league universe.

Role: `PRIMARY_WH_OVERLAY_CANDIDATE`.

### 2. Odds-API.io — strongest alternative to test next

Official current claims:
- 265+ bookmakers including William Hill;
- 12,000+ leagues / broad global football catalogue;
- 500+ market types including Both Teams To Score;
- free plan: 2 recreational bookmakers, 100 requests/hour, 500 requests/day;
- free bookmakers can be changed according to provider guidance;
- pre-match odds available on the free tier;
- `/v3/odds` accepts bookmaker filtering and examples explicitly use William Hill;
- multi-odds workflow can fetch up to 10 events at once according to provider guidance.

This provider could solve two weaknesses of The Odds API simultaneously: broader small-league coverage and much larger free request budget.

Unverified critical question: whether William Hill is actually selectable/usable under the free two-recreational-bookmaker allowance for this account. Marketing/docs show William Hill support but do not conclusively prove free-plan eligibility. This must be empirically tested before architectural reliance.

Role: `SECONDARY_WH_OVERLAY_CANDIDATE`, potentially promotable to primary if empirical coverage is superior.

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

Paid Rookie expands football and bookmaker coverage but starts at $99/month.

Role: `LIMITED_FREE_VERIFIER` or future paid option, not sufficient for the canonical global league universe.

### 5. Sportmonks Odds / Premium Odds — high quality, economically unsuitable for V1

Sportmonks exposes bookmaker-specific odds and its examples/reference data include William Hill. Premium Odds Feed covers 120+ bookmakers and 42 markets with approximately one-minute updates and odds-history support.

Pricing makes it unsuitable for the zero-cost objective:
- Premium Odds Lite: €129/month;
- Premium Odds Pro: €199/month;
- underlying Football API subscription may also be relevant depending on use.

Role: `PREMIUM_FUTURE_OPTION` / quality benchmark.

### 6. Goalserve — broad professional feed, too expensive

Official football offering:
- William Hill among supported bookmakers;
- 300+ football leagues and 50+ pregame markets;
- low-latency professional odds feed.

Published Soccer Pregame Odds pricing starts at $250/month.

Role: `ENTERPRISE_FUTURE_OPTION`, rejected for current cost target.

## Current architecture conclusion

No single odds provider should be mandatory for ElevenVector.

Recommended provider mesh:
1. The Odds API — verified William Hill source where its competition catalogue supports the fixture.
2. Odds-API.io — empirically test next, especially for missing small leagues and free BTTS economics.
3. If neither exposes reliable William Hill evidence for an allowed fixture, retain the fixture as `WH_ASSUMED` rather than dropping it.
4. Paid sources remain optional future upgrades and must not be required for V1.

## Market strategy

Priority:
1. 1X2 / match winner;
2. BTTS Yes/No;
3. Over/Under 2.5.

For The Odds API:
- league-level 1X2 can be fetched efficiently with `h2h`;
- BTTS is an additional market and is fetched one event at a time;
- event discovery itself is free;
- event odds cost equals unique markets actually returned × requested regions.

Therefore a practical free-tier strategy is:
- fetch/cached 1X2 only for the day's supported allowlist competitions;
- fetch BTTS only for user-selected matches or preliminary shortlist matches;
- do not fetch BTTS globally.

For Odds-API.io, empirical testing should determine whether one event request can return 1X2 + BTTS + totals for William Hill without per-market credit multiplication, which could make it materially cheaper for ElevenVector.

## Next empirical tests

1. Test The Odds API BTTS on one already-known J League William Hill event and inspect exact quota cost.
2. Obtain/use an Odds-API.io free API key and verify:
   - William Hill free-tier eligibility;
   - event catalogue coverage for Bulgaria, Serbia, Switzerland, Uruguay and Bolivia;
   - 1X2;
   - BTTS;
   - Over/Under 2.5;
   - request cost and batching;
   - timestamps/freshness.
3. Compare fixture identity/mapping against Highlightly.
4. Only after these tests freeze the William Hill provider routing policy.
