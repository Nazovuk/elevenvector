# Weekly fixture bulletin

## Contract

One bulletin is keyed by the London Monday date. Its interval is Monday 00:00
Europe/London to next Monday 00:00 exclusive, including DST changes. There are
exactly two orchestration chunks: A owns Monday–Thursday and B Friday–Sunday.
Provider dates and offsets are cursors inside these chunks, never independent jobs.

The previous scheduler selected rolling D0–D7 dates, resumed daily checkpoints,
and periodically rediscovered completed dates. The canonical scheduler now services
the current weekly bulletin in its existing acquisition slot. The legacy far slot
is a no-op. Historical retained-evidence cleanup remains available; it does not
acquire pages. Weekly continuations preserve downstream scheduler opportunities.

Highlightly documents a single `date` with `limit`/`offset`, not a week/range query:
https://highlightly.net/football-api/documentation/matches/
The implementation retains existing UTC request fingerprints to reuse immutable
Production evidence. In BST, the London week intersects eight physical UTC dates;
the preceding Sunday boundary page belongs to A. A therefore covers that boundary
plus Monday–Thursday, while B covers Friday–Sunday. Exact London timestamps filter
boundary rows. Winter weeks require seven UTC dates. This is still one bulletin
and two logical chunks. A broader provider range has not been established.

## Persistence and completion

Migration `0033_weekly_fixture_bulletins.sql` adds the weekly state and immutable
page ownership. State includes week bounds, frozen registry version, current A/B
chunk, provider date, offset, partition total, completed partition count, both chunk
completion flags, weekly status, last acquisition timestamp, partition/week drift flags,
and whether a pinned page was acquired live. Existing immutable
response versions, ingestion debts, row cursors, outcomes and receipts are reused.
Existing daily checkpoints cannot skip pages of the new weekly inventory.

Migration 0033 remains unshipped and was updated rather than adding 0034. Its new
SHA-256 is `b49c020ca9349935cc748b5efbfd19865ad03354587ed870df83b2744e249751`.

Each page is retained and pinned before reconciliation. Its row cursor survives
application/runtime deferral. No later page is acquired until that page is terminal
with zero unresolved rows and an immutable canonical ingestion receipt. Existing
governance classifies rows; out-of-week boundary rows are excluded. Raw evidence is
retained even when a competition is excluded. Background reconciliation also honors
weekly ownership and cannot create separate daily checkpoints for owned pages.

`totalCount` is guidance, not completion authority. Actual row traversal drives
exhaustion. A full 100-row page always advances by 100, even when metadata claims
it is the final page. A current empty page establishes terminality regardless of
stale totals. A current partial page terminates unless its own metadata requires
more rows. A coherent retained partial/empty page may terminate an undrifted pass.
A retained partial page in a drifted pass is reconciled, then advances to the next
offset for terminal evidence. An ambiguous retained empty page has no useful rows:
it requires one fresh request at that offset, bypassing the acquisition TTL cache.

Changing totals or disagreement between actual row count and guidance persist a
partition drift flag and a weekly drift audit flag. The latest total replaces the
previous guidance; historical response content remains immutable. Each successfully
reconciled page advances the durable cursor. There is no drift-only blocking state,
no cursor reset and no repeated selection of a previously reconciled ambiguous page.
Byte/runtime/quota/provider refusal remains a legitimate bounded continuation.

Overlapping provider IDs retain separate immutable row evidence, but contribute
only one weekly canonical admission. Existing canonical UUIDs and schedule updates
are preserved. Replay cannot insert duplicate outcomes for the same evidence row.
Malformed pagination, unresolved governance and orphaned evidence still block safe
completion; metadata differences alone do not.

COMPLETE requires every intersecting provider date to be exhausted and reconciled
and both A/B chunks complete. Future hourly calls return before reading/fetching
completed page payloads. The next London Monday automatically creates a new
bulletin. No schedule-change rediscovery policy is added. Existing lifecycle/update
ingestion and stable provider fixture UUID/postponement lineage are preserved.
Feature, Shadow, market and decision timing keep their existing 48-hour rules.
The existing scheduler advisory lock and QStash exact-SHA authority are unchanged.

## Budgets and physical calls

