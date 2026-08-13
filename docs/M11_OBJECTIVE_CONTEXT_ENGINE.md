# M11 Objective Context Reduced V1

## Boundary

M11 is a deterministic, provider-neutral layer downstream of canonical M4
features and an optional M10-adjusted model input. It stores objective fixture
state; it does not fetch providers, read credentials, interpret prose, call AI,
use markets, or create motivation scores.

## Context domains and ownership

- Competition state uses structured canonical competition metadata and focused
  fixture-context evidence. Free-text provider league names are not parsed at
  prediction time.
- Two-leg aggregate state is reconstructed only from earlier legs whose final
  result was observed by the prediction cutoff. Ordinary league fixtures remain
  `NOT_APPLICABLE`; first legs retain no invented zero aggregate.
- M4 exclusively owns raw `schedule.rest_days` and
  `schedule.rest_asymmetry`. M11 consumes those observations to label the rest
  state and applies no second rest coefficient.
- Adjacent pressure is derived from locally persisted official fixtures. It
  records prior/next gaps, bounded fixture count, and canonical competition
  tier where available. It never infers rotation; M10 owns player/XI effects.
- Manager regimes are append-only and effective-dated. A recent change raises
  structural uncertainty but has no automatic performance or bounce delta.
- Neutral venue is explicit `TRUE`, `FALSE`, or `UNKNOWN`. Confirmed neutral
  state removes the generic M5 home-advantage log term exactly once.
- Weather has a compact timestamped interface. No validated stored match-time
  observation currently exists in production, so weather remains
  `WEATHER_BACKTEST_INELIGIBLE`/unavailable and has zero model delta.

## Snapshot and model boundary

`fixture_context_snapshots` are content-addressed, immutable, stage-aware, and
exclude wall-clock creation time from identity. They retain fixture/stage/cutoff,
versions, competition and aggregate state, neutral venue, M4 rest reference,
adjacent pressure, manager regimes, weather, missingness, quality and provenance.

The explicit bridge is:

```text
M5 input or M10-adjusted input + immutable M11 context snapshot
  -> new context-adjusted GoalModelInput
  -> ordinary M5 score matrix
```

Only neutral venue currently has a non-zero, mechanically justified adjustment.
Aggregate, schedule, manager and weather components remain decomposed zeroes
until timestamp-safe M6 ablation supports a residual coefficient. Probabilities
are never edited directly.

Each context-adjusted M7 prediction is a new immutable prediction snapshot.
`prediction_context_adjustments` links it to the context snapshot and optional
baseline prediction; earlier EARLY/PRE_XI/CONFIRMED_XI predictions are unchanged.

## Quality, decision and research behavior

Context quality retains independent competition, aggregate, venue, manager,
schedule and optional-weather states. Critical identity/timestamp conflicts can
block M9; required missing context can remain WATCH; optional missing weather
alone does not block an ordinary fixture. The no-champion policy remains intact.

M6 exposes baseline, baseline + M10, and baseline + M10 + M11 comparison. The
minimum is 200 timestamp-safe context samples. Current real history is
insufficient, so the honest result is
`INSUFFICIENT_EVIDENCE_FOR_M11_ABLATION`, with no metrics or uplift claim.

## Persistence, UI and cost

Migration `0009_m11_context_engine.sql` adds compact normalized evidence,
snapshot and prediction-link tables with append-only triggers and lifecycle
integrity checks. Fixture detail reads only persisted context and displays
`Context evidence not available` when absent. System status reports M11 counts.
No page render can acquire context.

No provider bootstrap, weather SDK, AI library, paid feed, or new dependency was
introduced. All mathematics and tests are local. External monetary cost is
£0.00.
