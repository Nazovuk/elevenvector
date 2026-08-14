# M13.12 Evidence Mapping and Decision Readiness Recovery

Production evidence was audited and replayed on 2026-08-14 from 15 retained
Highlightly `statistics` responses. The replay used no provider transport,
made no network request, consumed no quota and cost GBP 0.00.

## Closed-world result

The original 1,035 rows classify as follows. Percentages use 1,035 as the
denominator.

| Class | Rows | Percent | Finding |
|---|---:|---:|---|
| A canonical and consumed | 244 | 23.57% | 218 unambiguous M4 rows plus 26 tackle rows selected through the old collision |
| B canonical, excluded by M4 | 174 | 16.81% | cards, corners, fouls, offsides, saves and red cards |
| C safe missing canonical aliases | 84 | 8.12% | total, successful and failed passes |
| D team orientation or identity failure | 0 | 0.00% | both provider team IDs reconciled for every fixture |
| E malformed or unsupported value | 0 | 0.00% | all 1,035 values parsed numerically |
| F duplicate or redundant evidence | 26 | 2.51% | second tackle label collapsed into the same old canonical key |
| G deliberately irrelevant or unsupported | 507 | 48.99% | no declared V1 feature with sufficiently exact semantics |

The 591 previously unmapped rows therefore decompose into 84 safe alias gaps
(14.21%) and 507 deliberately unsupported rows (85.79%). No part was caused by
team orientation, malformed values or missing retained payloads.

The raw-row mapping rate moved from 444/1,035 (42.90%) to 528/1,035
(51.01%). The primary closed-world metric moved from 418/528 (79.17%)
semantically usable rows to 528/528 (100%). Append-only storage retained the
old evidence: physical cohort rows moved from 1,035 to 1,171 and physically
canonical rows from 444 to 580. The effective latest-name view contains 528
canonical and 507 deliberately unmapped rows.

## Complete provider metric inventory

All rows are team-oriented. `count` means a per-team match count; `proportion`
means a 0-1 share in the observed cohort.

| Raw name | Normalized name | Rows | Canonical before -> after | Unit | M4/FEQ status |
|---|---|---:|---|---|---|
| Corners | corners | 30 | corners -> corners | count | canonical, excluded |
| Offsides | offsides | 30 | offsides -> offsides | count | canonical, excluded |
| Possession | possession | 30 | possession -> possession | proportion | M4 and FEQ process |
| Yellow cards | yellowcards | 30 | yellow_cards -> yellow_cards | count | canonical, excluded |
| Attacks | attacks | 28 | unmapped -> unmapped | count | vague, ignored |
| Blocked shots | blockedshots | 28 | blocked_shots -> blocked_shots | count | M4 shot total |
| Failed passes | failedpasses | 28 | unmapped -> passes_failed | count | exact pass reconciliation |
| Fouls | fouls | 28 | fouls -> fouls | count | canonical, excluded |
| Free Kicks | freekicks | 28 | unmapped -> unmapped | count | ignored |
| Goal Kicks | goalkicks | 28 | unmapped -> unmapped | count | ignored |
| Goalkeeper saves | goalkeepersaves | 28 | goalkeeper_saves -> goalkeeper_saves | count | canonical, excluded |
| Red cards | redcards | 28 | red_cards -> red_cards | count | canonical, excluded |
| Shots off target | shotsofftarget | 28 | shots_off_target -> shots_off_target | count | M4 shot total |
| Shots on target | shotsontarget | 28 | shots_on_target -> shots_on_target | count | M4 and FEQ process |
| Shots outside penalty area | shotsoutsidepenaltyarea | 28 | unmapped -> unmapped | count | undeclared split, ignored |
| Shots within penalty area | shotswithinpenaltyarea | 28 | unmapped -> unmapped | count | undeclared split, ignored |
| Successful passes | successfulpasses | 28 | unmapped -> passes_successful | count | exact pass reconciliation |
| Throw-Ins | throwins | 28 | unmapped -> unmapped | count | ignored |
| Total passes | totalpasses | 28 | unmapped -> passes_total | count | exact pass reconciliation |
| Shots accuracy | shotsaccuracy | 27 | unmapped -> unmapped | proportion | redundant provider ratio, ignored |
| Aerial Duels | aerialduels | 26 | unmapped -> unmapped | count | undeclared, ignored |
| Backward Passes | backwardpasses | 26 | unmapped -> unmapped | count | undeclared, ignored |
| Big Chances Created | bigchancescreated | 26 | big_chances_created -> same | count | M4 process |
| Clearances | clearances | 26 | unmapped -> unmapped | count | undeclared, ignored |
| Crosses | crosses | 26 | unmapped -> unmapped | count | undeclared, ignored |
| Dribbles | dribbles | 26 | unmapped -> unmapped | count | undeclared, ignored |
| Interceptions | interceptions | 26 | interceptions -> same | count | M4 process |
| Key Passes | keypasses | 26 | key_passes -> same | count | M4 and FEQ process |
| Long Passes | longpasses | 26 | unmapped -> unmapped | count | undeclared, ignored |
| Passes Into Final Third | passesintofinalthird | 26 | passes_into_final_third -> same | count | M4 process |
| Passes Opposition Half | passesoppositionhalf | 26 | unmapped -> unmapped | count | undeclared, ignored |
| Passes Own Half | passesownhalf | 26 | unmapped -> unmapped | count | undeclared, ignored |
| Successful Aerial Duels | successfulaerialduels | 26 | unmapped -> unmapped | count | undeclared, ignored |
| Successful Crosses | successfulcrosses | 26 | unmapped -> unmapped | count | undeclared, ignored |
| Successful Dribbles | successfuldribbles | 26 | unmapped -> unmapped | count | undeclared, ignored |
| Successful Long Passes | successfullongpasses | 26 | unmapped -> unmapped | count | undeclared, ignored |
| Successful Tackles | successfultackles | 26 | tackles -> tackles_successful | count | M4 process correction |
| Tackles | tackles | 26 | tackles -> tackles_total | count | exact total, retained for provenance |

