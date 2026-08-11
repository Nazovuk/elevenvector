# ElevenVector V1 Training Search & Calibration Protocol

**Status:** Pre-freeze trainable specification

## Objective

Define bounded, reproducible search spaces and calibration selection rules for V1. Hyperparameters are searched only inside leakage-safe rolling development windows. Final holdout is untouched until candidate specification is frozen.

## 1. General search principles

- Prefer small, interpretable search spaces.
- Search ranges are priors for research, not promises that the optimum lies inside them forever.
- Use log-scaled grids for regularisation/variance parameters where appropriate.
- Avoid massive Bayesian optimisation in V1 unless simpler search demonstrably fails.
- Any expansion of a search range must be documented and versioned.

## 2. Recency half-life

Candidate half-lives for team-state/form models:

`[30, 45, 60, 90, 120, 180, 270, 365] days`

Competition-specific or pooled half-life models are compared. Small competitions shrink toward pooled values.

## 3. Elo K-factor / update speed

Initial candidate set:

`K in [5, 10, 15, 20, 30, 40]`

Alternative dynamic scaling by match importance is not enabled by default; any such feature requires out-of-sample gain.

Home-advantage mapping is learned separately rather than embedded as a permanent Elo-point constant.

## 4. Poisson/Dixon-Coles regularisation

Candidate L2 penalty strengths on attack/defence parameters:

`lambda_reg in [0, 1e-4, 1e-3, 1e-2, 1e-1, 1, 10]`

If hierarchical/empirical-Bayes implementation replaces explicit penalty, equivalent prior scales are versioned and searched on a compact log grid.

## 5. Dixon-Coles rho

`rho` is estimated from training data subject to non-negativity constraints implied by fitted lambdas.

Research search/initialisation candidate region:

`rho in [-0.30, 0.30]`

The optimiser may use constrained continuous estimation inside a validated safe range. If fitted values repeatedly hit boundaries, investigate specification rather than silently widening.

## 6. Home advantage

Competition home advantage is estimated, optionally with hierarchical shrinkage.

Candidate pooling modes:
- global/shared prior;
- region prior;
- competition-specific with shrinkage.

No manual fixed bonus survives if the estimated value materially differs.

## 7. Direct multinomial model

V1 regularised multinomial logistic challenger.

Candidate inverse regularisation strengths where library convention uses `C`:

`C in [0.001, 0.01, 0.1, 0.3, 1, 3, 10]`

Prefer L2. Elastic-net/L1 becomes eligible only if feature count/selection behaviour justifies it.

Features are standardised using training-window statistics only.

## 8. Feature windows

Candidate rolling windows for descriptive/residual form:
- 5 matches;
- 10 matches;
- 15 matches;
- season-to-date;
- recency-decayed state.

Do not automatically include every highly correlated window. Candidate sets are ablated/regularised and redundancy is monitored.

## 9. Player/XI reduced model regularisation

Player contribution shrinkage candidates are expressed via effective-minutes prior strength. Initial research equivalents:

`prior_minutes in [450, 900, 1800, 3600]`

Role/competition priors are mandatory when effective minutes are low.

Exact formulation is defined in the V1 reduced player-impact spec.

## 10. Start-probability model regularisation

Regularised logistic/hierarchical start model candidate `C`:

`[0.01, 0.1, 0.3, 1, 3]`

Only features available at the prediction stage are eligible.

## 11. Fatigue/load decay

Candidate workload half-lives:

`[3, 5, 7, 10, 14] days`

Explicit window features (3/7/14/21 days) may coexist with one decayed load only if ablation shows incremental value.

## 12. Gradient boosting research gate

Not V1 champion requirement. If introduced as challenger, cap initial complexity:
- depth `[2,3,4]`;
- learning rate `[0.02,0.05,0.1]`;
- estimators `[100,250,500]`;
- minimum leaf/sample constraints tuned conservatively.

No unrestricted high-capacity search.

## 13. Ensemble stacking

Qualified component probabilities only.

Primary V1 stacking constraints:
- non-negative weights;
- weights sum to 1;
- minimise rolling out-of-fold log loss;
- optional minimum-weight pruning after validation.

Compare global weights versus coverage-class weights. More granular competition weights require enough sample and shrinkage.

## 14. Calibration candidate set

### 1X2
Benchmark:
- no calibration;
- multinomial temperature/vector scaling;
- constrained classwise logistic calibration only if simplex coherence preserved.

### Binary markets
Benchmark:
- no calibration;
- Platt/logistic;
- beta calibration;
- isotonic only when sample sufficiency criteria are met.

## 15. Isotonic eligibility

Isotonic is not allowed on tiny samples.

Initial research floor:
- at least 1,000 out-of-fold predictions for the relevant market/model class;
- at least 100 observations across key probability regions after binning diagnostics.

These are safety defaults, not immutable truths. Sparse leagues should use pooled/hierarchical calibration instead.

## 16. Calibration selection objective

Select calibration on rolling out-of-fold predictions using a lexicographic rule:

1. materially improve or preserve log loss;
2. improve/preserve Brier or RPS as relevant;
3. reduce meaningful calibration error without creating unstable tails;
4. avoid excessive complexity/sample fragmentation.

A calibration method that makes reliability plots prettier but worsens proper scoring is not automatically selected.

## 17. Calibration pooling

Candidate calibration scopes:
- global by market/model version;
- coverage class;
- competition family;
- competition-specific only with sufficient sample.

Choose the narrowest scope that is statistically supported, not the narrowest available.

## 18. Hyperparameter selection workflow

For each outer walk-forward training cutoff:
1. define inner historical rolling folds;
2. evaluate candidate hyperparameters using primary proper score;
3. use secondary calibration/robustness tie-breakers;
4. apply cost/complexity equivalence rule;
5. freeze selected settings for outer evaluation block.

No peeking at outer-block results.

## 19. Tie/equivalence rule

If candidates are practically equivalent within predeclared epsilon and uncertainty intervals overlap materially, prefer:
1. simpler model;
2. fewer features;
3. lower compute;
4. fewer external data dependencies.

## 20. Search budget

V1 training search must be runnable on modest local/cloud compute. Expensive sweeps require explicit cost preflight if they incur metered compute.

Default research should use cached local historical data and deterministic code, with no AI calls.

## 21. Reproducibility

Every experiment stores:
- data cutoff/fingerprint;
- feature version;
- model version;
- fold definitions;
- search space version;
- selected hyperparameters;
- random seed where relevant;
- code commit;
- metrics by fold/subgroup.

## 22. Promotion rule

A hyperparameter/model setting becomes production candidate only after rolling out-of-sample evidence. Best in-sample likelihood is insufficient.
