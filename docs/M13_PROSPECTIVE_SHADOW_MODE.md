# M13 Prospective Shadow Mode

- Protocol: `prospective-shadow-v1.0.0`
- Scheduler: `stage-scheduler-v1.0.0`
- Evaluation schema: `prospective-evaluation-v1.0.0`
- Outcome join: `outcome-join-v1.0.0`
- Shadow comparison: `shadow-comparison-v1.0.0`
- Market freeze: `prospective-market-freeze-v1.0.0`

## Purpose

M13 records the information ElevenVector had before a fixture, preserves each
stage as an immutable observation, and joins the official result only after the
fixture completes. It is an observational evidence system. It does not create
a production champion, retrain automatically, place bets, or claim a proven
bookmaker-beating edge.

## Stages and cutoff policy

The Python policy is centralized in
`elevenvector_quantitative.shadow.StageSchedulePolicy`:

| Stage | Default due offset | Evidence rule |
| --- | ---: | --- |
| `EARLY` | 48 hours before kickoff | canonical fixture/history and already-persisted admissible evidence |
| `PRE_XI` | 2 hours before kickoff | pre-confirmation evidence only; projected XI may be absent |
| `CONFIRMED_XI` | from 2 hours before kickoff | requires genuinely persisted official confirmed-XI evidence |
| `FINAL_PRE_KICKOFF` | 30 minutes before kickoff | latest admissible persisted evidence, with a 10-minute safety buffer |

The due interval ends at `kickoff - safety_buffer`. Capture records the actual
invocation timestamp as both prediction and feature cutoff; the nominal due
time is never backdated into a prediction. A capture attempted after the stage
safety cutoff or at/after kickoff is rejected before feature or prediction
persistence. A future-observed evidence record is never accepted into an
earlier cutoff.

The defaults are configuration, not scattered constants. Any policy change
starts a separately identifiable protocol cohort.

## Scheduling architecture and platform limits

The current free-safe architecture uses authenticated daily Vercel Cron
dispatchers, plus the Python CLI for controlled/manual due-stage runs:

```text
Vercel daily dispatcher (UTC, imprecise on Hobby)
        -> plan due fixture/stage windows
        -> persist heartbeat/run evidence
Python CLI (manual or host scheduler)
        -> capture due snapshots through existing M4/M7 boundaries
Daily Python outcome function
        -> cache/free result batch when a plausible completed result is missing
        -> join canonical finals and evaluate immutable observations
```

