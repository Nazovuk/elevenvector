# Market discovery persistence repair

Local qualification only. Base/Production source:
`48247b2a078501898032fb5c988626c5073fc328`.
No push, deployment, Production migration/data mutation, QStash or secret change.

## Production forensic

Natural run `53a94a54-b40a-459c-bf66-f3e9c313e67b` attempted Nancy–Guingamp
(`395b7a1f-d71c-45c1-94f2-3de791bd2ba1`) and Dunkerque–Annecy
(`b9ae125d-8419-4d92-bfcf-577f9ec9cb63`).

Request `d019b31e-3618-4c66-a589-63f69af4ef07` used Odds-API.io v3 `/events`
(transport path `/v3/events`), operation `william_hill_event_discovery`.
Fingerprint: `5bb43744041255fa3ab5cc1d4ec930cd000861a5d0832d222565b5c7fca6a1e5`.
At 2026-10-09 14:23:05.062848 UTC it persisted `FAILED`, HTTP 200,
NULL response hash, no retained version. Content type, response byte count,
parser/validation diagnostics and response schema version were not recorded.
They cannot be recovered or fabricated. API version v3 is not proof of a
validated response schema.

On the exact source, HTTP 200 plus `FAILED` and NULL hash identifies the JSON/UTF-8
parse-failure branch (`PARSE_ERROR`). The exact body, encoding and reason that
parsing failed are unknown. This is source-derived `RESPONSE_PARSE_FAILURE`,
not evidence of provider application success, an empty catalogue or a matching
failure. Retention was skipped for a failed acquisition, rather than a proven
retention-write or transaction failure.

The two daily markers committed at 14:23:05.274921 and 14:23:05.356405 UTC.
No WH evidence, mapping, quote or snapshot existed. `_markets` treated failed
discovery as zero events; the scheduled wrapper unconditionally inserted markers
and reported a bounded attempt. Fairness debt from the preceding run was cleared
as `BOUNDED_RESULT_OR_NOOP`. HTTP success therefore became false daily completion.

## Correction and versioned retry contract

`scheduled-market-outcome-v1` records one of SUCCESS, NO_QUOTE, MATCHING_FAILED,
RETRYABLE_FAILURE or TERMINAL_PROVIDER_FAILURE with a canonical reason and safe
provenance. Successful JSON responses pass structural validation; application
error envelopes are distinct from HTTP/transport status. Exact aliases,
orientation, ten-minute kickoff tolerance, bookmaker identification, normalization,
quality gates and fair-probability calculations are preserved.

Migration **0034_market_attempt_outcomes.sql** is required for a future release.
It adds immutable outcomes alongside existing daily markers. It does not delete,
reclassify or fabricate evidence for legacy Production markers. The scheduler
fails closed if this table is absent. No migration was applied to Production.

Completed success, NO_QUOTE and matching failures retain existing daily
suppression. Retryable parsing/transport/provider failures have a durable
30-minute cooldown, matching the existing odds cache TTL, and at most **two
attempts per fixture per UTC day**. There is no immediate retry in the same work
unit. A second retryable failure becomes terminal `MARKET_RETRY_LIMIT_REACHED`,
retaining its original reason. Terminal failures are excluded from automatic
reacquisition; recovery requires a separately governed intervention. No quota,
call, application or runtime limit was increased.

Cache retention, mappings, immutable quote/snapshot writes, outcome and completion
marker share one transaction. Write failure rolls back false completion. A
committed work unit survives process exit without reacquisition or duplicate
snapshots. A crash before commit may require a later acquisition; provider calls
are external side effects and cannot be made exactly-once by a database transaction.

Fairness is cleared only after governed completion or durable retry transfer
(`DURABLE_RETRY_TRANSFER`). Missing provider configuration preserves existing debt.
Resource admission and scheduler architecture are unchanged. Complete weekly
bulletins, feature/Shadow/prospective progress, bulk decision throughput and
Production champion governance remain unchanged.

Safe response diagnostics store byte count, allowlisted content type, parser and
provider status, and acquisition schema version. Outcomes store validation reason,
fingerprint/hash and snapshot identity where available. No raw failure bodies,
credential-bearing URLs, credentials or provider error text are logged.

## Qualification

Original defect reproduced deterministically on unchanged source using malformed
JSON and disposable PostgreSQL 17. Final clean PostgreSQL 17 suite:
**760 passed, 1 established intentional skip** (local-only retained historical
capture; its synthetic CI case runs). Earlier root-directory invocation failed a
relative-path source test; a reused database failed isolation-sensitive counts.
Neither was patched: final qualification used the canonical `python/` directory
and a fresh database.

Coverage includes valid quote/retention/fair probabilities, empty catalogue and
matched NO_QUOTE, malformed JSON, unexpected schema, application error, exact
matching reason, transport failure, retention and outcome-write rollback, durable
retry after connection restart, actual process exit after commit, retry cap,
legacy-marker preservation, missing-configuration debt, dense market/feature/
decision fairness, runtime/application refusal and quota exhaustion.

`make verify`, separate typecheck, build and `git diff --check` passed. No broad
RuntimeError suppression was added. Provider calls <=4, application bytes <=750000,
runtime <=45 seconds and protected Highlightly reserve >=20 remain enforced.

Local fake quote follow-through persisted a WH snapshot, three intelligence and
component-aware decision rows, FEQ/BAQ and offered/model/fair probabilities. The
existing UI displayed WH odds 2.10/3.20/3.70, fair probabilities approximately
45.0/29.5/25.5%, FEQ 89, BAQ 99, truthful PASS and **Model parity verified** in
its deterministic Why panel. Production mode remained NO_CHAMPION. No UI source
change or fabricated Production evidence was needed.

Evidence directory: `/private/tmp/ev-market-discovery-repair/` (bounded Production
projections, original reproduction, qualification logs and local UI proof).
Protected audit scripts untouched. External cost $0 / £0.
