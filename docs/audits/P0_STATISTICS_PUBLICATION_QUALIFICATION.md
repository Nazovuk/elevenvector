# P0 resumable statistics publication

## Scope and reproduced boundary

Base: `31bcb19752cb48cf0c6828abbaa96bc0229b167d`.
Production natural run `8106c434-01f8-4125-ab1c-9643b51936f8` (2026-11-13
16:23 UTC) committed 76 canonical rows and 76 observation markers but no
TEAM_STATS availability. The preceding run showed the same publication boundary.
The forward work was left IN_FLIGHT; the next visit converted it into an
INTERRUPTED retry, delaying already committed evidence for six hours.

An existing access-controlled genuine response, provider match `1321764623`,
SHA256 `6b12c8f26165d72f8bb4eda2dfbd552ce2c2ef6c02bd99ab0936b107b7b170c0`,
reproduced 76/76/0 on disposable PostgreSQL 17. A governed interruption at the
40th availability write rolled back the entire publication transaction, while
its preceding observation transaction remained committed. No raw provider
payload is committed here. Production was not used as a test workspace.

## Minimum correction

- Replace per-row fixture lookup plus availability insertion with one bounded
  INSERT SELECT, retaining the existing maximum 128-row, fixture-atomic contract.
- Absence of immutable availability records is the durable publication cursor;
  a fixture batch is all-or-nothing. A run remains bounded to three fixture units.
- Before converting an unfinished acquisition to a retry, compare the exact
  retained response hash and normalized observation identities with committed
  observation markers. If complete, publish and acknowledge the SAME attempt.
- Existing INTERRUPTED retry cooldowns are respected. Terminal work is excluded.
  No new provider call, attempt increment, re-ingestion, historical recovery,
  timestamp backdating, table, migration, fairness or quality-policy change.
- An incomplete canonical transaction continues through the existing governed
  retained-response retry path, rather than falsely acknowledging publication.
- Existing scheduler advisory lock serializes execution. Unique immutable
  availability identities preserve idempotency after commit-before-ack crashes.

## Qualification

Eleven focused genuine-response checks cover before/during publication,
commit-before-ack, retry cooldown, committed fixture batch followed by an
interrupted fixture, duplicate restart, runtime/application refusal and concurrent
scheduler exclusion. Real statistics feed an eligible isolated feature and
compatible test Shadow artifact, then three governed PASS_DATA decisions. This
is not a Production model promotion or evidence that one observation satisfies
TeamProcess minimum history.

A deterministic 120ms per-database-operation simulation completed genuine
76-row acquisition/publication in 31.44 simulated seconds and 172624 application
bytes, one provider call and one availability INSERT. This is structural
qualification, not a hosted latency guarantee. Real Production acceptance is
still required after release.

Validation logs (local only): `/private/tmp/ev-statistics-publication-evidence/`.
`make verify`, lint/format, secret guard, typecheck and build passed.
Complete clean PostgreSQL 17 suite: 338 passed, 10 established skips,
599 non-database tests deselected. Focused final interruption suite: 11 passed.
`make verify`: 599 non-database tests passed, 15 Weekly checks passed, plus
repository sanity, secret guard, lint/format and TypeScript checks.
The final retry-interruption assertion was also rerun in the focused suite.

## Natural acceptance

Not claimed by local qualification. Check the next genuinely scheduled exact-SHA
run, persisted attempt/publication states, observation identity preservation,
provider-call absence for resumed evidence and downstream eligible progress.
The pre-release interrupted 15:23 attempt has retry-after 22:23:03.987242 UTC;
the 16:23 attempt is IN_FLIGHT and may resume on the next admitted statistics
opportunity. Never clear these markers or invoke the scheduler manually.
