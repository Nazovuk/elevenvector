# ElevenVector Player Impact, Expected XI & Rotation Engine

**Status:** Gate 1/2 bridge — mathematical design draft

## Objective

This engine converts squad-level evidence into fixture-specific changes in team attacking/defensive strength without arbitrary injury or rotation percentages.

It must answer:

1. who is likely to be available?
2. who is likely to start and for how long?
3. what is each player's role-specific contribution and uncertainty?
4. how strong is the expected fixture XI relative to the personnel already embedded in team strength?
5. how much rotation/fatigue uncertainty remains?
6. how do these changes alter `lambda_home`, `lambda_away` and the final score distribution?

The engine is especially important for cases where historical team strength is a poor description of the personnel likely to play today.

## 1. Core anti-double-counting principle

Recent team attack/defence states already contain the contribution of players who produced those performances.

Therefore ElevenVector must never compute:

`team_strength + full_value_of_all_starting_players`

Instead define a personnel baseline representing the lineup composition implicit in recent team state.

For team `i`:

`Delta_XI_i = XI_fixture_i - XI_baseline_i`

Only `Delta_XI` adjusts the existing team latent state.

This is the central protection against double counting stars whose value is already embedded in team performance.

## 2. Player latent impact vector

Each player `j` has a role-aware latent vector, not one universal rating:

`PI_j = (O_j, D_j, P_j, G_j, U_j)`

where conceptually:
- `O_j` = attacking contribution;
- `D_j` = defensive contribution;
- `P_j` = progression/creation contribution;
- `G_j` = goalkeeper contribution where applicable;
- `U_j` = uncertainty of the estimate.

Not every data class can estimate every component. Reduced specifications must expose missing components rather than invent them.

## 3. Position and role hierarchy

Primary positions are too coarse for some effects. Where evidence supports it, model role groups such as:

- goalkeeper;
- centre-back;
- full-back/wing-back;
- defensive midfielder;
- central midfielder;
- attacking midfielder;
- wide attacker;
- striker.

Fine tactical roles are eligible only when reliably inferable. Role misclassification can be worse than using a broader position prior.

Player priors are hierarchical:

`global role -> competition role -> team context -> player`

Sparse players shrink strongly toward role/competition priors.

## 4. Player-impact estimators to benchmark

No single player metric is assumed correct. Candidate estimators are benchmarked out of sample.

### PI0 — participation/contribution baseline

Uses:
- minutes;
- starts;
- goal contribution;
- team share of minutes;
- position;
- team strength.

Available in reduced-data competitions.

### PI1 — bottom-up event contribution

Where data exists:
- non-penalty xG;
- xA/key passes;
- shot creation;
- progression;
- defensive actions;
- goalkeeper prevention metrics.

Per-90 rates require shrinkage and playing-time adjustment.

### PI2 — regularised adjusted plus-minus

Estimate player effects from team performance during overlapping player minutes while controlling for teammates, opponents, venue and match state where possible.

Strong regularisation is mandatory because football substitutions and lineup choices are highly confounded.

### PI3 — possession-sequence RAPM

Research candidate when event/sequence data is sufficient. Uses shorter possession units to increase sample size and isolate player contribution more precisely.

### Player ensemble

If multiple PI estimators qualify, combine using historical predictive contribution and uncertainty rather than hand-written weights.

## 5. Player impact uncertainty

Every `PI_j` has uncertainty.

A player with 300 minutes cannot be treated as precisely estimated because his per-90 xG looks elite.

Candidate posterior/shrinkage form:

`PI_posterior = kappa * PI_observed + (1-kappa) * PI_role_prior`

with `kappa` increasing with effective minutes/sample information.

The exact Bayesian/empirical-Bayes estimator is selected in research.

## 6. Replacement value

The effect of an absence is not the absent player's absolute quality. It is the difference between the expected lineup with and without him.

For player `j`:

`Loss_j = PI_j - E[PI_replacement(j)]`

Replacement distribution depends on:
- likely substitute(s);
- tactical formation;
- position compatibility;
- bench/squad depth;
- other simultaneous absences.

Two equally strong absent players can have different team impact if one has a near-equivalent backup and the other does not.

## 7. Availability probability

Availability is represented probabilistically before official XI.

For each player:

`P_available_j = f(injury_state, suspension, training evidence, manager evidence, recency, historical return pattern, source quality)`

Hard states:
- confirmed suspension/out/unregistered -> `P_available = 0`;
- confirmed fit/registered does not imply `P_start = 1`.

Questionable/doubtful states are not assigned permanent hand-written percentages. Mappings are calibrated from historical evidence where possible and retain uncertainty.

## 8. Start probability

Conditional on availability:

`P_start_j = P(available_j) * P(start_j | available, fixture_context)`

Candidate features:
- recent starts;
- recent minutes;
- historical starter status;
- position/role competition;
- previous lineup;
- recovery from injury;
- fixture importance;
- days since previous match;
- days until next match;
- player workload;
- manager rotation tendency;
- formation tendency;
- explicit expected-XI evidence;
- transfer/registration status.

Model candidate: regularised logistic/hierarchical classifier, calibrated separately by role and data class where needed.

