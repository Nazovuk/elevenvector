# M13.34 governed shared-history recovery

`governed-shared-history-v1.0.0` adds a competition-driven history path in
`elevenvector_quantitative.shared_history`. Historical milestone selectors
(`targeted_history`, `coverage_closure`, `wave2_history`) retain their original
bounded scope; they are not the global recovery entry point.

A `HistoryPackage.from_registry` requires an active, history-enabled canonical
Highlightly competition and an explicitly available season. Canonical competition
ID, provider competition ID, season and exact acquisition fingerprint identify a
package. The caller supplies the authorized manifest. Core code contains no
competition names, provider league IDs, fixture IDs or target-team selectors.

Each package is one page (positive limit at most 100, offset zero). The caller
preflights current canonical quota and its full authorized wave against the
100-unit allowance and 20-unit reserve. Use `AcquisitionService(max_attempts=1)`,
`HighlightlyAdapter`, the canonical cache/request/usage store and free-only mode.
No provider credential belongs in a manifest or receipt. The operational caller
must stop the remaining wave on provider failure, never substitute a package,
and cap transport attempts across the whole manifest. Empty or non-completed
successful pages are legitimate outcomes, not permission to paginate.

## Retained evidence and repeat planning

Keep receipts under the ignored local recovery/research evidence directory. Write
an exclusive attempt intent before transport and retain the successful response,
its content hash, original observation time and retention classification before
canonical ingestion. A completion receipt records every canonical result ID and
created-at high-water, exclusions and the response hash. Acquisition cache TTL is
not the completion checkpoint. Expired retained historical facts may be replayed
under explicit replay authorization without representing them as fresh responses.
This does not change the provider's retention rights or LOCAL_EPHEMERAL policy.

Planning returns COMPLETE (zero requests), REPLAY_RETAINED (zero requests),
REQUEST_REQUIRED, or BLOCKED_PRIOR_ATTEMPT_WITHOUT_RETAINED_EVIDENCE. Consult the
canonical request ledger even if local receipts are missing. Ambiguous attempts
must not be retried. An interrupted ingestion replays its retained response;
canonical content hashes suppress duplicates. Completion means this exact page
was processed, not that its season was exhausted or that future results are
already known. A future refresh requires a separately reviewed authorization;
this milestone never refreshes an already processed package automatically.

## Canonical and temporal boundaries

Filter exact provider league ID, season and name before writes. Admit only the
existing normalizer's ordinary COMPLETED state with final scores. Penalty-result
semantics remain unsupported. A shared page processes every legitimate completed
row, including teams outside the current diagnostic cohort. Existing fixture
identity must match canonical competition, season, kickoff and both provider team
IDs; new fixtures/counterparts use the existing canonical identity rules.

Canonical result versions remain append-only through `HistoricalIngestionService`.
Preserve the cache capture time in receipt provenance; use the actual ingestion
clock in canonical writes. Keep the unchanged historical availability policy
(derived settlement plus eight hours for initial results, source/ingestion time
for corrections). Older retained observations cannot replace different newer
canonical evidence. Each result uses a bounded transaction, including identity
preparation, so failed preparation/ingestion cannot leave partial entities.

## Global downstream validation

Export the entire current governed horizon with an explicit projection and
positive bound. Refresh only changed canonical result/availability versions for
current and affected teams. Combine that delta with the owned immutable local
snapshot; never run a full hosted M6 export. Preserve prior research samples and
append new canonical targets into a new content-addressed snapshot using the
existing immutable merge contract.

Rebuild affected current features locally, including competition-prior and
later-result dependencies. Apply existing strict registry inference to every
current fixture: valid team-specific artifact, otherwise valid pooled artifact,
otherwise explicit unavailable. Feature class alone is not proof of forecast
eligibility. The 24/12 fixture sets are diagnostic acceptance evidence only.

If eligible research advances, create one strict finite M6 report. Existing
fold-local finite support and matched denominators still govern the frozen B3
candidate check; holdout never selects it. A changed B3 selection stops refitting.
A preserved selection allows one challenger plus the required independent
certificate repeat and complete numerical audit. No family promotion occurs.

Default handoff stops before artifact, feature, prediction or prospective Shadow
persistence. Acquisition and append-only result ingestion are a separate,
explicitly authorized persistence boundary. Production champion assignments stay
unchanged. Record coverage ceilings honestly, including successful pages yielding
zero completed results and zero forecast gain.

A finite matched report can serve as the sole M6 authority for certification.
The certification command binds its artifact schema fields from the validated
research snapshot before fitting. Explicit schema contradictions fail closed.
This separate schema contract neither changes the immutable M6 report nor creates
a second report or selection run.
