# M13.35 completed-history package qualification

Policy: `completed-history-qualification-v1.0.0`.
Implementation: `python/src/elevenvector_quantitative/history_qualification.py`.
Regression proof: `python/tests/test_history_qualification.py`.

## Contract and evidence boundary

The [official Highlightly matches contract](https://highlightly.net/football-api/documentation/)
was inspected on 2026-09-05. It documents a numeric season, single-date filter,
limit up to 100, nonnegative offset, and pagination total/limit/offset. It does
not document a matches status filter, date-range filter, configurable ordering,
or guaranteed chronology. A season label is not a universal calendar interval.
Basic-plan omissions prevent treating a partial response as an exhaustive roster.
Observed descending cache order is evidence about those stored pages only.

## Deterministic qualification

1. Resolve the active governed competition and its available provider seasons
   from the canonical registry. Never substitute a universal previous year.
2. Inspect owned canonical results, request records and retained responses first.
   Preserve the original shared query fingerprint, response hash and capture time.
3. Accept only explicit positive bounds (1–100 rows), nonnegative offsets and
   documented shared filters. Team filters and invented status/range/sort fields
   cannot enter this rule. An exact retained nonzero-offset page can be examined;
   this does not change the live executor or authorize pagination.
4. Qualify a retained page only when its verified ordinary completed subset
   includes governed results. Mixed completed/future pages are acceptable only
   for replaying that known completed subset. Penalty/extra-time semantics still
   require their existing normalization gates.
5. Missing exact-page proof returns `BLOCK_UNKNOWN_STATUS`; a previous attempt
   without usable retained proof returns `SUPPRESS_PRIOR_ATTEMPT`. Future-only
   pages return `SUPPRESS_NO_COMPLETED_HISTORY`. Unknown expected yield remains
   unknown, never zero or an extrapolation from another page.
6. An owned qualified page returns `REPLAY_OWNED` only for unconsumed admissible
   candidates. Canonical results return `SUPPRESS_ALREADY_CANONICAL`; exhausted
   candidates with retained identity exclusions return `SUPPRESS_EXCLUDED`.
   Every outcome in this retained-proof rule has zero network requests. The
   caller supplies reconciled consumption/exclusion facts; this pure module
   neither fetches evidence nor changes canonical state.
7. Exact provider identity establishes team presence. Missing rows establish
   `UNKNOWN_PARTIAL_COVERAGE`, not season absence. Cross-competition appearances
   do not alone prove promotion/relegation, and reserve/senior teams remain
   distinct. Existing cross-season decay, availability and identity policies
   govern reuse. Training/inference membership remains competition-specific.
8. Rank owned candidates by global additional forecast potential, then globally
   benefited teams and new canonical evidence. The diagnostic cohort does not
   drive ranking. Zero-request replay has no finite per-request ratio; report
   its absolute benefit. No unseen live page becomes qualified through ranking.

The caller must reconcile canonical rows and exclusions before repeating PLAN.
No automatic retries, page increments, replacements, team calls or market calls
are introduced. Fresh live execution would require separate exact completed-page
proof, quota and cost preflight, the milestone's maximum three requests, and
stop-on-first-disproof behavior. M13.35 found no such unowned qualified package.

## M13.35 operational qualification

The frozen current horizon contained 64 fixtures, all stage-open, and 12 existing
forecasts. The earlier 24-fixture cohort remained a separate diagnostic.
All 132 retained Highlightly match responses and 217 request records were
inventoried. Thirty-four shared pages contained governed completed evidence;
four retained dated pages yielded 48 unconsumed candidates across 19 competitions.
Forty-seven were canonically replayed with actual ingestion timestamps and original
cache provenance. One existing-fixture identity mismatch was excluded. No provider
request occurred. No fitting, artifact persistence, forecast persistence or
champion promotion occurred.

An immutable local snapshot appended 47 targets, including 30 eligible samples,
to the previous 2,651 targets / 1,833 eligible samples. Existing target samples
were preserved. Only the 47-row canonical delta was exported; current features
were recalculated for affected dependencies from owned local evidence.

The unchanged finite-support rule retained 27 competitions and 483 teams,
adding four exact competition/team memberships. The current conditional forecast
ceiling rose from 28 to 30 of 64; actual forecasts stayed at 12. The old diagnostic
remained 12/24. `REFIT_JUSTIFIED` therefore prepares a future gated M13.36 run;
it is not a convergence certificate, forecast gain or persistence approval.

Operational evidence is local and ignored under `data/recovery/m13_35/`:
`package-qualification.json`, `season-and-membership-qualification.json`,
`replay-results.json`, `repeat-plan.json`, `ranked-owned-packages.json`,
`global-impact.json`, `snapshot-summary.json`, `m13_36-manifest.json`, and
`closure.md`. These preserve full query identities, per-season membership and
status counts, scope limitations, incremental provenance and transfer accounting.

Verification includes the required acquisition, ingestion, feature, research,
model, registry and shadow targets; full verification; typecheck/build; and all
35 persistence tests against a fresh disposable PostgreSQL 17 database with all
17 migrations. Hosted Neon is never used as a model research workspace.