The pass aliases are safe because all 28 team-fixture triplets satisfy
`total = successful + failed` exactly. Successful tackles are safe because all
26 paired rows satisfy `successful <= total`. All 15 possession side pairs sum
to exactly one. No fuzzy alias, percentage inference or provider-name guess is
used.

## Fifteen-fixture completeness

Counts are per side and refer to distinct effective canonical keys.

| Historical fixture | Before home/away | After home/away | Process status |
|---|---:|---:|---|
| Sarre Union - Sochaux | 5 / 5 | 5 / 5 | partial; possession only |
| Sochaux - Stade Bethunois | 9 / 9 | 12 / 12 | partial; possession and shots on target, no key passes |
| Saint-Etienne - Dunkerque | 15 / 15 | 19 / 19 | complete three-key FEQ process input |
| RED Star - Guingamp | 15 / 15 | 19 / 19 | complete |
| Reims - Nancy | 15 / 15 | 19 / 19 | complete |
| Boulogne - Dunkerque | 15 / 15 | 19 / 19 | complete |
| Montpellier - Clermont | 15 / 15 | 19 / 19 | complete |
| Pau - Nancy | 15 / 15 | 19 / 19 | complete |
| Rodez - Saint-Etienne | 15 / 15 | 19 / 19 | complete |
| Dunkerque - Grenoble | 15 / 15 | 19 / 19 | complete |
| Laval - Boulogne | 15 / 15 | 19 / 19 | complete |
| Clermont - Guingamp | 15 / 15 | 19 / 19 | complete |
| Nancy - Dunkerque | 15 / 15 | 19 / 19 | complete |
| RED Star - Montpellier | 15 / 15 | 19 / 19 | complete |
| Reims - Pau | 15 / 15 | 19 / 19 | complete |

## Five targeted upcoming fixtures

M4 now consumes the recovered rows. FEQ uses its unchanged 70 floor and
unchanged history/process/schedule weights.

| Upcoming fixture | FEQ before -> after | H / P / S after | Class/route after | Result |
|---|---:|---:|---|---|
| Reims - Dunkerque | 46.703010 -> 88.808273 | 83.91 / 100 / 75 | MODEL_BROAD / unavailable | crossed 70; no Broad artifact |
| RED Star - Sochaux | 57.795674 -> 57.795674 | 42.59 / 50 / 100 | MODEL_BASIC / team-specific | below 70; Sochaux depth remains insufficient |
| Nancy - Montpellier | 51.429888 -> 93.535151 | 82.45 / 100 / 100 | MODEL_BROAD / unavailable | crossed 70; no Broad artifact |
| Saint-Etienne - Clermont | 40.292789 -> 82.398052 | 66.51 / 100 / 75 | MODEL_BROAD / unavailable | crossed 70; no Broad artifact |
| Guingamp - Boulogne | 46.161502 -> 88.266766 | 68.15 / 100 / 100 | MODEL_BROAD / unavailable | crossed 70; no Broad artifact |

The FEQ blocker distribution changed from history 36, team process 43,
schedule 39 to history 36, team process 39, schedule 39. The team-process
failure was a reader defect: old and new methodology rows were grouped by
canonical key before the latest exact provider name was selected. That caused
otherwise complete shots/possession/key-pass evidence to be rejected. The
remaining 39 are genuine sample-depth or missing-key cases under effective
sample size >= 2.

Schedule `43/43` meant that a feature snapshot existed, not that both sides had
complete rest and next-fixture evidence. The FEQ component requires both. In
the final snapshots, next-match days are absent for 39 home sides and 37 away
sides; rest is absent for 7 home and 5 away sides. This explains the unchanged
39 blockers without acquisition.

History FEQ is not the Last-5 count. It is recency-weighted effective sample
size scaled to eight effective matches, on local canonical official
cross-competition results. All existing local results are already included;
36 fixtures still have at least one side below full history quality.

## Forecast, decision and funnel result

Fresh forecast coverage changed from 33/43 to 29/43: 20 team-specific and 9
pooled. The original ten unavailable fixtures remain nine
`TEAM_HISTORY_UNAVAILABLE` plus Sheffield United - Birmingham as
`ARTIFACT_SCOPE_INCOMPATIBLE`. Four newly Broad Ligue 2 snapshots (Reims,
Nancy, Saint-Etienne and Guingamp fixtures above) have no governed Broad
artifact. Older Basic predictions are now explicitly excluded when newer
feature evidence exists.

All 43 decisions remain `PASS_DATA`. Reasons changed from
`FEATURE_QUALITY_LOW: 33, PREDICTION_INCOMPATIBLE: 10` to
`FEATURE_QUALITY_LOW: 29, PREDICTION_INCOMPATIBLE: 14`. No WATCH or CANDIDATE
was manufactured.

The final existing-policy funnel is:

1. A governed fixtures: 43
2. B fresh forecast: 29
3. C forecast plus useful both-team history: 14
4. D forecast plus admissible William Hill: 1
5. E preceding gates plus comparison: 1
6. F fresh forecast with sufficient football evidence: 0
7. G full current M9 package: 0

Production remains `NO_CHAMPION`. The replay appended 136 corrected statistics
rows and then proved idempotency with a second replay that appended zero.
Production database size moved from 27,443,200 to 28,696,576 bytes. No usage
ledger row was added during recovery. System forecast and team-specific
coverage are calculated live against the latest feature snapshot so a prior
product-refresh run cannot reintroduce stale forecast counts.
