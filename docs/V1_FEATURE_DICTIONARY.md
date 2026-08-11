# ElevenVector V1 Feature Dictionary

**Status:** Pre-freeze canonical V1 feature specification

## Purpose

Define exactly which features V1 may consume, their units, ownership, availability class and modelling role. No V1 model may introduce an undeclared feature without updating this specification and re-running evaluation.

## 1. General rules

- Every feature is derived from timestamp-safe canonical evidence.
- Missing values retain explicit missingness state; no silent zero-filling.
- Features are separated into baseline, broad/rich, player/XI, context and market domains.
- Target William Hill odds are never intrinsic-model features.
- Display-only features may exist without model influence.
- Every feature has a canonical unit and sign convention.

## 2. Fixture identity and structure

### `fixture.home_indicator`
- type: binary
- unit: 0/1
- owner: canonical fixture
- role: generative/direct baseline
- note: neutral venue sets both team-specific home effects to zero; generic neutral handling is separate.

### `fixture.neutral_venue`
- type: binary
- unit: 0/1
- role: context modifier

### `fixture.days_to_kickoff_from_prediction`
- type: continuous
- unit: days
- role: stage/freshness diagnostics, not football strength directly unless validated

### `fixture.competition_type`
- categorical: league/cup/continental/qualifier/friendly where supported
- role: stratification/context prior

### `fixture.stage`
- categorical/ordinal where deterministically available
- examples: regular season, playoff, knockout R16, quarter-final, semi-final, final

## 3. Core result-strength features

### `team.elo_state`
- continuous latent score
- unit: model points, centred by competition/global scale
- owner: result-strength model
- role: challenger, sparse-team prior, opponent adjustment
- prohibited use: uncontrolled duplicate additive term beside attack/defence state

### `team.elo_uncertainty`
- continuous
- unit: model-scale standard deviation or equivalent

### `team.attack_state`
- continuous latent log-goal contribution
- unit: log intensity
- sign: higher = stronger attack

### `team.defence_state`
- continuous latent log-goal suppression contribution
- unit: log intensity
- sign: higher = stronger defence; equation must subtract opponent defence consistently

### `team.attack_uncertainty`
### `team.defence_uncertainty`
- latent-state uncertainty

## 4. Competition environment

### `competition.goal_rate_home`
### `competition.goal_rate_away`
- continuous
- unit: expected goals per team-match environment, estimated only from past data
- role: baseline intensity environment

### `competition.home_advantage_log`
- continuous
- unit: log intensity
- role: generic home effect

### `competition.draw_base_rate`
- descriptive/prior feature; not blindly additive to score model

### `competition.strength_translation`
- continuous prior for cross-league/promoted-team translation
- role: sparse/cross-competition prior only

## 5. Recency and form features

All form features are opponent-adjusted residuals where possible.

### `form.result_residual_short`
### `form.result_residual_medium`
- continuous
- unit: expected-points/result residual scale
- windows: decay-defined rather than fixed last-five truth

### `form.goal_residual_for_short`
### `form.goal_residual_against_short`
- continuous
- unit: goals per match residual

### `form.xg_residual_for_short`
### `form.xg_residual_against_short`
- continuous
- unit: xG per match residual
- eligibility: only observed xG coverage; never synthesized from zero

### `form.chance_proxy_for_short`
### `form.chance_proxy_against_short`
- continuous proxy score
- used only in reduced model where validated
- explicitly not called xG

### `form.effective_sample_size`
- continuous
- unit: effective matches
- formula candidate: `(sum w)^2 / sum(w^2)`

## 6. Home/away split

### `split.home_attack_delta`
### `split.home_defence_delta`
### `split.away_attack_delta`
### `split.away_defence_delta`
- continuous
- unit: residual/log-intensity compatible transformed effect
- strong shrinkage mandatory
- only incremental to generic competition home advantage

## 7. Broad match-process features

Eligible primarily in B_BROAD/A_RICH models.

All per-match rates must be opponent/competition normalised where useful and derived from historical observations before prediction time.

### `process.shots_for`
### `process.shots_against`
- unit: shots per match

### `process.shots_on_target_for`
### `process.shots_on_target_against`
- unit: shots on target per match

### `process.big_chances_for`
### `process.big_chances_against`
- unit: count per match

### `process.possession_share`
- unit: proportion 0..1
- note: never treated as superiority by itself

### `process.key_passes_for`
### `process.key_passes_against`
- unit: count per match

### `process.final_third_entries_for`
### `process.final_third_entries_against`
- unit: count per match

### `process.pass_completion`
- unit: proportion 0..1

### `process.tackles_successful`
### `process.interceptions`
- unit: count per match

### `process.set_piece_attack_proxy`
- optional V1 only if consistently derivable and ablation-positive

## 8. Advanced chance-quality features

Eligible only where observed/validated.

### `advanced.xg_for`
### `advanced.xg_against`
- unit: expected goals per match

### `advanced.xa_for`
### `advanced.xa_against`
- unit: expected assists per match

### `advanced.finishing_residual`
- candidate: goals minus xG, shrunk
- role: finishing-form diagnostic, not permanent skill without evidence

### `advanced.gk_prevention`
- unit: goals prevented or xGOT-style residual where available
- heavy shrinkage

## 9. Schedule and rest

### `schedule.rest_days`
- unit: days since previous official match

### `schedule.next_match_days`
- unit: days until next official match

### `schedule.rest_asymmetry`
- formula: home rest days minus away rest days, or team-relative equivalent

### `schedule.minutes_load_7d`
### `schedule.minutes_load_14d`
### `schedule.minutes_load_21d`
- team expected-XI weighted minutes load