## 9. Expected minutes

Starting probability alone is insufficient.

Estimate:

`E[min_j | start]`

and

`E[min_j | bench]`

using role, historical substitution pattern, fitness/recovery, fixture context and manager behaviour.

Expected fixture minutes:

`E[min_j] = P_start_j * E[min|start] + P_bench_appearance_j * E[min|bench]`

Team expected minutes must be coherent with 11 players on pitch; simulation should enforce lineup constraints rather than independently summing impossible probabilities.

## 10. Expected XI strength

Simplified expectation:

`XI_fixture = sum_j E[min_j]/90 * PI_j`

but production calculation should preserve role-specific attack/defence channels and lineup constraints.

For example:

`XI_attack = sum_j minute_share_j * O_j * role_attack_loading_j`

`XI_defence = sum_j minute_share_j * D_j * role_defence_loading_j`

Goalkeeper contribution enters defensive goal intensity through its own calibrated channel.

## 11. Personnel baseline

`XI_baseline` represents personnel composition already embedded in current team latent strength.

Candidate construction:

`XI_baseline = recency_weighted_average(actual_XI_strength over matches used to estimate team state)`

with the same or compatible recency kernel as the team-strength model.

This is preferable to an abstract 'best XI' because the team state may have been built during a period when a star was already absent.

Example:

If a striker has missed the previous eight matches, current attack strength already reflects much of his absence. Keeping him out today should not trigger a fresh full-strength penalty.

If he returns today, the model may instead produce positive `Delta_XI` relative to recent baseline.

## 12. Mapping XI delta to goal intensities

Do not add percentage points directly to 1X2.

Personnel adjustments enter the log goal-intensity model:

`log(lambda_for_i*) = log(lambda_for_i) + beta_O * Delta_XI_attack_i + beta_P * Delta_XI_progression_i + ...`

`log(lambda_against_i*) = log(lambda_against_i) - beta_D * Delta_XI_defence_i - beta_G * Delta_GK_i + ...`

Coefficients are learned in walk-forward training and regularised.

This preserves coherent downstream 1X2/BTTS/totals probabilities.

## 13. Simultaneous absences and nonlinearity

Absence effects are not always additive.

Examples:
- both first-choice centre-backs absent;
- striker and primary creator both absent;
- full-back absence forces formation change;
- multiple midfield absences destroy role balance.

Candidate interaction groups are role-based and heavily regularised.

No combinatorial interaction is added without sample support.

## 14. Lineup scenario engine

Before confirmed XI, the model should marginalise over plausible lineups.

Procedure:
1. estimate player availability/start/minutes distributions;
2. enforce formation/position constraints;
3. sample plausible XI scenarios;
4. calculate `Delta_XI` for each scenario;
5. run score model for each scenario;
6. probability-weight the resulting score distributions.

`P(score) = sum_s P(score | XI_s) * P(XI_s)`

Monte Carlo is preferred when analytic expectation loses important nonlinear interactions.

## 15. Scenario sampling constraints

A sampled lineup must be football-valid.

Constraints include:
- exactly one goalkeeper;
- 10 outfield starters;
- plausible role/formation counts;
- only registered/eligible/available players;
- mutually exclusive role assignments;
- manager formation priors;
- confirmed starters locked when partially known.

Sampling independent Bernoulli starts without lineup constraints is prohibited.

## 16. Rotation propensity

Rotation is modelled as change from the team's normal personnel pattern, not as fixture congestion itself.

Team/manager rotation propensity candidates:
- starter changes between adjacent matches;
- weighted XI-strength changes;
- rotation conditional on rest interval;
- rotation conditional on competition type;
- rotation before/after European/cup fixtures;
- rotation conditional on aggregate score;
- manager tenure/regime.

Historical behaviour is shrunk toward competition priors when manager sample is small.

## 17. Player workload

For player `j`, candidate decayed workload:

`Load_j(t) = sum_m Minutes_jm * exp(-lambda_load * age_days_m)`

Also retain explicit windows:
- minutes last 3 days;
- 7 days;
- 14 days;
- 21 days;
- starts in last 7/14 days;
- extra-time minutes;
- travel exposure where known.

The decay and nonlinear effects are learned.

## 18. Fatigue versus rotation

These are separate mechanisms.

- **fatigue:** a likely starter plays but may perform below normal due to load/rest/travel;
- **rotation:** the starter's probability of playing/minutes changes and replacement enters.

A congested schedule can cause either or both.

Do not apply a generic fatigue penalty and then separately penalise rotation if both encode the same player-load evidence without interaction control.

## 19. Fatigue effect

Candidate player-level performance adjustment:

`PI_j_fixture = PI_j + f(load_j, rest_days, travel, age/role if validated)`

`f` is regularised and may be nonlinear.

Team fatigue is then derived through the expected XI, not from raw fixture count.

Ordinary schedules may have near-zero estimated effect. Only evidence-supported load effects survive.

## 20. Adjacent fixture pressure

For the target fixture, record:
- previous fixture time/competition;
- next fixture time/competition;
- rest asymmetry versus opponent;
- travel;
- knockout aggregate/priority context.

