# ElevenVector V1 Reduced Player-Impact Specification

**Status:** Pre-freeze trainable specification

## Objective

Provide a robust player/XI adjustment that works with limited free-tier data and does not depend on possession-sequence RAPM or expensive proprietary feeds.

## 1. V1 principle

V1 player impact is deliberately conservative. It estimates replacement-sensitive attacking/defensive contribution with strong shrinkage and clear uncertainty. Richer PI/RAPM models remain challengers.

## 2. Role groups

Canonical V1 roles:
- GK;
- CB;
- FB/WB;
- DM;
- CM;
- AM/W;
- ST.

Fallback to broader positions when provider role quality is weak.

## 3. Core evidence

Where available use:
- minutes;
- starts;
- goals excluding penalties where identifiable;
- assists;
- xG/xA;
- shots/on-target;
- key passes;
- expected goals prevented / GK evidence;
- cards only for availability risk, not quality bonus;
- team/opponent strength during minutes;
- role.

Missing advanced fields activate reduced channels rather than zero values.

## 4. Participation baseline

For every player calculate recency-weighted effective minutes and role share.

`w_m = exp(-ln(2)*age_days/half_life_player)`

`EffMin_j = sum_m w_m * minutes_jm`

Participation reliability increases with `EffMin` and shrinks toward role prior when sparse.

## 5. Bottom-up attacking signal

Rich-data candidate raw components per 90:
- non-penalty xG;
- xA;
- key-pass/shot-creation proxy;
- goal/assist residuals only with shrinkage.

Reduced-data candidate:
- non-penalty goals if known;
- assists;
- shots/SOT where available;
- role-adjusted team scoring contribution.

All rates are opponent/team-context adjusted where feasible and standardised within competition-role.

## 6. Defensive signal

V1 defensive player quality is intentionally conservative because event counts are role/system dependent.

Candidate evidence:
- interceptions/tackles/duels where available;
- team defensive residual during player's minutes only when timestamp-safe and sample sufficient;
- CB/FB/DM role prior;
- no universal 'more tackles = better defender' assumption.

If evidence is weak, defensive player delta is heavily shrunk toward zero/role prior.

## 7. Goalkeeper signal

Preferred hierarchy:
1. xGOT prevented / goals prevented if available;
2. save-performance residual adjusted for shots faced where defensible;
3. starts/minutes and team-level heavily shrunk GK prior.

Raw save percentage alone cannot create a large V1 GK delta.

## 8. Shrinkage

For any player component `z`:

`kappa_j = EffMin_j / (EffMin_j + prior_minutes)`

`z_shrunk_j = kappa_j*z_observed_j + (1-kappa_j)*z_role_prior`

`prior_minutes` is selected from the training search protocol.

More sophisticated empirical-Bayes formulation may replace this if it wins out of sample while retaining equivalent semantics.

## 9. Standardised impact units

Player components are expressed initially in standardised competition-role units. Mapping to team goal intensity is learned via `DeltaXI` coefficients; do not claim player values directly equal goals per match unless validated by a model with that unit.

## 10. XI baseline

For each team:

`XI_baseline = recency-weighted actual personnel composition across matches underlying current team state`

Do not use theoretical best XI.

## 11. Fixture XI expectation

For each player:

`minute_share_j = E[minutes_j]/90`

Aggregate role-aware expected XI components:

`XI_attack = sum minute_share_j * PI_attack_j`

`XI_defence = sum minute_share_j * PI_defence_j`

`XI_GK = expected goalkeeper component`

Then:

`DeltaXI = XI_fixture - XI_baseline`

## 12. Replacement logic

Absence loss is relative to likely replacement:

`Loss_j = PI_j - E[PI_replacement]`

The expected-XI calculation handles simultaneous replacements. Do not separately subtract the star's full value after already computing fixture XI.

## 13. Availability confidence

V1 distinguishes:
- confirmed out/suspended;
- confirmed available;
- probable;
- questionable/uncertain;
- unknown.

Probable/questionable are mapped into start/availability probabilities only through calibrated historical/live models; no permanent arbitrary `75%/50%` constants are canonical.

Until enough timestamp-safe history exists, uncertain availability primarily widens confidence and scenario range rather than forcing strong probability shifts.

## 14. V1 low-data behaviour

When player box/advanced player stats are absent:
- retain minutes/start hierarchy if available;
- use role/participation prior;
- estimate replacement hierarchy from recent lineups;
- keep `DeltaXI` conservative;
- lower player evidence quality;
- never fabricate advanced player ratings.

## 15. New/signing/returning players

Sparse/new player impact shrinks to translated role prior. Return from injury affects expected start/minutes first; long-run player quality is not permanently reduced without evidence.

## 16. Interaction limits

V1 does not include arbitrary player chemistry interactions. Only pre-specified role-balance interactions may enter as research challengers after sufficient sample.

## 17. Model entry

V1 feature-augmented goal model receives a small set of personnel deltas, e.g.:
- `DeltaXI_attack`;
- `DeltaXI_defence`;
- `DeltaXI_GK`;
- lineup uncertainty/entropy as confidence feature rather than direct bonus.

Coefficients are learned and regularised.

## 18. Ablation gate

Compare:
- goal model without player/XI delta;
- with reduced V1 delta;
- confirmed-XI subset;
- pre-XI subset;
- rich vs basic coverage.

If reduced PI does not add robust out-of-sample value, keep it explanatory/confidence-only until improved.

## 19. Cost rule

All PI aggregation and shrinkage run locally from cached structured data. Per-player paid AI/API enrichment is prohibited by default. Deep player research is selective and only for decision-critical unresolved evidence after cost preflight.
