# ElevenVector Empirical Coverage Audit

**Status:** Gate 1 — in progress
**Evidence date:** 2026-08-11

## Important interpretation rule

Provider marketing claims and metadata are discovery evidence only. ElevenVector requires empirical current-season testing before a provider/league/capability is trusted.

The audit distinguishes:

1. **Metadata coverage** — provider-declared flags or documentation.
2. **Empirical fixture coverage** — what real current-season fixture/team/player requests return.
3. **Operational coverage** — freshness, completeness, consistency and quota behaviour at the moments ElevenVector needs the data.

A provider error, authentication/access failure, rate limit, successful-empty response and successful-data response are distinct states. Empty must never be silently interpreted as unsupported or absent.

---

# API-Football findings

## Catalogue/metadata

API-Football exposes broad competition metadata and many target top flights. Its current metadata showed strong structured coverage for leagues such as Eliteserien, J1, K League 1, China Super League, Brazil Serie A, Argentina Liga Profesional, Serbia Super Liga, Switzerland Super League and Austria Bundesliga, with injury coverage varying sharply by league.

However, live empirical testing established a decisive limitation of the Free plan:

> Current 2026 seasons are not accessible on the Free tier; attempted current-season fixture requests returned a plan error instructing use of seasons 2022–2024.

Therefore API-Football Free is **not eligible as ElevenVector's primary current-season production feed**.

### Current role

- Historical research/backtesting candidate: YES.
- Current-season primary provider: NO on Free tier.
- Current-season verifier: NO on Free tier unless plan rules change.

This finding supersedes any earlier assumption that 100 requests/day alone was the binding Free-tier constraint.

---

# Highlightly findings

## Free/Basic current-season access

A live Basic-tier request for 2026-08-11 returned 161 current fixtures and explicitly reported:

- tier: BASIC;
- message: "All data available with current plan."

This empirically proves current-season 2026 fixture access on the Basic plan.

## Full capability audit — Argentina Liga Profesional

Sample completed top-flight fixture:

- Match ID: `1270595695`
- Competition: Liga Profesional Argentina 2026
- Home: Unión Santa Fe (`376075`)
- Away: Central Cordoba de Santiago (`907099`)
- Sample player ID selected from box score: `9540692`

A reproducible audit run consumed 8 requests and returned HTTP 200 / `SUCCESS_DATA` for every tested capability.

| Capability | Empirical result | Notes |
|---|---|---|
| Current match detail | YES | Venue, referee, forecast, events, provider predictions, statistics, teams, league, news fields present |
| Confirmed lineups | YES | Dedicated `/lineups/{matchId}` returned homeTeam and awayTeam data |
| Team match statistics | YES | Two teams returned; sampled team exposed 40 statistics |
| Player box score | YES | Two teams returned; sampled team exposed 23 player records |
| Player rating | YES | `matchRating` present |
| Minutes played | YES | `minutesPlayed` present |
| Position | YES | Present |
| Starter/substitute state | YES | `isSubstitute` present |
| Home last five | YES | Exactly five matches returned |
| Away last five | YES | Exactly five matches returned |
| Player summary | YES | Returned profile, rumours, relatedNews, transfers, marketValue, injuries |
| Player statistics | YES | Returned perCompetition and perClub structures |
| Transfer history capability | YES at field level | Present in live player summary; completeness still to be audited |
| Market-value capability | YES at field level | Present in live player summary; completeness/currency still to be audited |
| Injury-history capability | YES at field level | Present in live player summary; current-availability usefulness still to be audited |
| Provider-native prematch/live prediction fields | YES | Benchmark-only; never ElevenVector source of truth |
| Venue/referee/forecast | YES | Useful enrichment/context candidates |
| Match news | FIELD PRESENT | Empty in sampled fixture; operational usefulness unknown |

## Important distinction: field existence vs operational usefulness

The current Highlightly audit establishes that `transfers`, `marketValue` and `injuries` are available in the player summary schema and returned on the Basic plan. It does **not yet prove** that:

- every target league/player has complete transfer history;
- market values are current enough for UI use;
- injury records reliably identify who is unavailable for the next match;
- expected return dates are populated consistently;
- suspensions are modelled with sufficient expiry/return detail;
- squad-wide availability can be obtained without prohibitively many per-player requests.

