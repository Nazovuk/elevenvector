# M13.64 Persistent Cross-Run Scheduler Fairness

## Qualified contract

The canonical phase order remains `debt -> near -> features -> lifecycle -> far`
when no phase owes service. A phase deferred by
`APPLICATION_BUDGET_CONTINUATION` or `RUNTIME_BUDGET_CONTINUATION` acquires one
durable service-debt row. On later runs, debt rows are ordered by their original
defer time and canonical phase order, then placed ahead of the ordinary
continuation queue.

There are five finite phases and at most one debt row per phase. A safely
runnable owed phase therefore receives a bounded admission opportunity within
at most five scheduler cycles. This is a service-opportunity bound, not a claim
that an unbounded domain backlog becomes empty. Authority, provider-reserve,
quarantine, and insufficient safe-runtime blocks remain fail closed and are not
counted as starvation.

## Admission and satisfaction

An owed phase is considered admitted only after both of these checks pass:

- the authoritative phase estimate fits below the unchanged 750,000-byte hard
  limit while retaining the existing 32,000-byte finalization reserve;
- at least 10 seconds remain before the existing 43-second internal safety
  boundary.

The phase estimates remain `debt=300,000`, `near=180,000`,
`features=220,000`, `lifecycle=180,000`, and `far=180,000` bytes. Moving the
oldest owed phase to the beginning of the next run reserves its estimate from
ordinary earlier work without raising the hard budget or broadening reads.

Service debt is satisfied by a bounded phase result, an authoritative no-op
after admission, or a bounded admitted attempt that reaches a later internal
application/runtime continuation. A refusal at the admission checks does not
clear debt. If an admitted attempt still defers, its old row is satisfied and a
new row is appended at the FIFO tail so one phase cannot monopolize later runs.
No-work, provider-stop, authority, terminal, and quarantine outcomes do not
create phantom service debt.

## Persistence and safety

Migration `0025_m13_64_scheduler_phase_fairness.sql` adds the bounded
`football_scheduler_phase_service_debts` table. Its primary key limits state to
one row for each scheduler/phase pair; constraints limit the scheduler, phases,
and fairness reasons. The existing scheduler advisory lock serializes reads,
claims, satisfaction, and requeueing, so no second lock protocol is introduced.
Receipts expose only bounded phase, reason, admission, wait, and satisfaction
metadata.

The implementation does not change the 750 KB application limit, 45-second
scheduler allowance, 43/40-second safety deadlines, provider reserve, hourly
cadence, `CRON_SECRET`, provider contracts, retained-response hashes, or orphan
governance. In particular, `ORPHANED_RETAINED_PAYLOAD` remains quarantined and
cannot accrue fairness debt from missing exact evidence.

## Disposable qualification

The focused PostgreSQL 17 scenarios prove restart durability, FIFO arbitration,
single-row idempotency, rollback, advisory-lock exclusion, no phantom debt,
admission-only satisfaction, continuous near/debt arrival, expensive lifecycle
competition, far service, and the per-run 750 KB bound. Existing retained debt,
D0-D7 rollover, cache/orphan, lifecycle, feature, and scheduler suites remain
the regression authority.
