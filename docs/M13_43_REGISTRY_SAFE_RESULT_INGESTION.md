# M13.43 Registry-version-safe result ingestion

## Defect and authority

Initial canonical main is `2ea206e9b120a752fcbb09c4105f052fe7c4a129`.
M13.42's retained Sep3 date-page request succeeded, but
`result_lifecycle.ingest_result_page()` rejected 14 existing exact fixture identities.
Its path was provider fixture mapping → canonical fixture → competition season →
canonical competition registry → active home/away mappings. The registry join used
competition_id, provider and ACTIVE/product flags, but omitted registry_version.

The implicated competitions have three publications:
`canonical-football-universe-v1.0.0`, `v1.1.0`, and `v1.2.0`. All three may retain
ACTIVE rows: registry_status describes competition eligibility within that version,
not whether the publication is the current authority. Thus one canonical identity
became three joined rows. The existing LIMIT2 is an overflow/ambiguity detector:
more than one returned row rejects ingestion. It is not a selection rule.

Root cause: **QUERY_MISSING_CURRENT_VERSION_FILTER**. No data corruption was found.
The schema already enforces unique `(registry_version, competition_id)` and unique
`(registry_version, provider, provider_competition_id)`. No migration is required.

## Generic correction

Both pending-date scope and result ingestion use the existing
`universe_population.current_registry_version(connection)` helper. Its established
publication rule is `canonical_country_registry ORDER BY created_at DESC,
registry_version DESC LIMIT1`, with the repository's existing configured-version
fallback when no publication exists. This is the same authority used by discovery
and the web read paths, not arbitrary selection from ambiguous fixture candidates.
The observed current authority is v1.2.0. No version string is hardcoded in this fix.

Ingestion resolves that authority once per page and adds `g.registry_version=%s`.
Planning uses the same filter so historical ACTIVE scope cannot resurrect a currently
disabled competition. The multiple-current-identity guard is unchanged: LIMIT2 plus
`len(rows) != 1` still fails closed. No DISTINCT, deduplication, old-version deletion,
fuzzy matching or penalty semantics change was introduced.

Lifecycle policy version: `completed-result-lifecycle-v1.0.1`.

## Reproduction and regression qualification

A fresh PostgreSQL17 database reproduces the original failure with one competition
in three registry versions: expected one insert, actual zero. The same test passes
after the filter. Added real database regressions cover:

- one current publication with two historical versions;
- successful current-authority ingestion and idempotent replay;
- unchanged full registry-history signature;
- genuine current identity multiplicity (a second active team alias) still rejected;
- current disabled scope overriding historical ACTIVE scope in planning and ingestion;
- postponed evidence producing no final result.

Existing identity-mismatch, missing-score rollback, terminal suppression and
request-bound tests remain in force. The metadata-bound unit double now supplies
the shared authority lookup; the bound itself is unchanged.

Qualification: 20 focused lifecycle tests pass. Full fresh disposable PostgreSQL
suite: 59 passed, 323 non-database tests deselected. Acquisition13, ingestion6,
registry14 and full verify323 pass; typecheck, build and diff checks pass.
No model fitting or hosted research ran.

## Retained evidence and exact replay preflight

Only the already-owned M13.42 response is eligible:

- fingerprint: `9836f29f7a693ad1c08cb5d5343cff99be810087b36971e327c6cb3b700e0f4b`;
- normalized response SHA256: `2e88b39bd6b584ac8ba4ec2f0c15783679b466642637125ce9a8b40cddea11bf`;
- the local HTTP body, acquisition receipt, production cache response_hash and latest
  successful request ledger hash agree;
- 100 rows: 98 Finished, 2 Postponed;
- 14 exact existing governed identities; 84 completed rows outside those identities;
- fresh current-version projection resolves 14 rows instead of 42 historical joins;
- preflight expects 14 new final results and 14 status updates, zero existing finals;
- postponed/unrelated rows are excluded from completed-result replay.

The exact IDs and state baseline are retained in `data/recovery/m13_43/preflight.json`.
No IDs, dates or named competitions enter core selection logic. Production state
must be rechecked immediately before writes; 14 is an upper bound, not a forced count.

Replay calls only `ingest_result_page` with the retained completed, exact-governed
projection. It does not instantiate a live provider adapter or call refresh_results.
Canonical observed_at uses actual replay time; original acquisition observation
(2026-09-05 13:43:06.338875 UTC) remains in the immutable receipt. Fixture kickoff
must match existing authority and remain unchanged. The response is not backdated
to Sep3. Existing canonical normalizer and result persistence rules remain intact.

## Release, replay and completion gates

The qualified fix is committed and pushed normally. If automatic approval review
rejects push, stop and request explicit authorization before remote mutation and
production replay. No migration is added. Verify deployed SHA/READY before replay.

After replay, verify exactly the affected result IDs/statuses, immutable registry
signature, B3 artifact, all prediction and decision content-hash signatures, zero
champions and unchanged provider usage. A second read-only plan must require zero
inserts, zero status mutations and zero provider requests. Never fetch offset100.

Even a successful replay proves only **LIVE_LIFECYCLE_PATH_PROVEN**.
**RECENT_RESULT_BACKFILL_COMPLETE** remains false while other dates are pending.
Prepare M13.44's remaining bounded manifest after replay; do not execute it.
New Sep3 results may provide later evidence relative to M13.40, but no pooled
validation, calibration study or model work belongs to this milestone.

Production release/replay outcome is recorded separately in the local closure receipt;
this source qualification document does not claim an unexecuted production replay.