Those are separate Gate 1 questions.

## Transport finding

Python `urllib.request` calls to Highlightly were blocked by Cloudflare with `error code: 1010`, while equivalent `curl` requests succeeded. The research audit harness therefore uses curl transport. This is an audit-tooling finding only and does not predetermine the future production HTTP client.

## Current Highlightly status

Highlightly is promoted to:

**PRIMARY_CURRENT_STRUCTURED_FEED_CANDIDATE**

but is not yet frozen as the production source of truth.

Remaining blockers before that decision:

1. Cross-league empirical coverage across the 14 benchmark leagues.
2. Current injury/availability completeness and freshness.
3. Suspension representation and expiry/return semantics.
4. Transfer-history completeness.
5. Market-value freshness/coverage.
6. Next-three fixtures across all competitions.
7. H2H behaviour.
8. Squad/current-roster acquisition path and request cost.
9. Confirmed-lineup timing in live pre-match operation.
10. Basic-tier quota economics across a full match day.

---

# Earlier API-Football metadata observations retained for historical context

The following target top flights advertised relatively strong structured metadata before the Free-plan current-season limitation was discovered:

| Competition | API-Football ID | Fixture stats | Player stats | Lineups | Injuries | Odds |
|---|---:|---:|---:|---:|---:|---:|
| Norway — Eliteserien | 103 | Yes | Yes | Yes | Yes | Yes |
| Japan — J1 League | 98 | Yes | Yes | Yes | No | Yes |
| South Korea — K League 1 | 292 | Yes | Yes | Yes | No | Yes |
| China — Super League | 169 | Yes | Yes | Yes | No | Yes |
| Brazil — Serie A | 71 | Yes | Yes | Yes | Yes | Yes |
| Argentina — Liga Profesional | 128 | Yes | Yes | Yes | No | Yes |
| Serbia — Super Liga | 286 | Yes | Yes | Yes | No | Yes |
| Switzerland — Super League | 207 | Yes | Yes | Yes | No | Yes |
| Austria — Bundesliga | 218 | Yes | Yes | Yes | No | Yes |
| Colombia — Primera A | 239 | Yes | Yes | Yes | No | Yes |
| Chile — Primera División | 265 | Yes | Yes | Yes | No | Yes |
| Peru — Primera División | 281 | Yes | Yes | Yes | No | Yes |
| Ecuador — Liga Pro | 242 | Yes | Yes | Yes | No | Yes |
| Bolivia — Primera División | 344 | Yes | Yes | Yes | No | Yes |

These flags may still be useful for historical API-Football backtesting design, but they no longer support a Free-tier current-feed decision.

---

# Next empirical stage

## Stage A — Highlightly depth on the sampled Argentina fixture/team/player

Inspect live payload completeness for:

- lineup structure and starters/bench/coaches;
- all 40 team-statistic names;
- player box-score metric depth;
- player-summary transfer entries;
- market-value entries and dates/currency;
- injury entries, dates, reason/type and return semantics;
- player statistics perCompetition/perClub.

This stage should reuse already downloaded raw files wherever possible and consume no requests when inspection alone is sufficient.

## Stage B — Missing capabilities

Empirically identify and test the lowest-request path for:

- H2H;
- next three across all competitions;
- current squad/roster;
- squad-wide injuries/availability;
- suspensions and return date/fixture;
- confirmed-lineup timing before kickoff.

## Stage C — Cross-league benchmark

Run the same capability methodology across:

- England Premier League;
- Norway Eliteserien;
- Bulgaria First League;
- Serbia Super Liga;
- Austria Bundesliga;
- Switzerland Super League;
- Türkiye Süper Lig;
- Japan J1 League;
- South Korea K League 1;
- China Super League;
- Brazil Serie A;
- Argentina Liga Profesional;
- Uruguay Primera División;
- Bolivia Primera División.

## Stage D — Secondary-provider comparison

Apply the same evidence model to:

- football-data.org;
- TheSportsDB.

Their expected roles are verifier/fallback/metadata rather than assumed primary, but this must be empirically measured.

---

# Gate 1 rule

No provider or league receives a final production role or A/B/C/D operational grade until empirical capability, freshness, completeness and request-cost testing is complete.
