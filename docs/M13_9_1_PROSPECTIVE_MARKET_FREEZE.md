# M13.9.1 Prospective Market Freeze

## Decision

Every new M13 prospective observation attempts to freeze the exact immutable
William Hill market snapshots that were already persisted and admissible at its
real prediction cutoff. Market evidence remains downstream of model inference:
it is never a feature, artifact input, or probability adjustment.

The market-freeze policy is `prospective-market-freeze-v1.0.0`.

## Root cause and schema closure

The original M13 schema already provided `market_snapshot_ids`, but the capture
insert omitted the field and therefore accepted its empty-array default. It had
no field for an explicit missing/rejection reason.

Migration `0013_m13_9_1_market_freeze.sql` adds compact
`market_freeze_diagnostics`. Existing observations retain their original IDs,
hashes, prediction references, and empty market arrays; they are identified as
legacy captures without a market-freeze attempt. No market is attached
retrospectively.

## Admissibility

For each supported M8 market, capture considers only a William Hill snapshot
that:

- belongs to the same canonical fixture;
- is complete, `WH_CONFIRMED`, single-source or reconciled-consistent, and has
  normal overround mathematics;
- has `observed_at`, `retrieved_at`, and persistence `created_at` no later than
  the prospective cutoff;
- is `FRESH` or `AGING` when canonical M8 freshness is recomputed at that exact
  cutoff.

The freshest temporally eligible state is evaluated; a newer conflicted state
is not bypassed by silently selecting an older quote. Missing, future, stale,
conflicted, incomplete, or incompatible evidence remains an explicit
unavailable state. Capture performs no odds-provider request.

Database insertion guards independently enforce same-fixture identity,
supported market scope, reconciliation, temporal ordering, one snapshot per
market, and persistence before cutoff.

## Matched captures and evaluation

The freeze selection is made once per fixture/stage/cutoff before artifact
iteration. Pooled and B3 observations in the same matched cohort therefore
reference the same ordered snapshot set.

Post-result evaluation reads only those frozen IDs. It rechecks observed,
retrieved, and persistence timestamps, recomputes freshness at the prediction
cutoff, and derives model probability, William Hill fair probability, offered
odds, edge, EV, and realized outcome. It never substitutes a later snapshot.
CLV remains unavailable without a separate canonical closing-price capture.

## Operational behavior

The ordinary Shadow scheduler owns future capture behavior. No new cron or
manual market-freeze workflow is introduced. Persisted evidence is selected
locally; otherwise diagnostics record `MARKET_NOT_AVAILABLE`,
`MARKET_AFTER_CUTOFF`, `MARKET_STALE_POLICY_REJECTED`, `MARKET_CONFLICTED`, or
`MARKET_SCOPE_INCOMPATIBLE`.

The task does not refit a model, alter M9 policy, promote a champion, calibrate,
place a bet, or authorize a paid/provider fallback.
