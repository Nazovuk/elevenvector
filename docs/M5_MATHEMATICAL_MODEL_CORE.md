# M5 Mathematical Model Core

## Scope

M5 implements the versioned raw score-distribution specification
`goal-model-v1.0.0`. It is deterministic, local-only inference over a frozen
M4 `FeatureSnapshot`. It has no provider adapters, network calls, credential
reads, market inputs, AI, fitted artifacts, calibration, or decision logic.

## Input bridge and equations

The bridge consumes only resolved M4 core observations:

- competition home/away goal-rate environment and `home_advantage_log`;
- home and away `team.attack_state` and `team.defence_state`;
- M4 data class and a versioned goal-model configuration.

It uses `mu_c = log(competition.goal_rate_away)` and M4's competition home
effect `h_c`, then applies the canonical equations:

```text
eta_home = mu_c + h_c + a_home - d_away
eta_away = mu_c + a_away - d_home
lambda_home = exp(eta_home)
lambda_away = exp(eta_away)
```

Attack increases the team's own intensity; opponent defence reduces it. A
resolved neutral-venue value disables only the generic home effect. Missing or
unavailable mandatory values return a structured eligibility reason; missing
xG does not block this baseline route and is never converted to zero.

The input contract reserves zero-only log-intensity adjustment channels for
future owned modules. M5 rejects non-zero values rather than implementing XI,
rotation, context, or other later-milestone adjustments.

## Score distribution

The independent benchmark uses a recursive standard-library Poisson marginal.
The Dixon-Coles variant applies the canonical low-score `tau` correction to
`0-0`, `0-1`, `1-0`, and `1-1` before finite-grid normalisation. Negative or
non-finite corrected cells are rejected; no probability is clipped. `rho = 0`
is exactly the independent result.

The grid starts at a small score maximum and expands until the conservative
independent joint omitted mass is at most the versioned default `1e-8`. A
versioned hard maximum returns `TAIL_TOLERANCE_FAILURE`, never a silently
truncated matrix. Results record grid size, omitted-tail bound, raw grid mass,
raw-mass residual, and normalisation residual.

All 1X2, BTTS, and O/U 2.5 values are summed from that one normalised matrix.
`lambda_home` and `lambda_away` are model expected goals, not observed
provider xG.

## Versioning and persistence

`model_version` is now the mathematical specification `goal-model-v1.0.0`.
`model_artifact_version`, calibration, de-vig, and decision-policy versions
remain `UNASSIGNED`: M5 does not claim a fitted or champion model.

M5 intentionally introduces no prediction-persistence migration. The M4
Python snapshot result does not yet carry the immutable database snapshot ID
that a reproducible raw prediction foreign key requires. M7 owns prediction
snapshots and artifact linkage; adding a table now would create a partial,
premature persistence contract.

## Deferred work

M6 owns walk-forward datasets, fitting, hyperparameter search, calibration,
and promotion evidence. M8/M9 own market comparison, de-vig, edge, EV, and
decisions. No M5 output is a betting recommendation.
