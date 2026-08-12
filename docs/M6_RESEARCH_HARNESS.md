# M6 Research, Walk-Forward Backtesting & Calibration Harness

## Scope

M6 implements a deterministic local research harness over canonical M3 data,
M4 feature snapshots and M5 score mathematics. It does not use markets,
providers, credentials, AI, production model artifacts or champion state. M7
still owns artifact registration and promotion.

## Historical dataset and cutoff

`ResearchDatasetBuilder` selects only official completed fixtures with one
unambiguous current final result. The versioned `research-cutoff-v1.0.0` policy
reconstructs an `EARLY` M4 snapshot one minute before kickoff. This is a
conservative timestamp boundary; it makes no PRE_XI or CONFIRMED_XI claim.

M4 sees only evidence with `observed_at <= prediction_cutoff`. The target's
current final score is attached after snapshot construction. A later correction
may define the target, but cannot enter predictors at a cutoff before that
correction was observed. Existing exact M4 snapshots are reused; new snapshots
may be persisted as immutable cache entries during a real run. CLI `--dry-run`
does not persist them.

Each sample retains fixture, competition/season, teams, kickoff/cutoff, M4 hash,
typed M5 input, goals and 1X2/BTTS/O-U targets, data class and contract versions.
Unavailable core features remain `INSUFFICIENT_FEATURES`; they are not imputed.

## Walk-forward and final holdout

`walk-forward-v1.0.0` uses expanding chronological development folds. Every
training block ends strictly before its validation block, simultaneous
kickoffs are not split across a boundary, and no shuffle/random-split API
exists. The last chronological block has a separate `FinalHoldout` type;
hyperparameter selection accepts only `DevelopmentDataset`, so final outcomes
cannot enter selection logic.

If the configured minimum train, validation and holdout counts cannot be met,
the result is `INSUFFICIENT_EVIDENCE`. The protocol is not weakened to produce
metrics.

## Benchmarks and fitting

The harness evaluates:

- `B0_COMPETITION_PRIOR`: Laplace-smoothed competition outcome/base rates;
- `B1_ELO`: chronological Elo result-strength baseline;
- `B2_INDEPENDENT_POISSON`: fitted M5 independent score model;
- `B3_DIXON_COLES`: the same penalized goal parameters plus fitted low-score rho.

Poisson parameters use deterministic recency-weighted penalized likelihood with
competition intercept/home advantage and league-centred team attack/defence
effects. Dixon-Coles rho is selected from the canonical `[-0.30, 0.30]` region
only when every low-score correction remains valid. Candidate half-lives and L2
penalties are a small grid drawn from the canonical training document and are
scored only on development folds.

No optimization dependency was added. The narrow convex-style baseline is
implemented with auditable standard-library gradient updates and bounded rho
search; SciPy, pandas and scikit-learn are unnecessary for M6 V1.

## Metrics and calibration research

The evaluation schema includes multiclass log loss, Brier and RPS for 1X2;
binary log loss/Brier for BTTS and O/U 2.5; and scoreline NLL for generative
models. `1e-15` is used only as the versioned log-evaluation guard and never
changes stored model probabilities.

Reliability bins and ECE are recorded for all three markets. Temperature
scaling (1X2) and Platt scaling (binary markets) fit only combined out-of-fold
development predictions. A candidate is selected only when development log
loss improves materially and ECE remains stable. Isotonic remains ineligible
below 1,000 OOF samples. These are research candidates, not production
calibrators; `calibration_version` remains `UNASSIGNED`.

## Reports and reproducibility

`evaluation-v1.0.0` JSON reports record dataset fingerprint, commit, versions,
fold boundaries, every candidate result, selected research settings, raw and
calibrated holdout metrics, data-class/competition slices, warnings, sample
counts, model-complexity deltas and zero-cost metadata. A concise Markdown
summary is written alongside the JSON under ignored `data/research/reports/`.

The report ID hashes deterministic content and excludes `created_at`, so equal
commit/data/config inputs reproduce the same identity. Existing artifacts are
never overwritten. Slices below 30 samples report `INSUFFICIENT_EVIDENCE`.

## Local CLI

Plan a run without filesystem report writes or provider activity:

```sh
PYTHONPATH=python/src ELEVENVECTOR_DATABASE_URL=postgresql://postgres@127.0.0.1:54329/elevenvector \
  .venv/bin/python -m elevenvector_quantitative.research --dry-run
```

Remove `--dry-run` to run the bounded local research configuration and create
immutable ignored report artifacts. Full historical searches remain manual;
CI runs only small deterministic unit/integration fixtures.

Run the focused offline suite with:

```sh
make research-test PYTHON=.venv/bin/python
```
