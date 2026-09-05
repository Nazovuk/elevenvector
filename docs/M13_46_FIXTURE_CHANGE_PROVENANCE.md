# M13.46 Fixture change provenance and retirement

Policy: `fixture-change-provenance-v1.0.0`; lifecycle runner: `completed-result-lifecycle-v1.1.0`.
Initial source authority: `c1ebb306f2320221700391f206b31890d3c0b140`.
Production outcome and the seven-fixture timeline belong to `data/recovery/m13_46/`.

## Provider contract qualification

Official [Football API documentation](https://highlightly.net/football-api/documentation/)
documents `GET /matches/{id}` with an array response, and `/matches` filters for
date, league, season and oriented teams. No exact-ID batch filter is documented.
The exact route returns current match details, including state and kickoff.
The existing `match_detail` adapter already uses it. Cancellation, postponement,
abandonment and finished states are documented; reschedule identity stability,
replacement IDs and the meaning of an empty/not-found response are not guaranteed.
The [official plan](https://highlightly.net/football-api/) advertises100 free requests/day.
Existing acquisition policy budgets one unit per request, protects20 units and
disallows paid overage. Runtime quota headers and the ledger remain the account gate.

An exact lookup is qualified to acquire evidence for one known ID, **not** to prove
retirement from absence. No date, team, statistics, market or history route is a fallback.
Any first unexpected response stops the qualification series. No speculative follow-up.

## Authority and identity

1. Exact same provider ID, exact canonical oriented teams, competition and season,
   explicit supported state/kickoff: eligible structured-provider provenance.
2. Retained later exact evidence: equally eligible under the same identity and
   timestamp rules; cache age alone does not justify reacquisition.
3. Existing explicit canonical result or terminal status: lifecycle closure under
   the existing result-finality rules. No new penalty or abandonment semantics.
4. Date-page absence, empty exact-ID response,404, unknown status, reused ID with
   changed identity: no retirement authority. Preserve the uncertainty.

No new administrative override, fuzzy mapping, approximate kickoff merge or provider-ID
replacement inference is introduced. A source conflict fails closed even for an
already completed fixture. Same-ID legitimate rescheduling preserves the UUID and
original kickoff and appends schedule evidence. Old result/prediction snapshots remain.

## State and immutable evidence

`fixtures.fixture_status` continues to describe football state. Migration0021 adds
append-only `fixture_lifecycle_observations` and `fixture_current_lifecycle`:

- `ACTIVE`: exact known schedule;
- `RESCHEDULED`: supported same-ID kickoff change, still refreshable;
- `POSTPONED`: explicit provider postponement, not permanent retirement;
- `TERMINAL_RESULT`: canonical FINAL result exists;
- `TERMINAL_NO_RESULT`: existing explicit CANCELLED/ABANDONED semantics;
- `STALE_PROVENANCE_REQUIRED`: no safe finality/change conclusion.

Discovery now retains the exact identity/state projection independently of mutable
acquisition cache. Schedule observations preserve changes. Exact lookup outcomes retain
fingerprint, response hash, source observation time, current recording time and evidence.
The latest view is ordered by append sequence, not user-supplied historical timestamps.
Repeated identical evidence is deduplicated. Canonical result observation time is actual
ingestion time; retained source timestamps are kept separately.

The seven legacy original raw discovery payloads are unavailable. Their canonical
mapping creation proves prior persistence. Page attribution by nearby request timestamps
is an explicitly labelled inference, not reconstructed raw evidence. Discovery registry
version was not stored in those fixture mappings and must not be invented.

## Retirement and bounded retries

Only final result or explicit canonical terminal-no-result stops normal lifecycle
polling permanently. A legitimate reschedule retires the old date obligation, not
the fixture. Missing evidence never deletes, cancels, merges or retires a fixture.

Retry age is measured from current canonical kickoff:

| Age | Minimum interval after an unresolved observation |
|---|---|
|0–24h|6h, no result refresh before kickoff+3h|
|1–3d|24h|
|4–7d|72h|
|>7d|7d exact-ID retry; no whole-date rescan|

This is an operational cadence, not a fitted model parameter or guaranteed scheduler
frequency. `pending_dates` routes aged unresolved fixtures out of date-page demand.
`stale_candidates` is a bounded read-only audit queue retaining due, deferred and
review-blocked cases. Football status and original identity remain visible in canonical
storage. An explicit date command cannot expand into unrelated exact lookups.

The normal runner gives at most one stale exact-ID attempt/day, within its existing
two-request/run cap and shared100/day less20 reserve. Date lifecycle work uses the
remaining run capacity. Daily quota accounting includes exact-lookup attempt metadata.
Pending attempt evidence is written before acquisition; interrupted/error/identity-conflict
attempts require review rather than automatic retries. Empty exact responses remain
unresolved with backoff, and stop the current run. Existing provider run lock prevents
concurrent scheduled acquisition. Qualification scripts use the same lock.

## Qualification and production boundary

Tests cover non-authoritative absence, explicit terminal states, exact identity conflicts,
rescheduling with stable UUID, unavailable endpoint, immutable discovery/provenance,
visible unresolved queue, retry tiers, shared request cap, no date rescan, later resolution
and idempotency. All migrations and persistence tests run on fresh disposable PostgreSQL.

No provider request precedes source/test/deployment authority. The frozen production
manifest permits only the seven original fixture identities, their provenance/retry rows,
and conditionally authoritative schedule/status/result changes. At most one exact-ID
request per unresolved fixture, sequentially; the first unexpected response stops all
remaining calls. The seven-call ceiling is a qualification exception, not normal capacity.

## Economics and research boundary

M13.44 first-pass lifecycle demand scenarios remain1–3/day typical,3–9/weekend and
46–138/month; actual normal runner capacity is2/day, shared with rare exact requests.
For a fixed seven-fixture old unresolved cohort at weekly cadence, demand is at most
35 exact attempts in a30-day window, but normal admission is at most30/month globally.
Closed cases contribute0 thereafter. Contract/error-blocked cases contribute0 until review.
Discovery remains separate (M13.45 scenario276–828/month); history acquisition contributes0
to normal operation. Combined scenario demand322–966 plus rare exact demand0–35/month;
this is not measured throughput. Free-tier steady-state sufficiency remains NOT_PROVEN
until scheduler capacity and exception-resolution yield are accepted. No pooled/M6/B3
research or champion/Production promotion is part of this milestone.
