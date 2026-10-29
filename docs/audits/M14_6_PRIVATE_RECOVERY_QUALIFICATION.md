# M14.6 private recovery entry qualification

M14_6_PRIVATE_RECOVERY_ENTRY = PASS

Qualification date:2026-10-29. **Production execution authorized=NO.**
This qualifies local administrative code, not an executed Production recovery.

## Starting authority

HEAD, origin/main and direct `git ls-remote origin refs/heads/main` all matched
`2131dbfc21d3fec80473690996ad676a1047ff3c` before implementation. The canonical
Vercel alias independently returned that exact SHA, Production READY deployment
`dpl_3rFq8rJSVPFe2KSgYtj7Q71cRrCW`. Migration0036's repository and Production
checksums match `ae7ebcef901515327401ba99a545dd050c3fbdcc5a73c4a082cff8008137d4ac`.

One bounded read-only Production preflight at2026-10-29T15:01:39.272804Z verified
Neon `frosty-meadow-86426142`, branch `br-late-field-za45nub7`, endpoint
`ep-square-morning-zawol1zz`, database `neondb`. Server settings independently
confirmed endpoint/branch. All seven retained JSON bodies were still present;
replay recomputed their exact hashes. Canonical recovery rows0, receipts0;
original terminal work/attempts unchanged. Only seven exact retained bodies plus
bounded canonical context were exported to private ephemeral local qualification.
No credentials were accessed/exported and no provider request was made.

The canonical execution manifest remains byte-identical, SHA256
`bb6da7c4648783034982638ad3e9f84f5c407bdf52e49b3f0d330f9a48113e2f`.
The executor's original canonical terminal allowlist remains pinned to
`ef482d3f28fdee07c90c112a8fb0651c8efb43b994f145977e1849707c21c3d8`.
Existing untracked `.agents/`, `skills-lock.json` and three protected audit scripts
were preserved and excluded from the commit.

## Implementation

`python -m elevenvector_quantitative.recovery_admin` is a private one-shot CLI,
using the existing administrative Python pattern. Default DRY_RUN requires a
valid independently signed, expiring grant. There is no public endpoint, recurring
task, scheduler change, hosted override flag, arbitrary SQL interface or service.
No new Python dependency is needed: signature verification uses system OpenSSH.
See [operator contract](M14_6_PRIVATE_RECOVERY_ADMIN.md).

The owner independently provisions one public Ed25519 key in a fixed owner-only
local trust file outside the repository. Grants cannot supply/replace this trust
root. The implementation does not create a real signer configuration, sign an
operational grant or embed reusable authorization secrets. Qualification keys
were ephemeral, local-test-only, and removed by fixture teardown.

Exact signed scope binds Production SHA, unchanged manifest hash, all seven
fixture/original-attempt/request/response/team/row/recovery identities, canonical
Production database,540 maximum rows, zero provider calls and executor version.
UTC grant lifetime is at most24 elapsed hours. Hosted verification requires the
exact direct endpoint with certificate-verified TLS, matching database and Neon
server settings, migration checksum and a recent claimed exact-SHA scheduler
receipt. Operator READY verification remains an independent prerequisite.
The grant is reverified in every bounded fixture transaction and immediately
before its first write. Ordinary nonlocal executor calls without a grant retain
the original rejection. Credentials alone confer no permission.

Dry run preflights every fixture in READ ONLY transactions before any execution
write. It does not create/consume a receipt, observation or availability record.
Execution reuses the existing qualified retained-only logic. Each fixture retains
its atomic publication, advisory lock, terminal NOWAIT lock, resource accounting
and immutable receipt. Original terminal reason and exact original attempt IDs
are additionally checked. Receipt row count is checked on repeat. Read-only and
already-recovered returns also enforce the runtime limit.

The seven fixed immutable receipt identities are the durable one-shot consumption
state. A partial interruption may resume the same cohort; completed units are
verified/skipped. Reusing/renewing a grant cannot expand scope or duplicate rows.
No new migration or grant-consumption table is required.

## Disposable PostgreSQL17 proof

Fresh local PostgreSQL17.11, loopback127.0.0.1:55476. Final complete run used a
fresh `elevenvector` database with all existing migrations applied by the standard
local migration tool. Exact genuine retained bodies seeded Production-shaped
attempts, terminal work, mappings and result context; no payload was fabricated.
Neon metadata and claimed-receipt records were simulated only in disposable
schemas. Hosted libpq/TLS metadata was simulated for the hosted-channel test;
no hosted execution or remote test connection was made.

