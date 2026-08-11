# ElevenVector V1 Objective Context-State Schema

**Status:** Pre-freeze canonical design

## Objective

Represent match context using objective, reproducible state variables rather than narrative motivation scores.

## 1. Core state groups

### Competition state
- competition_type
- stage
- round
- leg_number
- aggregate_home
- aggregate_away
- neutral_venue
- matches_remaining_if_league

### Table/incentive state
- team_points
- opponent_points
- rank
- points_to_title
- points_to_relegation
- points_to_qualification
- mathematically_eliminated
- mathematically_qualified

### Utility state
- draw_utility_home
- draw_utility_away
- win_utility_home
- win_utility_away
- loss_cost_home
- loss_cost_away

These utilities are derived from competition rules/state where possible, not manually assigned sentiment scores.

## 2. Knockout state

For two-leg ties store:
- aggregate score before kickoff;
- away-goals rule if applicable;
- extra-time/penalty rules;
- qualification state under each plausible result band.

Context module may infer risk appetite from these objective states.

## 3. Must-win definition

Do not use free-text `must_win=true` unless it is mathematically derivable or explicitly evidenced.

Preferred derivation: compare utility of win/draw/loss against season/qualification objective.

## 4. Schedule context

- previous_fixture_at
- next_fixture_at
- rest_days_before
- rest_days_after
- rest_asymmetry
- previous_competition_type
- next_competition_type
- travel_distance_if_known
- timezone_shift_if_known

These variables feed rotation/fatigue/context according to ownership rules.

## 5. Manager regime

- manager_id
- manager_tenure_days
- matches_under_manager
- recent_manager_change

Manager change affects state decay/context only if validated.

## 6. Weather/context environment

Optional and only when fresh/relevant:
- temperature
- precipitation
- wind
- extreme_weather_flag
- altitude
- pitch/venue anomaly if structured evidence exists.

## 7. AI/news evidence

AI may only create structured context observations from timestamped source text via a versioned extraction schema. It may not produce free-form hidden motivation scores.

## 8. Missingness

Unknown context remains null with state. Do not infer zero impact from missing evidence.

## 9. V1 modelling rule

Objective context variables may influence:
- expected-XI/start probabilities;
- tactical risk/tempo covariates;
- goal intensities.

They never directly add percentage points to 1X2.
