# M13.9 Prospective Evaluation Activation

## Decision

M13.9 turns immutable pre-kickoff Shadow observations into measured evidence
after an official canonical final result exists. It does not tune or refit a
model, calibrate a cohort, assign a champion, change M9 policy, or place a bet.

The lifecycle is:

```text
prospective observation -> canonical final result -> versioned outcome
-> immutable evaluation -> matched descriptive comparison -> Performance
```

## Completion and result acquisition

`ProspectiveOutcomeCollector` first joins already-persisted canonical results.
It considers a provider check only for a mapped prospective fixture whose
kickoff is at least three hours in the past, whose current state is
`SCHEDULED`, `IN_PROGRESS`, or `UNKNOWN`, and which has no persisted final.
That elapsed-time rule selects a plausibly completed fixture; it never declares
the fixture final. Only Highlightly's explicit completed state, normalized by
M3 into a `FINAL` result and canonical `COMPLETED` fixture, can be evaluated.
Postponed, cancelled, abandoned, unfinished, conflicted, or unmapped fixtures
are not scored as normal finals.

Requests are grouped by UTC fixture date and use the existing M2 adapter,
cache, request ledger, usage ledger, protected 20-unit reserve, and M3
result-only ingestion. The order is persisted result, valid cache, governed
free batch, then stop. No odds enrichment or paid fallback exists. Existing
completed results are not reacquired.

## Outcome and correction semantics

`prospective_outcomes` stores final goals, 1X2, BTTS, O/U 2.5, provider
provenance, effective timestamp, result version, and supersession. A corrected
M3 result appends a new outcome and a new evaluation version linked to its
predecessor. Prediction and feature snapshots remain immutable. Concurrent
current provider results must agree on the score; a conflict is retained in M3
and excluded from the outcome join rather than averaged.

## Evaluation

M13.9 calls the existing M6 implementations for 1X2 log loss, multiclass
Brier and RPS, plus BTTS and O/U 2.5 log loss/Brier. Scoreline NLL is emitted
only when the exact score can be reconstructed from the frozen M5 adaptive
score matrix, stored lambdas, variant, and Dixon-Coles rho.

Every evaluation retains its observation's artifact, stage, cutoff, data
class, route, and competition. Comparisons are matched only on identical
fixture, stage, cutoff, and data class. The Performance page reports sample
count beside every metric and uses `NO_EVALUATED_MATCHES`,
`INSUFFICIENT_MATCHED_EVIDENCE`, or `EARLY_SIGNAL_ONLY`; it makes no tiny-sample
superiority claim. The existing 200-observation floor remains a calibration
assessment floor, not an automatic promotion gate.

Persisted market snapshots are diagnostic only when their IDs were frozen on
the observation and their `observed_at`, `retrieved_at`, and persistence time
are no later than the prediction cutoff and strictly before kickoff. M8
freshness is recomputed at that cutoff; stale or conflicted references are not
evaluated. Model probability, William Hill fair probability, offered odds,
Shadow edge/EV, freshness, realized outcome, and absolute-edge bin are retained.
The latest market table is never consulted as a replacement for a frozen ID.
CLV remains unavailable because canonical closing-price semantics are not
defined.

## Scheduler and idempotency

The existing free Vercel Cron architecture retains the daily forecast-stage
dispatcher and adds one authenticated daily Python outcome function at
`/api/cron/outcomes`. This is intentionally post-match rather than
near-kickoff. Vercel documents that Hobby cron is limited to daily execution
with hourly timing precision, which is sufficient for next-day result joining:

- <https://vercel.com/docs/cron-jobs/usage-and-pricing>
- <https://vercel.com/docs/cron-jobs/manage-cron-jobs>
- <https://vercel.com/docs/functions/runtimes/python>

Repeated runs append operational run/cost evidence but create no duplicate
canonical result, outcome, or evaluation. A legitimate result correction
creates a new version. With no plausibly completed missing result, the function
returns `NO_COMPLETED_PROSPECTIVE_FIXTURE` with zero provider calls and £0.00.

## Performance semantics

Performance is ordered around captured, completed, and evaluated evidence;
current B3, pooled, and exact matched cohorts; proper scoring; calibration
sufficiency; matched model comparison; pre-match market diagnostics; and
sample-counted stage/competition/data-class/route slices. Before the first
outcome it says:

`Prospective forecasts are live. Waiting for completed matches.`

Scheduler details remain secondary. Production remains `NO_CHAMPION`, and
M13.9 contains no automatic promotion or betting path.