### `schedule.extra_time_minutes_14d`
- unit: minutes

### `schedule.fixture_count_14d`
- descriptive; not direct fatigue penalty without validation

### `schedule.travel_distance_km`
- optional where reliably derivable

### `schedule.time_zone_shift_hours`
- optional

## 10. Player/XI reduced V1 specification

### `xi.expected_strength_attack`
### `xi.expected_strength_defence`
- expected fixture XI strength by channel

### `xi.baseline_strength_attack`
### `xi.baseline_strength_defence`
- recency-weighted personnel composition embedded in team state

### `xi.delta_attack`
### `xi.delta_defence`
- formula: fixture expected minus baseline
- canonical personnel adjustment

### `xi.delta_gk`
- goalkeeper-specific replacement delta where evidence supports

### `xi.expected_starter_changes`
- unit: expected count versus baseline/previous-normal XI

### `xi.lineup_entropy`
- unit: entropy/normalised uncertainty score

### `xi.confirmation_state`
- categorical: PROJECTED / LIKELY / CONFIRMED

### `xi.key_absence_loss`
- continuous replacement-adjusted loss of most decision-relevant absence
- not sum of raw player market values

## 11. Player participation features

Used to construct PI0/reduced player impact.

### `player.minutes_share_recent`
- proportion of available team minutes

### `player.start_rate_recent`
- proportion

### `player.position_role`
- categorical role group

### `player.goal_contribution_rate`
- shrunk goals+assists contribution per 90 or team share

### `player.event_attack_contribution`
- optional rich-data feature

### `player.event_defence_contribution`
- optional rich-data feature

## 12. Availability

### `availability.prob_available`
- probability 0..1
- based on evidence; deterministic 0 for confirmed suspension/out when identity/rule integrity is strong

### `availability.prob_start`
- probability 0..1 conditional pipeline output

### `availability.expected_minutes`
- minutes 0..90+ where extra-time context relevant

### `availability.critical_conflict_count`
- integer unresolved material conflicts

## 13. Rotation/context basics

### `context.must_win_state`
- objective categorical/derived utility state, not narrative bonus

### `context.draw_utility_home`
### `context.draw_utility_away`
- bounded/normalised utility variable derived from competition state

### `context.aggregate_goal_diff`
- integer/continuous goal difference entering second leg

### `context.second_leg`
- binary

### `context.elimination_if_loss`
- binary/objective where rules known

### `context.manager_change_days`
- days since manager change; optional validated feature

### `context.rotation_priority_delta`
- fixture-specific deviation inferred from objective schedule/competition evidence
- primarily routes through XI, not a duplicate result bonus

## 14. Weather V1

Weather is optional and low priority.

### `weather.temperature_c`
### `weather.precip_mm_or_rate`
### `weather.wind_kph`
### `weather.severe_flag`

Ordinary weather may be ignored by the champion if ablation shows no gain.

## 15. Referee V1

No referee feature is mandatory in V1. Candidate future features require evidence and sufficient historical coverage.

## 16. H2H

Display-only by default.

Possible model feature only if residual predictive value survives era/team-strength controls. Canonical V1 weight is effectively zero unless research promotes it.

## 17. Market value

Display/enrichment or sparse prior only. Not a direct win-probability feature in V1 champion unless ablation validates incremental value.

## 18. Market features — downstream only

The following are NOT intrinsic-model inputs:

### `market.wh_odds_1x2`
### `market.wh_odds_btts`
### `market.wh_odds_ou25`
### `market.wh_fair_probability`
### `market.edge_pp`
### `market.ev`

They enter Market Intelligence and Decision/Ranking only after intrinsic probability is frozen.

## 19. Model routing masks

### `MODEL_RICH`
May use:
- core latent states;
- broad process;
- observed xG/xA;
- player/XI deltas;
- schedule/context basics.

### `MODEL_BROAD`
May use:
- core latent states;
- broad process;
- player/XI where present;
- schedule/context;
- no required xG/xA.

### `MODEL_BASIC`
May use:
- core latent states;
- results/goals;
- basic shots/possession if present;
- schedule/rest;
- reduced XI/availability.

### `MODEL_DEGRADED`
Uses only validated low-information features:
- league priors;
- Elo/result strength;
- goals/history;
- home/away;
- schedule basics.

## 20. Sign conventions

For all team-relative deltas:
- positive attack delta = better attacking expectation;
- positive defence delta = better defensive suppression;
- positive XI delta = stronger than baseline;
- positive rest asymmetry = more rested than opponent;
- positive market edge = ElevenVector probability above de-vigged market probability for backed outcome.

Goal-intensity equation must preserve these signs consistently.

## 21. Feature standardisation

Continuous discriminative-model features are standardised using training-window statistics only.

No future global mean/std leakage.

Generative-model variables remain in interpretable/native scale where appropriate.

## 22. Winsorisation/outlier policy

No arbitrary global clipping before empirical inspection.

Heavy-tailed count/rate features may use training-only robust transforms. Transform/version must be recorded.

## 23. Feature ownership rule

Every production feature belongs to exactly one upstream domain. If two modules derive conceptually identical signals, one must become residual/delta or be removed.

## 24. V1 feature promotion rule

A feature enters champion only if:
- timestamp-safe historically or prospectively evaluable;
- operationally obtainable within cost architecture;
- missingness behavior is defined;
- its incremental value survives walk-forward ablation or it is required structurally by the generative model;
- it does not create unacceptable paid dependency.

## 25. Freeze rule

This dictionary is the V1 allow-list. Implementation may contain raw observations beyond this list, but no undeclared feature may influence V1 prediction or actionability without a versioned specification change.