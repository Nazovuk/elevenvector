# M13.45 Governed fixture discovery and identity reconciliation

Initial authority: `e12cdb1113e4158f81248738963a280658caca41`.
This is source qualification documentation; production outcome is recorded separately
in `data/recovery/m13_45/closure.json`. No provider acquisition is required by the fix.

## Identity and rescheduling

`fixtures.id` is a database-generated UUID, not a hash of kickoff, date, teams,
season or registry version. An active exact provider FIXTURE mapping resolves that
stable UUID. A new provider ID creates a distinct fixture; matching team names or
an approximate kickoff does not establish that two provider IDs are the same event.
Competition/season and oriented home/away team mappings remain immutable identity
checks. Provider IDs are evidence aliases, not ElevenVector primary IDs.

The existing bootstrap update already preserved canonical UUID across kickoff changes
and retained `original_kickoff_at`. It lacked validation of the mapped fixture's
competition/season/team identity before updating, and only the first original kickoff
was retained. M13.45 validates these exact mappings, serializes writes per provider ID,
and atomically appends schedule observations with each legitimate kickoff update.
Unchanged replays do not manufacture updated timestamps. Completed-fixture schedule
conflicts require explicit reconciliation; no past prediction is rewritten.
Exact team-name ambiguity now fails closed instead of selecting an arbitrary first row.

The Grotta–ÍR Reykjavik case has the same provider fixture ID, exact oriented teams,
competition and season. Canonical kickoff was Aug22 14:00 UTC; owned Finished evidence
has Aug21 19:15 UTC. Classification: **SAME_FIXTURE_RESCHEDULED**. Earlier recovery
manifests rejected the kickoff difference, rather than proving a distinct event.
Original fetched payload is no longer retained; canonical mapping provenance and
stored kickoff preserve the initial identity. The retained result is sufficient for
an exact same-ID reschedule under the established contract.

Seven Bulgarian Second League identities were persisted on Aug15 from date discovery.
Original row payloads are no longer retained after cache replacement. Mapping history
contains no changed/revoked alias. The assembled Aug22 page set no longer contains
them. Exact team-pair cache matches belong to other provider IDs and season2025;
these are distinct evidence, not replacements for season2026 fixtures. Classification:
**OTHER_EXACT_CAUSE: PROVIDER_SET_ABSENCE_WITH_INSUFFICIENT_CHANGE_PROVENANCE**.
Absence does not establish cancellation, removal, duplicate identity or rescheduling.
No source-specific exception and no speculative provider request is introduced.

## Proven checkpoint defects and correction

Before M13.45, `_refresh_fixture_horizon` caught a governed row error and continued to
advance the page checkpoint. On autocommit connections a prefix of fixtures could
persist while the failed row was skipped. `adopt_retained_fixture_checkpoints` also
inferred COMPLETE from fetched offsets without canonical ingestion proof.
Thus **CHECKPOINT_CAN_ADVANCE_PAST_UNINGESTED_ROWS was true**.

The corrected workflow is:

1. PAGE_FETCHED: provider cache/receipt owns the response independently of ingestion.
2. PAGE_INGESTED: all current-governed page rows and an immutable response-hash/registry
   ingestion receipt commit in the same transaction as checkpoint advancement.
3. DATE_DISCOVERY_COMPLETE: required pages have committed ingestion evidence.
4. FIXTURE_LIFECYCLE_COMPLETE: each fixture separately has a final result or a canonical
   terminal non-result status. Postponement does not imply permanent completion.

A row or checkpoint failure rolls back the whole canonical page transaction; the
owned response remains available. Recovery reads an unconsumed retained response even
if its acquisition TTL expired, without a network request. Consumed response hashes
are not presented as pending ingestion. Registry advancement requires requalification,
not new fixture UUIDs. Adoption starts at the first offset without current-registry
ingestion proof and can reopen legacy fetched-only COMPLETE checkpoints.

Discovery scope uses the existing current registry authority. Every governed fixture
on a requested UTC date is persisted even at the edge of the product display horizon;
display filtering must not silently suppress canonical discovery. Malformed dates,
future Finished evidence, ambiguous mappings and failed canonical insertion abort the
page. Existing final results are suppressed instead of rewriting ingestion timestamps.

Migration `0020_m13_45_discovery_identity.sql` adds two append-only audit tables:
`fixture_discovery_page_ingestions` and `fixture_schedule_observations`. It does not
rewrite fixtures, registry history, predictions, models, decisions or old evidence.

## Bounded recovery manifest

Only retained evidence is eligible:
- one existing fixture: exact same-ID kickoff/status reconciliation and one result;
- Sep5 offset400: seven known discovery gaps;
- Aug23 offset0: one known gap and one additional current-governed gap found during
  full-page qualification. Both must be accounted for before asserting page ingestion.

Expected manifest: nine fixture inserts, one existing fixture kickoff/status update,
three result inserts, one exact new team plus its provider mapping, nine fixture
mappings, two page-ingestion receipts, two bounded checkpoint updates, and one schedule
observation. Other existing fixtures/results must remain unchanged. No acquired page
is a mandate to fetch the next one; execution caps each retained page at one iteration.
The seven unresolved stale identities are excluded from mutation.

A fixture cannot be marked absent/cancelled simply to make the backlog metric green.
Even successful recovery of this manifest leaves seven stale Aug22 identities, so
complete reconciliation/backfill PASS is not claimed by source qualification.

## Qualification and cost

Regression coverage includes stable reschedules, distinct provider IDs, immutable
competition/season/team checks, exact alias ambiguity, real PostgreSQL page and
checkpoint failure rollback, expired retained-page recovery, fetched-only adoption,
registry advancement, lifecycle result lookup and idempotency. Migration and exact
retained-data rehearsal run on fresh disposable PostgreSQL databases.

Retained retry savings are one avoided network acquisition per previously fetched,
uncommitted page. They do not prove normal scheduler throughput or make provider
fixture absence safe to suppress. M13.44's first-pass lifecycle scenario remains
1–3/day typical, 3–9/day weekend, while the scheduled service cap remains two/day.
Combined discovery/lifecycle free-tier sufficiency remains **NOT_PROVEN** pending
steady-state scheduler and identity-exception acceptance. No model research belongs
to this milestone.
