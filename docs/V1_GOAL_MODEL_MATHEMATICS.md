# ElevenVector V1 Goal-Model Mathematics

**Status:** Pre-freeze canonical mathematical specification

## Objective

Define exact baseline equations, sign conventions and probability derivation rules for the V1 generative score engine. Parameters remain empirically estimated; equations are fixed unless research promotion changes model version.

## 1. Parameterisation

For team `i` at time `t`:
- `a_i(t)` = attacking log-strength; larger means more goals scored;
- `d_i(t)` = defensive log-strength; larger means stronger defence and therefore fewer opponent goals;
- `mu_c(t)` = competition scoring intercept;
- `h_c(t)` = competition home-advantage log-goal effect.

Identifiability constraints use league-centred parameters, e.g. weighted mean attack and defence approximately zero within the fitted competition state.

## 2. Baseline independent-Poisson intensities

For home team H and away team A:

`eta_H = mu_c + h_c + a_H - d_A`

`eta_A = mu_c + a_A - d_H`

`lambda_H = exp(eta_H)`

`lambda_A = exp(eta_A)`

Thus stronger attack increases own lambda; stronger opponent defence decreases lambda.

## 3. Fixture-specific deltas

Eligible V1 adjustments enter log intensity, not direct outcome probability.

`eta_H* = eta_H + beta_XI,O * DeltaXI_H_attack - beta_XI,Dopp * DeltaXI_A_defence + beta_ctx,H * C_H + ...`

`eta_A* = eta_A + beta_XI,O * DeltaXI_A_attack - beta_XI,Dopp * DeltaXI_H_defence + beta_ctx,A * C_A + ...`

Actual implementation should use clearly named component channels rather than literal ellipses. Every term must have one owner and pass ablation/regularisation.

Goalkeeper/defensive deltas use signs consistent with stronger opposing defence reducing attacking lambda.

## 4. No arbitrary percentage bonuses

No feature directly adds `+5 percentage points` to Home/BTTS/Over. Effects change latent/log-intensity or belong to a separately calibrated challenger.

## 5. Independent Poisson score probability

Baseline:

`P(X=x) = exp(-lambda_H) * lambda_H^x / x!`

`P(Y=y) = exp(-lambda_A) * lambda_A^y / y!`

`P(x,y) = P(X=x) * P(Y=y)`

This is mandatory transparent benchmark M2.

## 6. Dixon-Coles correction

M3 applies low-score dependence correction `tau(x,y; lambda_H, lambda_A, rho)` to the four low-score cells:

- `(0,0)`: `1 - lambda_H*lambda_A*rho`
- `(0,1)`: `1 + lambda_H*rho`
- `(1,0)`: `1 + lambda_A*rho`
- `(1,1)`: `1 - rho`
- otherwise: `1`

Then:

`P_DC(x,y) proportional_to tau(x,y) * Pois(x;lambda_H) * Pois(y;lambda_A)`

Parameter bounds/optimisation must ensure non-negative cell probabilities. Numerical implementation normalises the finite score grid after truncation and asserts total probability mass.

## 7. Time weighting

Dixon-Coles/team-state estimation uses recency weights such as:

`w_m = exp(-ln(2) * age_days_m / half_life)`

Half-life is a fitted/validated hyperparameter, not manually fixed from intuition.

## 8. Home/draw/away

From canonical joint score matrix `P(x,y)`:

`P(Home) = sum_{x>y} P(x,y)`

`P(Draw) = sum_{x=y} P(x,y)`

`P(Away) = sum_{x<y} P(x,y)`

Assert sum equals 1 within numerical tolerance after matrix normalisation.

## 9. BTTS

`P(BTTS Yes) = sum_{x>=1,y>=1} P(x,y)`

Equivalent matrix complement may be used when numerically consistent.

`P(BTTS No) = 1 - P(BTTS Yes)`

## 10. Over/Under 2.5

`P(Over 2.5) = sum_{x+y>=3} P(x,y)`

`P(Under 2.5) = 1 - P(Over 2.5)`

## 11. Expected goals outputs

Model expected goals are `lambda_H`, `lambda_A` for the Poisson baseline and corresponding predictive means for any promoted dependent model. They are model quantities and must not be labelled observed provider xG.

## 12. Score-grid truncation

Do not hard-code a low maximum score without checking omitted mass.

Canonical V1 algorithm:
1. start with grid `0..K` for each team;
2. compute marginal tail probability beyond K for each Poisson intensity;
3. increase K until conservative omitted joint mass is below tolerance;
4. apply DC correction where relevant;
5. normalise matrix;
6. assert residual/normalisation error.

Initial numerical target:

`tail_tolerance <= 1e-8`

and probability-sum assertion tolerance:

`abs(sum(P)-1) <= 1e-10` after normalisation.

These are numerical engineering tolerances, not statistical confidence levels. They may be relaxed only with documented performance justification.

## 13. Extreme lambda guard

Unexpected extreme lambdas trigger diagnostics rather than silently requiring huge grids.

Validate fitted/predicted lambda distributions by competition. Out-of-distribution intensity may indicate identity/data/model failure and can reduce confidence or block actionability pending policy.

No arbitrary clipping unless its threshold is validated and versioned.

## 14. Calibration order

Raw generative probabilities are produced first. Calibration is fitted only from leakage-safe out-of-fold predictions.

Calibration must preserve simplex/coherence as far as the selected method allows. Raw and calibrated probabilities are both stored.

## 15. Direct challengers

Elo/direct multinomial models do not redefine lambdas. They produce separate component probability vectors. Ensemble blending happens downstream using out-of-fold learned weights.

## 16. Coherence anchor

The score matrix is canonical for internally coherent score-derived markets. If direct BTTS/1X2 challengers are blended, cross-market coherence diagnostics remain mandatory.

## 17. Data-class routing

The equations remain structurally consistent across rich/basic data classes; eligible covariate deltas differ according to feature availability/model version. Missing xG does not become xG=0.

## 18. Parameter estimation

V1 benchmarks:
- M2 independent Poisson;
- M3 Dixon-Coles;
- M5 feature-augmented DC/goal model if it earns promotion.

Use penalised likelihood/partial pooling where necessary. Exact regularisation and search ranges are specified separately in training configuration design.

## 19. Unit tests required before implementation acceptance

At minimum:
- symmetric equal-strength neutral teams behave symmetrically;
- stronger home attack increases `lambda_H` monotonically;
- stronger away defence decreases `lambda_H` monotonically;
- probabilities non-negative;
- 1X2 sums to 1;
- BTTS pair sums to 1;
- O/U pair sums to 1;
- score-grid omitted mass below tolerance;
- DC low-score correction valid under fitted rho;
- no NaN/Inf for valid parameter range;
- reproducible output for frozen inputs.

## 20. Cost rule

All score-matrix mathematics runs locally/server-side from frozen model artifacts. No AI/API call is permitted for deterministic probability calculation.

## 21. Finite competition support for staged B3 fitting

For the existing Poisson-stage objective with positive L2 on every team effect
and unpenalized competition intercept/home advantage, each admitted competition
must have strictly positive total home goals and total away goals in its eligible
training evidence. With strictly positive recency weights this condition is
necessary and sufficient for a finite optimum. Disconnected team graphs do not
invalidate it under positive team L2. It is not a minimum-match confidence rule.

`b3-finite-competition-support-v1.0.0` excludes only unsupported competition
scope from new finite-scope B3 fits; canonical M6 evidence stays immutable.
The existing inference mathematics and specification version remain unchanged.
See [M13.30 derivation, scope, certification and recovery](M13_30_FINITE_B3_SCOPE.md).