These variables primarily affect `P_start`, expected minutes and possibly tactical intensity.

No rule such as `European game in 3 days = rotate 4 players` is allowed.

## 21. Competition priority

Priority is latent/contextual and must be evidence-backed.

Signals:
- competition stage;
- aggregate state;
- league position/incentive;
- manager statements;
- historical lineup strength in comparable fixtures;
- upcoming fixture importance.

Output influences lineup scenario probabilities rather than adding arbitrary match-result bonuses.

## 22. Manager rotation model

Manager behaviour can be informative but sample size is often small.

Candidate hierarchical model:

`rotation_tendency_manager = shrink(observed_manager_pattern, team/league_prior, manager_sample)`

Regime resets/decays when manager changes.

Historical behaviour at another club may be explored as prior evidence but cannot be assumed transferable without validation.

## 23. Formation uncertainty

Projected formation affects role assignments and replacement options.

Maintain distribution over plausible formations when necessary:

`P(F_k | recent formations, available squad, opponent, manager)`

Lineup scenarios are conditional on formation.

Confirmed formation/lineup collapses this uncertainty near kickoff.

## 24. New signings

New players often lack team-specific evidence.

Use hierarchical prior from:
- previous competition strength;
- previous club/player performance;
- role;
- age only if empirically useful;
- cross-league translation uncertainty.

Do not use transfer fee/market value as direct player impact.

New signing uncertainty remains high until minutes accumulate.

## 25. Returning from injury

`AVAILABLE` is not equivalent to full expected performance/minutes.

Features:
- days absent;
- injury type if reliable;
- training return evidence;
- substitute/start history after similar absences;
- manager statement;
- minutes ramp.

Model may reduce `P_start` and expected minutes without changing long-run `PI_j` permanently.

## 26. Suspension handling

Confirmed suspension is deterministic availability zero for the relevant competition/fixture if eligibility mapping is reliable.

Critical requirements:
- competition-specific suspension rules;
- expiry/matches remaining;
- cross-competition applicability;
- red-card appeal/overturn evidence.

If suspension applicability is ambiguous, state is conflicted rather than forced out.

## 27. Goalkeeper module

Goalkeepers require separate treatment because their effect is primarily defensive and high variance.

Candidate evidence:
- goals conceded relative to shot quality where available;
- saves;
- expected-goals-on-target prevented;
- crosses/claims/distribution only if validated;
- minutes/sample size.

Backup goalkeeper replacement effect can be material and should not be diluted into generic player value.

Without advanced GK evidence, use heavily shrunk role/team priors rather than noisy save percentage alone.

## 28. Set-piece specialists and role concentration

Some player absences affect specific channels disproportionately:
- penalties;
- direct free kicks;
- corners/set-piece delivery;
- aerial targets.

These can enter role-specific attacking components when evidence is sufficient.

Penalty-taker absence must not be double counted if his generic attacking contribution already includes penalties; separate non-penalty and set-piece components where possible.

## 29. Captaincy/leadership

No generic captain bonus or leadership penalty.

Such variables are excluded unless a reproducible measurable effect survives out-of-sample testing.

## 30. Squad depth

Depth is fixture-specific replacement quality, not squad size.

Candidate depth metric by role:

`Depth_role = E[PI_best_available_replacements] - competition_role_prior`

Rotation resilience can then be estimated from how much expected XI strength declines under starter absences.

This is more useful than total squad market value.

## 31. Rotation Risk output

UI may show a simple rotation label, but internally preserve:

- expected starter changes;
- distribution of starter changes;
- `Delta_XI_attack`;
- `Delta_XI_defence`;
- expected minutes loss/gain versus baseline;
- lineup entropy/uncertainty;
- evidence quality;
- key players driving the risk.

Suggested user-facing states eventually:
- Low;
- Moderate;
- High;
- Confirmed rotation.

Thresholds are calibrated, not cosmetic.

## 32. Lineup entropy

Uncertainty in expected XI should be measurable.

Candidate entropy over lineup scenarios:

`H_XI = -sum_s P(XI_s) log P(XI_s)`

Because exact lineup space is large, practical approximations may use player-start entropy plus scenario concentration.

Higher lineup uncertainty reduces confidence even if expected `Delta_XI` is near zero.

## 33. Confirmed-XI update

When official lineup arrives:
- availability uncertainty for starters collapses;
- projected formation is replaced where known;
- XI scenario distribution collapses substantially;
- `Delta_XI` is recalculated;
- score intensities and probabilities are regenerated;
- prediction snapshot receives stage `CONFIRMED_XI`;
- previous prediction remains immutable for evaluation.

The UI should eventually show probability movement from PRE_XI to CONFIRMED_XI and explain the personnel drivers.

## 34. Late withdrawal

If a confirmed starter withdraws after lineup publication, create a new evidence observation and prediction snapshot. Never mutate the prior confirmed-XI prediction retrospectively.

## 35. Data-class degradation

### Rich
Can use event-based PI, player box, advanced availability and scenario engine.

### Broad
Player impact available but some advanced components missing; uncertainty wider.
