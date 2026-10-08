# Feature zero-admission repair — local qualification

Production/source separation: Production remains `871cd91635f22b6ae5eaa8f72dd7bcbc439785f0`.
This repair is local only. Acquisition, market, decision semantics, model mathematics,
quality/history/scope rules, champion governance and QStash are unchanged.

## Proven cause

`PHASE_ADMISSION_DEFECT`: the selector supplied eight legitimate first-service candidates.
For Nancy–Guingamp, the first closed component read contained 258 matches; statistics
contained 814 bounded rows. After approximately 369,474 bytes of authority/decision/
artifact/result reads, the statistics probe reported 177,455 JSON bytes. The unchanged
cursor guard requires request bytes + twice the JSON size + 128 bytes per result row
+ 1,024 bytes, exceeding the remaining allowance before statistics were transmitted.
The fixture transaction rolled back; `materialize` broke with no committed attempts.
The consumed reads and uncommitted component were discarded at the next run. That
explains repeated zero first service while runtime and actual bytes appeared low.
It was not an empty selector, attempt-ledger suppression, zero work-unit limit or
runtime/provider exhaustion. The actual ceiling was not exhausted: conservative
wire admission prevented useful work before it.

An unmodified-code disposable reproduction used 310 scheduled fixtures, 180 in the
48-hour window, 140 historical results/840 statistics and an approximately 100 KB
synthetic artifact. With 90 KB of prior decision/authority traffic, ample runtime and
no provider pressure, eight candidates produced zero committed attempts. The
pre-patch transcript is retained in `/private/tmp/ev-feature-zero-repair/repro.log`.

## Repair

Statistics retain the same provider candidates, cutoffs, conflict handling, ordering
and 2,049-row overflow sentinel. They travel as one deterministically ordered JSON
array of positional rows, rather than repeated named-column rows. No evidence is
truncated, averaged or dropped. The 2,048-statistic limit remains unchanged.
Complete cached components use the persistence-sized work admission estimate;
every statement still enforces the existing byte ceiling and transaction rollback.

Never-attempted, missing first features precede retry work. Within each queue,
kickoff then fixture identity determines urgency. Immutable retry suppression still
binds only the existing fixture/kickoff/artifact context.

The compact scheduler receipt `feature_service` records window/policy eligibility,
existing features, retry suppression, first-service/retry candidate counts, immutable-context skips, selected,
started, committed execution, feature/Shadow/prospective output, outcome reasons and
exact resource defer reasons. `started` includes subsequently rolled-back units;
`executed` means committed work. `FEATURE_BOUNDED_CONTINUATION` identifies resource
deferral; positive first-service eligibility with an empty selector produces
`FEATURE_SERVICE_NO_PROGRESS`, never ordinary successful no-work.

## Eligibility reconciliation

At the bounded Production sample time, 2026-10-08 21:13:44 UTC:

| Gate | Count |
|---|---:|
| WINDOW_ELIGIBLE: scheduled, future, within 48 hours | 184 |
| POLICY_ELIGIBLE: governed, EARLY stage, more than 10 minutes before kickoff | 184 |
| Existing first feature | 25 |
| SERVICEABLE_FIRST_FEATURE: policy eligible, no feature or prior context attempt | 159 |
| First-queue rejection: existing attempt / retry / stage / other | 0 / 0 / 0 / 0 |

The 159 is the selector's first-service pool, not a promise that every input component
fits a remaining run budget or every fixture can yield Shadow. Every one of the
20 sampled missing fixtures had no attempt and passed selector eligibility. All 20
also passed actual bounded read-only feature construction with the repaired
projection; 15 passed unchanged B3 inference compatibility, four failed immutable
scope, and one failed data class. Classes were 18 BASIC, one BROAD, one DEGRADED.
One fixture had zero history on both sides and truthfully constructs degraded
feature evidence. History, scope and class reject model output, not first-feature
snapshot construction. They must not be reported as selector rejections.

Thus the audit's old `FEATURE_ELIGIBLE` was a coarse window count, not prediction
eligibility. Use the three separate quantities above and retain model-output reasons.
The 20-row sample and construction receipts are retained under
`/private/tmp/ev-feature-zero-repair/` without secrets.

## Executable local proof

`python/tests/test_feature_zero_admission_database.py` covers the frozen legacy
projection failure, dense repaired capacity, eight-feature capacity, actual same-run
16-fixture decision processing, mixed retry/immutable suppression, explicit no-progress,
canonical mathematical parity, and hourly deadline replay. The mixed selector
reconciles 180 = 150 first-service + 10 due retries + 20 suppressed contexts.

Dense same-run qualification produces eight first features, eight Shadow predictions,
eight prospective observations, 16 decision fixture attempts and 48 decisions inside
750,000 bytes, with no provider calls. The completed bulletin stays COMPLETE.
The capacity-fitting deadline replay services 100 genuinely constructed features at
four/hour, with zero scheduler-caused misses and at most 24 hours eligible wait.
These are local proofs, not Production activation acceptance.

No migration is required; the existing scheduler JSON receipt is reused.

## Final qualification results

- Full disposable PostgreSQL suite: 203 passed, one existing local-capture skip.
- `make verify`: 527 passed; lint/format, secret guard and TypeScript typecheck passed.
- Production application build and `git diff --check` passed.
- Dense first-feature-only batch: eight inserts, 599,868 application bytes.
- With a precharged 90 KB authority/decision allowance: seven first features,
  653,165 bytes, with the eighth explicitly deferred by application admission.
- Actual same scheduler run: eight first features/attempts/inserts, eight Shadow
  and prospective inserts, 16 decision fixture attempts, 48 inserts, 676,943 bytes.
- Closed 310-fixture market-chain replay: feature → Shadow → prospective →
  locally supplied WH quote → market intelligence → decision; acquisition remained
  closed. Two requests went only to the in-memory test transport, never a provider.
- Deadline replay: 100 features at four per hour; zero scheduler-caused misses;
  maximum eligible wait 24 hours from genuine 48-hour entry.
- Identical-cutoff quality retries report zero new immutable inserts/first services.
- Changed kickoff/artifact contexts invalidate existing immutable suppression.
- No migration, Production mutation, QStash edit, push or deployment.
- Protected audit-script hashes match the pre-activation baseline.
- External cost: $0 / £0.
