# Highlightly Capability Profile

**Status:** Gate 1 empirical profile — current-season candidate
**Date:** 2026-08-11
**Plan tested:** BASIC
**Classification:** `PRIMARY_CURRENT_STRUCTURED_FEED_CANDIDATE`

## Current-season proof

Highlightly Basic returned current 2026 fixtures and a current completed Liga Profesional Argentina fixture. The deep sample used:

- Fixture `1270595695`
- Unión Santa Fe `376075`
- Central Córdoba de Santiago `907099`

## Confirmed lineup capability

The lineup response is fully structured and formation-aware.

Sample home team:

- Formation: `4-1-3-2`
- `initialLineup` contains five nested formation rows: 1 goalkeeper, 4 defenders, 1 holding midfielder, 3 midfielders and 2 forwards.
- Total starters reconstructed from the nested rows: **11**.
- Substitutes returned: **12**.

Sample away team:

- Formation: `4-2-3-1`
- `initialLineup` contains five nested formation rows: 1 goalkeeper, 4 defenders, 2 midfielders, 3 midfielders/attackers and 1 forward.
- Total starters reconstructed from the nested rows: **11**.
- Substitutes returned: **12**.

Therefore confirmed XI structure is empirically verified for this sample. Operational timing before kickoff remains to be measured separately.

## Team match-statistical depth

Sampled match returned 40 statistics per team, including:

- Expected Goals;
- Expected Assists;
- Big Chances Created;
- possession;
- shots on/off target, blocked shots and shot locations;
- passing totals and accuracy proxies;
- key passes and final-third entries;
- crosses, long passes and success counts;
- dribbles;
- tackles;
- interceptions;
- aerial duels;
- clearances;
- goalkeeper saves;
- corners;
- offsides;
- fouls and cards.

This is sufficient for a serious team-performance feature layer if cross-league completeness remains strong.

## Player match-statistical depth

Sample player box score exposes high-level metadata and a detailed statistics object including:

- match rating;
- minutes played;
- starter/substitute state;
- position/captain status;
- goals/assists;
- goalkeeper saves/goals conceded where relevant;
- dribbles;
- fouls won/committed;
- tackles/interceptions;
- shot volume/accuracy;
- penalties;
- pass counts/accuracy/key passes;
- disciplinary cards;
- duels and duel success;
- xG;
- xA;
- xG on target;
- xGOT conceded;
- xG prevented.

This is strong enough to support an independently derived Player Impact model, subject to position-specific normalisation and repeated cross-league tests.

## Player summary and career data

Sample player: Matías Lisandro Mansilla.

Profile includes current club, joined date, contract expiry, preferred foot, height, position, birth data and citizenship.

Transfer history sample contained ten records with:

- from/to clubs;
- transfer type;
- season;
- transfer date;
- fee where applicable;
- market value at transfer.

Market-value history sample contained fourteen observations with:

- value;
- currency;
- club;
- age;
- recorded date.

Player statistics contained 32 per-competition records and seven per-club records in the sampled goalkeeper profile, including appearances, minutes, cards and position-relevant outputs.

## Injury finding

The player-summary schema includes an `injuries` list. The sampled goalkeeper returned an empty list.

Therefore:

- injury-history **schema availability is verified**;
- current injury coverage and completeness are **not verified**;
- an empty injury list must never be interpreted as proof that a team has no unavailable players;
- current squad-wide availability requires further empirical testing and likely official/news evidence augmentation.

## H2H and team schedule documentation

Highlightly's current official football API documentation exposes a `head-2-head` endpoint requiring `teamIdOne` and `teamIdTwo`, returning up to the last ten meetings.

The general `matches` endpoint supports home/away team IDs, date, league, season and other filters. ElevenVector still needs to verify the most quota-efficient method for deriving the next three official fixtures across all competitions for a team.

The documentation also exposes `teams/statistics/{id}` with a required `fromDate`, returning total/home/away team records by league and season. This is relevant for home/away strength modelling and should be empirically tested.

## Remaining blockers before promotion to primary source

1. Confirmed-XI **timing** before kickoff across multiple leagues.
2. Squad/current roster endpoint completeness.
3. Current injury availability across whole squads.
4. Injury reason/start/end/return-date field completeness using players with known injury histories.
5. Current suspension/ban handling and return derivation.
6. H2H empirical result quality.
7. Next-three fixtures across all competitions and request economics.
8. Team statistics endpoint, especially home/away split quality.
9. Outfield-player season-stat depth.
10. Cross-league consistency across the full benchmark universe.
11. Daily request-budget simulation under the 100-request BASIC limit.
12. Freshness and silent-partial-data behaviour.

## Modelling implications already supported

Provided cross-league validation succeeds, Highlightly can potentially supply the raw data needed for:

- opponent-adjusted recent form;
- xG/xA-based team form;
- home/away attack and defence features;
- player recent-match impact;
- player season/career priors;
- expected-XI strength;
- confirmed-XI delta;
- transfer/regime-change context;
- squad-value enrichment;
- fixture/event context;
- provider-native prediction benchmarking.

Provider-native predictions remain benchmark evidence only and must not become ElevenVector's core probability generator.
