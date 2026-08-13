# M13.7 Team-Specific Shadow Challenger

## Decision

The canonical M6 result may activate one non-production, team-specific B3
Dixon–Coles challenger for prospective evidence collection. It remains
`SHADOW_ELIGIBLE / CHALLENGER / INSUFFICIENT_EVIDENCE_FOR_PRODUCTION` with
calibration `UNAVAILABLE`. Production remains `NO_CHAMPION`.

## Research bridge

Activation independently reconstructs the canonical M6 report before fitting.
The expected report has 120 eligible samples, one chronological 60-train / 20-
validation development fold, a separate 40-row final holdout, and selected
hyperparameters of 30-day half-life with L2 penalty 1.0. Report reproduction
uses the original report code commit so scientific identity can be checked even
when activation code has advanced.

The final prospective artifact refits the frozen selected B3 specification on
all 120 currently admissible completed rows. Using the completed evaluation
period in this post-selection deployment refit cannot change the already frozen
M6 metrics and does not create retrospective predictions. The artifact training
cutoff is the latest truthful target-observation timestamp, not the latest
fixture kickoff.

## Strict route

The B3 artifact serializes only fitted competition intercepts, home advantages,
team attack/defence effects and rho. Inference requires the exact competition
and both exact teams to exist in those maps. An unseen competition or team is a
compatibility rejection; the artifact has no zero-effect fallback.

For product coverage, a compatible B3 prediction has explicit route priority
over a same-time pooled prediction. If B3 is absent because its scope is
incompatible, the existing governed independent-Poisson pooled baseline remains
available. Compact technical provenance labels these routes:

- `Dixon–Coles · Team-specific`
- `Independent Poisson · Pooled baseline`

## Numerical gate

Before registration, activation evaluates every ordered fitted-team pairing
within each fitted competition. It requires positive finite lambdas, finite
non-negative score probabilities, valid 1X2 simplex, complementary BTTS and
O/U probabilities, valid Dixon–Coles corrections, and adaptive score-grid tail
at or below `1e-8`. It also requires every serialized fitted team to retain
non-zero attack and defence effects and rho to remain inside `[-0.30, 0.30]`.

## Prospective cohort

When the artifact's real stage window is due and safely pre-kickoff, M13.7
creates new pooled and B3 predictions from the same newly built feature
snapshot at the same actual cutoff. It never relabels an older prediction as
prospective. Future comparison requires equality of fixture, stage, data class
and prediction cutoff; unmatched rows remain
`INSUFFICIENT_MATCHED_EVIDENCE`.

M8 comparisons use persisted William Hill snapshots only. M9 uses the existing
Shadow policy without threshold changes. No provider, network, AI, paid action,
calibration artifact, production prediction, production decision, promotion or
champion assignment is part of this activation.

## Local command

Dry run:

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.registry \
  --database-url "$ELEVENVECTOR_DATABASE_URL" --activate-team-shadow --dry-run
```

Live immutable activation:

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.registry \
  --database-url "$ELEVENVECTOR_DATABASE_URL" --activate-team-shadow
```

Both paths are local-compute and zero-acquisition. The live path adds only the
governed artifact and eligible immutable Shadow evidence.
