# ElevenVector Empirical Coverage Audit

**Status:** Gate 1 — in progress

## Interpretation rule

Provider documentation and catalogue metadata are discovery evidence only. Operational coverage is established only through current-season empirical testing.

The audit distinguishes:

1. **Metadata coverage** — provider-declared capabilities.
2. **Empirical fixture coverage** — what real requests actually return.
3. **Operational coverage** — freshness, completeness, consistency and usefulness at the moments ElevenVector needs the data.

A provider error, authentication/access error, rate limit, unsupported endpoint, successful-empty response and successful-data response are distinct states.

## API-Football findings

API-Football Free exposes broad competition metadata and endpoint documentation, but empirical testing on 2026-08-11 showed that the Free plan does not permit current 2026 season access for the benchmark leagues; the API returned a plan error instructing use of seasons 2022–2024.

Therefore:

- API-Football Free is **not suitable as ElevenVector's primary current-season production feed**.
- It remains potentially useful as a historical/backtest source for seasons available to the free plan.
- Earlier catalogue coverage flags are retained as discovery evidence only and must not be interpreted as current operational availability under the Free plan.

## Highlightly current-season empirical audit

### Status

**Current classification:** `PRIMARY_CURRENT_STRUCTURED_FEED_CANDIDATE`

Highlightly Basic was empirically tested on 2026-08-11 using current 2026 data. The daily matches endpoint returned 161 matches for the date, with the plan response explicitly stating `All data available with current plan.`

A completed current Liga Profesional Argentina fixture was then used for a deep capability audit:

- Fixture ID: `1270595695`
- Unión Santa Fe: `376075`
- Central Córdoba de Santiago: `907099`

The reusable audit harness consumed eight requests for the deep run.

### Verified current capabilities

| Capability | Result | Evidence from sample |
|---|---|---|
| Current 2026 fixture discovery | YES | 161 matches on 2026-08-11 |
| Match detail | YES | venue, referee, forecast, events, predictions, statistics, teams, league, news field |
| Confirmed lineup endpoint | YES | both teams returned formation, substitutes and `initialLineup` structures; exact XI nesting still under inspection |
| Team match statistics | YES | 40 statistics per team in sampled fixture |
| Player box score | YES | 23 players returned for sampled team |
| Player match rating | YES | `matchRating` |
| Minutes played | YES | `minutesPlayed` |
| Starter/substitute state | YES | `isSubstitute` plus lineup endpoint |
| Player position | YES | position available |
| Last five | YES | exactly five matches returned for both sampled teams |
| Player summary | YES | profile, rumours, relatedNews, transfers, marketValue, injuries |
| Player career/competition statistics | YES | perCompetition and perClub |
| Transfer history | YES | club from/to, type, season, transfer date, fee where present, market value at transfer |
| Market-value history | YES | historical value, currency, club, age and recorded date |
| Injury-history field | YES | present on player summary; sampled goalkeeper had zero injury records, so completeness is not yet verified |
| Provider-native prematch/live predictions | YES | benchmark-only field, not ElevenVector core probability source |

### Match-statistical depth verified

The sampled fixture returned 40 team statistics including:

- Expected Goals;
- Expected Assists;
- Big Chances Created;
- possession;
- total/on-target/off-target/blocked shots;
- shots inside/outside the penalty area;
- key passes;
- passes into final third;
- successful/failed/total passes;
- opposition-half and own-half passes;
- crosses and successful crosses;
- long passes and successful long passes;
- dribbles and successful dribbles;
- tackles and successful tackles;
- interceptions;
- aerial duels and successful aerial duels;
- clearances;
- goalkeeper saves;
- corners;
- offsides;
- fouls;
- yellow/red cards.

This is sufficiently rich to support serious team-strength, recent-form and style/context features, subject to cross-league completeness testing.

### Player box-score depth verified

The sampled player box score included:

- goals and assists;
- goalkeeper saves and goals conceded;
- total/successful/failed dribbles and success rate;
- fouls won/committed;
- tackles and interceptions;
- shots on/off target, total shots and accuracy;
- penalty outcomes;
- pass accuracy, successful/failed/total passes and key passes;
- red/yellow/second-yellow cards;
- total/won/lost duels and duel success rate;
- expected assists;
- expected goals;
- expected goals on target;
- expected goals on target conceded;
- expected goals prevented.

This materially strengthens the feasibility of an independently derived **Player Impact Score** rather than relying on market value as a proxy for football strength.

### Player-summary depth verified

The sampled player summary returned:

- current club;
- join date;
- contract expiry;
- preferred foot;
- height;
- full name;
- main/secondary position;
- birth date/place and citizenship;
- ten transfer-history records in the sample;
- transfer type/date/from/to/fee where applicable;
- market value at transfer;
- fourteen historical market-value observations in the sample;
- current/recent market-value observations with recorded dates.

Market value is therefore feasible as a user-facing enrichment and potentially a weak prior/secondary model feature. It must not replace the performance-derived strength model.

### Player season/career statistics verified

The sampled goalkeeper returned 32 `perCompetition` records and seven `perClub` records, including games played, minutes, substitutions, goals, assists, cards, clean sheets and goals conceded where position-appropriate.

An outfield-player sample is still required before declaring offensive player-stat completeness.

## Open Highlightly questions

Before Highlightly can be promoted from candidate to primary source, Gate 1 must still verify:

1. Exact structure and completeness of `initialLineup` — the sampled response showed a list length of five, which may represent formation rows/groups rather than only five players.
2. Timing of confirmed-lineup publication before kickoff.
3. Current squad-wide injury availability, not merely per-player injury history.
4. Injury record fields: reason/type, start date, end/return date and freshness.
5. Suspension/current-ban data and whether return fixture/expiry can be derived reliably.
6. H2H capability.
7. Next-three fixtures across all competitions.
8. Current squad endpoint and squad completeness.
9. Outfield-player season-stat depth.
10. Cross-league consistency across the benchmark universe.
11. Request economics under the 100/day Basic quota.
12. Whether any fields are silently partial despite the Basic tier message.

## Benchmark universe for the next phase

- England — Premier League
- Norway — Eliteserien
- Bulgaria — First League
- Serbia — Super Liga
- Austria — Bundesliga
- Switzerland — Super League
- Türkiye — Süper Lig
- Japan — J1 League
- South Korea — K League 1
- China — Super League
- Brazil — Serie A
- Argentina — Liga Profesional
- Uruguay — Primera División
- Bolivia — Primera División

For every provider and league, the audit must measure current fixtures, last five, H2H, next three, squad, player stats, lineups, match stats, availability, suspensions, transfers, market value, venue/location, freshness and request cost.

## Gate 1 rule

No league receives a final operational A/B/C/D grade until repeated empirical tests are complete. No provider becomes a production source merely because a field exists in one successful sample.