Vercel Hobby Cron is free but runs only once per day and may execute anywhere
within the configured UTC hour. It therefore cannot honestly provide precise
PRE_XI, CONFIRMED_XI, or FINAL timing. The system uses the daily dispatcher as
a safe baseline and exposes the manual path for timely collection; it never
pretends a daily Hobby invocation is a near-kickoff poll. See the official
[Vercel Cron usage and pricing limits](https://vercel.com/docs/cron-jobs/usage-and-pricing)
and [Cron accuracy/security guidance](https://vercel.com/docs/cron-jobs/manage-cron-jobs).

Vercel Cron is included in the free plan. The application remains `FREE_ONLY`:
no paid scheduler, provider, AI runtime, or automatic upgrade is introduced.

## Persistence

Migration `0010_m13_prospective_shadow_mode.sql` adds compact append-only tables:

- `prospective_scheduler_runs` and `prospective_scheduler_run_items` — run,
  plan, due-window, quota, warning, and failure observability;
- `prospective_observations` — references immutable M7 prediction snapshots,
  model artifacts, stage, cutoff, kickoff, registry role, and explicit validity;
- `prospective_outcomes` — result versions and correction lineage;
- `prospective_evaluations` — immutable score/calibration/market/decision
  diagnostics;
- `prospective_cost_attributions` — provider/stage/domain request and quota
  attribution;
- `prospective_stage_deltas` — compatible stage-to-stage probability and
  decision movement.

Large feature, model, market, and decision payloads remain in their existing
immutable tables and are referenced by ID.

M13.9.1 freezes only same-fixture M8 William Hill snapshots whose observed,
retrieved, and persistence timestamps are no later than the real prediction
cutoff. Complete reconciled fresh/aging snapshots are referenced once per
market; unavailable, future, stale, conflicted, or incompatible evidence is
recorded explicitly. Selection happens once per matched cutoff so pooled and
B3 observations share identical frozen market evidence. Capture never calls an
odds provider.

## Validity and outcome join

Headline evaluation requires all of:

- `prediction_timestamp < kickoff`;
- feature/evidence cutoff no later than the prediction timestamp;
- resolved canonical fixture identity;
- valid probability semantics and model artifact;
- compatible stage/data-class semantics;
- no post-prediction evidence contamination.

Invalid observations are not silently dropped. They remain auditable with a
reason and are excluded from headline metrics.

The outcome join selects only final canonical results, retains home/away goals,
1X2, BTTS and O/U 2.5 targets, records provenance, and appends a new outcome
version when a canonical correction supersedes an earlier result. It never
updates the original prediction.

## Evaluation and calibration

M13 calls the existing M6 definitions for 1X2 log loss/Brier/RPS, BTTS and O/U
log loss/Brier, and scoreline NLL where a scoreline probability is available.
Calibration summaries use deterministic M6 reliability bins and ECE. The
default dashboard sufficiency floor is 200 valid samples; smaller cohorts are
shown as `INSUFFICIENT_EVIDENCE`, never as a calibration conclusion. Descriptive
small-sample scores remain visibly separate from validated conclusions.

Proper scoring is primary. Fixed-notional shadow-return diagnostics, if later
materialized from persisted market evidence, are descriptive only and never
place a stake or select a champion.

## Champion/challenger shadow comparison

Multiple `SHADOW_ELIGIBLE` or production-eligible artifacts can forecast the
same fixture without changing the M7 champion pointer. Comparison is matched
by fixture, stage, and data class. Unmatched cohorts are excluded and report
`INSUFFICIENT_MATCHED_EVIDENCE`. `NO_CHAMPION` is valid: shadow artifacts can
accumulate evidence while production remains blocked.

## M13.1 first shadow artifact

M13.1 activates one deliberately provisional route for `EARLY` /
`MODEL_BASIC` collection. The immutable artifact uses the existing
independent-Poisson specification, canonical final fixture results, a fixed
180-day half-life and L2 penalty 1.0, and no fitted Dixon-Coles interaction.
These hyperparameters are a conservative benchmark configuration; they were
not selected from holdout performance.

The source report preserves both facts at once: real completed fixtures can fit
a raw baseline, while their historical M4 samples remain `MODEL_DEGRADED` and
the canonical M6 sample remains insufficient for model selection, calibration
or production. `MODEL_BASIC` is only the exact prospective inference route for
currently adequate fixture features; it does not relabel the training rows.
The artifact is therefore
`SHADOW_ELIGIBLE`, always forecasts as `CHALLENGER`, carries
`INSUFFICIENT_EVIDENCE_FOR_PRODUCTION`, and has calibration state
`UNAVAILABLE`. Fixtures outside its fitted competition/team scope are skipped
with an incompatibility reason rather than assigned fabricated priors.

## Market, decision, cost, and delta diagnostics

M13 references M8 market intelligence at the prediction cutoff. Model
probability, William Hill fair probability, offered odds, edge, and EV remain
separate. Future closing evidence is never used as model input; CLV is reported
only if the canonical closing-price semantics and a prospective quote exist.

M9 decision states are evaluated as shadow states. Production `ACTIONABLE`
remains blocked while there is no production champion.

Every acquisition batch must pass the existing cost preflight. Positive
monetary cost is blocked. Known quota reserves are protected; unknown quota is
displayed as unknown. Cache hits, blocked calls, requests, units, monetary cost,
evidence domain, and decision-change hooks are attributed by fixture/stage.

Compatible successive snapshots record probability deltas for 1X2, BTTS and
O/U, plus decision-state movement. Incompatible model/data-class comparisons
are stored as non-comparable rather than averaged.

## CLI

```sh
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.shadow plan
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.shadow run --dry-run
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.shadow run --live
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.shadow outcomes --dry-run
PYTHONPATH=python/src .venv/bin/python -m elevenvector_quantitative.shadow outcomes --live
```

The default is dry-run/no provider call. Live capture remains cache/local
first, invokes existing M4/M7 boundaries, and records zero external monetary
cost. There is no open web mutation endpoint; any cron endpoint must require a
server-only `CRON_SECRET` and run the same internal plan.

## Honest current state

The production registry remains `NO_CHAMPION / INSUFFICIENT_EVIDENCE` while a
non-production M13.1 artifact may collect raw prospective observations. No
retrospective fixture is labeled prospective, no AI runtime is used, and no
automatic betting or promotion exists. Empty or small-sample performance is a
valid operational state and must remain visibly unvalidated.