- New authorization tests:31 PASS; administrative PostgreSQL tests:12 PASS.
- Original executor database tests:16 PASS within the full suite.
- Exact replay:7 immutable receipts,540 canonical statistics,540 observation
  markers,540 availability records,14 team groups. Rizespor80, Inter78,
  Rosenborg76, Slask76, Mjallby76, Vicenza76, Lille78.
- Same authorization dry run then execution succeeds; repeat inserts0. Original
  terminal attempts/work and activation boundary remain unchanged.
- Before-publication cutoffs exclude recovered evidence; later cutoffs admit it.
  Existing feature snapshot/hash remains unchanged. Additional local triggers
  reject any insert/update/delete to historical feature/prediction/prospective/
  market/decision tables during recovery; execution still succeeds. The local
  non-feature snapshot sets were empty; no nonempty historical prediction replay
  is claimed or fabricated.
- Provider/acquisition/scheduler dispatch traps observed0 calls; provider request
  rows remain0. No transport or scheduler is constructed by the execution path.
- Real scheduler-global-lock coexistence passes. Fixture lock contention and
  immutable receipt UPDATE/DELETE refusal pass.
- Crash during second fixture leaves exactly80 rows/1 receipt from the committed
  first fixture, rolls back the second; restart inserts460, then repeat inserts0.
- Ingestion/availability/receipt failures and backend termination/reconnect roll
  back atomically; invalid preimages fail the full dry preflight before writes.
- Default denial, missing/forged/wrong-namespace signatures, insecure/symlink/
  missing trust, expired/future/overlong grants, changed SHA/hash/database/
  fixtures/attempt/rows/provider limits, malformed/duplicate/oversized JSON,
  wrong migration/latest receipt, invalid retained hash and terminal drift pass.
- CLI default DRY_RUN and explicit execution were exercised against the real
  disposable database through a test-only connection factory; hosted TLS
  connection parameters are asserted. An attempted dry-run write is refused by
  PostgreSQL itself. Late dry-run runtime exhaustion cannot return success.

Existing per-fixture45s/750000-byte bounds and statement40s/lock1s limits are
unchanged. Every unit, including signed authority SQL, uses the existing complete
SQL application-byte counter. Retained body size is bounded before fetch and units
are processed sequentially; bodies are not accumulated in command results.
Provider quota and protected reserve remain unchanged because provider calls=0.

## Mandatory verification

- Final complete PostgreSQL-enabled suite: **924 passed,10 established skips**,
  0 failures/errors,113.08s. Skips are the9 pre-existing cardinality capture
  cases and1 opt-in result-repair capture; all16 original recovery cases and
  all43 new authorization/administration cases executed.
- `make verify`:PASS;599 non-database tests passed,335 database cases deselected
  there and separately covered by the complete PostgreSQL-enabled run.
- Ruff lint/format:PASS. Typecheck:PASS. `npm run build`:PASS.
- Repository sanity, secret guard, `git diff --check`:PASS.

An initial full-suite invocation lacked the standard public-schema migrations
and was stopped; those were local harness setup errors, not suppressed test
failures. The correctly initialized suite passed923/10 before final runtime
hardening; the final fresh-database run passed924/10 afterward. One early focused
test used the wrong local trigger name; that test setup was corrected and the
complete corrected suite passed. No assertions were weakened.

Ephemeral logs, JUnit, bounded preflight SQL/redacted evidence and genuine replay
are under `/private/tmp/ev-m14-6-private-entry`; retained bodies/keys are not Git
artifacts. No test changes the real owner trust configuration.

## Scope and next gate

Production recovery executed=NO; Production mutations0; manual Production
scheduler/provider calls0; pushes0; deployments0; Production migrations0;
QStash changes0; secret changes0; research/model changes0; new heartbeats0.
Migration required=NO. Protected scripts retain their original SHA256 hashes.
External incremental cost=$0/GBP0.

One local commit contains only the private CLI, narrow executor extension,
corresponding tests and these operator/qualification documents. Future Production
execution still requires separate explicit authorization, independently provisioned
owner trust, a valid signed exact-scope grant and fresh authority/evidence preflight.