The shared scheduler guard still caps all phases together at four provider calls
and 750,000 application bytes per run, with Highlightly's 100/day allowance and
20 protected reserve. Runtime admission can defer inside a page or chunk. Logical
chunk completion does not imply completion in one scheduler execution.

For UTC date totals `n_d`, cold physical discovery calls are
`sum(max(1, ceil(n_d / 100)) + int(n_d > 0 and n_d % 100 == 0))`: empty dates
require one response; a full final page requires an additional empty probe.
Retained pages reduce those calls. The call-only lower bound is `ceil(calls / 4)`
runs; canonicalization, byte/runtime limits and other phases can require more.
The 87/350/1,000 test inventories have respectively 1/4/10 nonempty pages plus
six empty date pages, and a terminal probe for 1,000: 7/10/17 calls, at least
2/3/5 runs in a winter week. Drift may require additional terminal probes. No range
API is assumed. After COMPLETE, routine discovery calls/day are zero until rollover.

## Current Production week: read-only evidence

Snapshot: 2026-10-07 14:17:20 UTC. Bounded projected queries ran once in a repeatable
read, read-only transaction with an eight-second statement timeout. No provider
request, manual scheduler invocation, migration, or Production write was performed.

- London: 2026-10-05 00:00 BST → 2026-10-12 00:00 BST exclusive.
- UTC: 2026-10-04 23:00Z → 2026-10-11 23:00Z exclusive.
- Canonical governed fixtures in the interval: 286.
- Latest retained physical pages: 30, containing 2,626 raw rows; 2,259 row
  occurrences have timestamps inside the London week. These are not a verified
  distinct weekly fixture count.
- All offsets implied by the visible totals are retained. Seven latest page
  versions lack canonical ingestion receipts: 636 raw rows, 284 in-week row
  occurrences. Previous versions may already have been ingested.
- Existing pending debts: Oct 11 offset 400 at row 12/100 and offset 500 at 0/85.
- Exact expected weekly fixture count and exact missing fixture count: UNKNOWN.
  The provider totals are inconsistent across retained page versions:
  Oct 6 = 166/172; Oct 9 = 311/315/320; Oct 10 = 836/833;
  Oct 11 = 567/582/585.

These are historical audit observations, not a newly executed Production read.
The original `a4358a2` logic was reproduced from its exact Git source against a
disposable database: Oct 6's retained 166/172 totals returned
`BLOCKED_WEEKLY_PARTITION_TOTAL_CHANGED` twice at unchanged date/offset 100.

The corrected code was tested against disposable Oct 4–11 state with these exact
30 page/row/total shapes, an existing canonical fixture, and Oct 11 debts at offset
400 row 12/100 and offset 500 row 0/85. It reconciled all retained rows, preserved
all original response hashes/payloads and the existing fixture UUID, and completed
both chunks without unresolved debt. Only four simulated live terminal probes were
needed: Oct 6/200, Oct 9/400, Oct 10/900, Oct 11/600. They returned empty pages in
the test. Real responses may require further bounded traversal. There was no cold
reacquisition of the 30 pages. Every reconnect made cursor/reconciliation progress;
the following completed-week execution made zero discovery requests.

CURRENT_WEEK_RECOVERY_PATH = PROVEN locally. This establishes an automatic forward
path after separately authorized activation; it does not claim Production completion.
No Production provider requests, reads or mutations were made during the drift repair.

## Qualification and publication boundary

Local qualification passes: 524 unit tests; 186 database tests on a fresh disposable
UTF-8 PostgreSQL instance, one existing test skipped; `make verify` passes including
repository sanity, secret guard, Ruff and TypeScript; the web production build also
passes. The one skipped test requires an exact local-only Production capture; its
synthetic case runs. Coverage includes pagination
87/350/1,000, durable scheduler reconnects, no completed-week rediscovery, rollover,
early fixture persistence, replay/UUID/postponements, expired retained-page reuse
without network, London/DST boundaries, orphan blocking, total drift recovery, overlapping
page IDs, shared byte/call ceilings, daily reserve, scheduler fairness/runtime,
feature/Shadow/market/decision/lifecycle regressions and immutable ownership.

This is local source qualification only. Current-week Production acceptance remains
unproven until separately authorized activation and natural completion. Migration
has not been applied to Production. One local commit is authorized; push and
deployment are not authorized.
Protected Highlightly audit scripts remain untouched. External cost: $0 / £0.
