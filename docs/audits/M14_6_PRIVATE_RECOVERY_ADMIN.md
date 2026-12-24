# M14.6 private recovery administration

Implementation qualification is separate from Production execution authority.
**No Production execution is authorized by this document, commit or release.**
The canonical execution manifest remains unchanged and `execution_authorized=false`.

## Mechanism

Use the existing Python administrative-command pattern:

```sh
cd python
../.venv/bin/python -m elevenvector_quantitative.recovery_admin
```

Default mode is `DRY_RUN` and requires no signed grant. Omit both grant arguments
for inspection; supplying either is rejected. EXECUTE requires valid signed
authorization before a database connection is opened. There is no public endpoint, recurring task,
scheduler integration, migration, general SQL facility or environment override.
This command does not read `.env` files or silently choose a database. A future
operator supplies the already authorized direct connection through
`ELEVENVECTOR_RECOVERY_DATABASE_URL`; the CLI requires `sslmode=verify-full`.
Credentials and grants are never printed. Driver errors are reduced to class names.

## Independent authorization

The owner must separately approve the exact execution and provision their public
Ed25519 signing key through an independent trusted local configuration path:

`~/.config/elevenvector/recovery_allowed_signers`

The directory must be owner-only (`0700`); its regular, nonsymlink file must be
owner-only (`0600`) and contain exactly one OpenSSH allowed-signers record:

```text
elevenvector-recovery-owner ssh-ed25519 <OWNER_PUBLIC_KEY_BASE64>
```

No key is shipped/provisioned by the application or accepted from the submitted
grant, CLI arguments or environment. The private signing key stays with the owner.
No reusable authorization secret is embedded in source. OpenSSH verification uses
`/usr/bin/ssh-keygen -Y verify`, fixed principal `elevenvector-recovery-owner`, and
fixed namespace `elevenvector-m14.6-recovery`. Public temporary verification files
are deleted automatically. The implementation never signs an operational grant.

A grant is the exact dictionary returned by `recovery_admin.grant_scope()`, plus
UTC ISO timestamps `not_before` and `expires_at` (maximum elapsed lifetime24h).
It binds the independently resolved active Production SHA and deployment ID, execution-manifest
SHA256 `bb6da7c4648783034982638ad3e9f84f5c407bdf52e49b3f0d330f9a48113e2f`,
the full seven pinned fixture/attempt/request/response/team/row/recovery identities,
540 maximum statistics rows, zero provider calls and this executor version.
Extra fields, alternate fixtures, boolean/numeric substitutions and duplicate
JSON keys are rejected. Editing a manifest flag or possessing database credentials
does not confer authority. The owner signs the exact grant bytes independently:

```sh
# OWNER ACTION ONLY, after separate explicit authorization; not run in qualification.
ssh-keygen -Y sign -f /private/owner-signing-key \
  -n elevenvector-m14.6-recovery /private/owner-approved-grant.json
```

Changing the public trust key is a separate owner action, not a command feature.
Removing the trusted signer revokes subsequent unit admission. Each EXECUTE unit verifies
the signature, local and database clocks, fixed manifest, database and current
Production receipt; verification repeats immediately before the first write.

## Database and Production identity

Fixed authority is Neon project `frosty-meadow-86426142`, Production branch
`br-late-field-za45nub7`, direct endpoint `ep-square-morning-zawol1zz`, database
`neondb`. Hosted connections require that exact direct endpoint label under
`.neon.tech`, TLS and `verify-full`; a pooled, alternate or unrelated hostname is
refused. Server-side `current_database()`, `neon.endpoint_id` and `neon.branch_id`
must independently match. Migration0036 checksum must match the qualified version.
The latest scheduler receipt inside the previous24h must be genuinely claimed
QStash with the exact freshly verified Production SHA; no scheduler invocation is performed.
If any authority has drifted or a recent natural receipt is unavailable, stop.
The operator must also reconfirm current Vercel READY authority before a separately
authorized execution; the command does not fetch Vercel credentials or call its API.

Local disposable testing exercises the same grant and SQL verification, using
test-only Neon identity settings and a synthetic scheduler receipt in an isolated
database. Local-only execution through the original executor remains unchanged.
Hosted default rejection remains; only the independently verified exact grant
enables the narrow existing executor, never arbitrary statements or fixtures.

## Dry run and future execution

Dry run validates all seven retained bodies and preimages, mappings, terminal
markers, exact original attempt IDs, expected rows, recovery identities and any
existing receipts. Each fixture uses a database-enforced READ ONLY transaction.
It inserts no receipt, observation, ingestion state or availability and consumes
no authorization. Result `expected_statistics_rows` is the remaining work; it is
zero after all seven exact receipts already exist.

**Future command only, requiring separate explicit write authorization:**

```sh
cd python
../.venv/bin/python -m elevenvector_quantitative.recovery_admin \
  --authorization /private/owner-approved-grant.json \
  --signature /private/owner-approved-grant.json.sig --execute
```

The command preflights all seven before its first write, then revalidates each unit
under its transaction before writing. This avoids partial writes for a known bad
later preimage; concurrent drift still rolls back that unit and stops the command.
The operation is bounded to seven fixed units, each at most80 rows in this cohort,
45 seconds and750000 complete SQL application bytes. Do not interpret those as an
unbudgeted seven-fixture scheduler run. Retained payloads are read one unit at a
time and never returned or held in the command's result list.

Each fixture owns one atomic transaction with fixture advisory lock and terminal
row `FOR UPDATE NOWAIT`; statement timeout40s, lock timeout1s. Statistics, markers,
new truthful availability, ingestion state and immutable receipt commit together.
The scheduler global lock is never acquired, changed or paused. A mismatch,
content conflict, resource refusal or SQL failure rolls back that fixture.
Previously committed fixtures remain valid and are verified/skipped on restart.

## One-shot semantics and preservation

One authorization covers one fixed logical seven-fixture operation, not a reusable
generic permission. Existing immutable recovery identities/receipts are its durable
consumption state; there is no new grant table or migration. Completing the cohort
consumes all possible540 row identities. Reusing the grant, even concurrently,
cannot expand its scope or insert another copy. An incomplete operation may resume
within its validity interval; after expiry a separately approved renewal can only
resume the same fixed receipt identities, never another cohort.

Original INVALID_SCHEMA attempts and TERMINAL work/retry markers stay unchanged.
Historical features, predictions, prospective evidence, markets and decisions are
not materialized or rewritten. New availability uses the database publication
clock; no backdating or historical prediction rebuild is permitted. Highlightly,
acquisition and scheduler dispatch are absent from the call path.

Expected first execution:540 statistics,540 observation markers,540 availability,
7 immutable receipts and7 ingestion-state upserts. No original terminal updates,
provider requests, historical snapshot writes or QStash changes. Postflight must
reconcile these counts and original fingerprints. Stop on any deviation; do not
delete immutable evidence as a rollback strategy after a committed fixture.

## Administrative authorization repair

Release authority is resolved afresh through authenticated Vercel API metadata,
not a source SHA constant. Grant schema v2 binds both deployment ID and source SHA.
No CLI/env value or metadata file supplies release identity. Old v1 grants and
grants for an earlier SHA/deployment fail exact-scope comparison.

Grant-free inspection command (not executed against Production in qualification):

```sh
cd python
../.venv/bin/python -m elevenvector_quantitative.recovery_admin
```

Inspection validates the unchanged pinned manifest before connecting, then each
fixture begins READ ONLY before any authority/evidence query. The internal
ReadOnlyInspection scope is refused on every execution path. Both read and write
paths verify the canonical TLS endpoint, database/branch identity, migration0036
checksum and latest24h claimed scheduler SHA. Only EXECUTE verifies/consumes the
signed authority. No trust or operational grant is provisioned by this repair.

## Independent active-release verification

The private CLI reads a separately authorized Vercel API bearer credential only
from ELEVENVECTOR_RECOVERY_VERCEL_TOKEN. This is a credential, never an identity
override; no operational credential was accessed/provisioned by qualification.
The caller must use an existing authorized credential with read access to the
canonical project. Missing credentials fail closed. Tokens are not command-line
arguments, outputs, files or grants. The CLI never reads the Vercel auth store.

It uses verified TLS to api.vercel.com only, with no proxy/redirect handling,
three fixed GETs: canonical alias, exact referenced deployment (withGitRepoInfo),
then canonical alias again. Team/project/alias are fixed. Both alias observations
must resolve to the same deployment; the deployment must be Production READY
with one canonical alias and matching Git source/meta SHA. Response Date must
be within30s, Age zero, each JSON body<=32768 bytes and each request bounded.
No metadata cache exists. HTTPS/HTTP/JSON/freshness/ambiguity failures deny access.
Official contracts:
https://vercel.com/docs/rest-api/aliases/get-an-alias
https://vercel.com/docs/rest-api/deployments/get-a-deployment-by-id-or-url

Every inspection unit must still match the original freshly resolved release;
a promotion mid-inspection refuses admission. EXECUTE verifies the signed v2
scope against freshly resolved authority before connection, each unit and before
writes; no old grant survives promotion, including a same-SHA redeployment with a
different deployment ID. SQL independently checks the latest24h claimed scheduler
commit, canonical Neon identity and migration0036. A newly promoted release may
remain blocked until its genuine scheduler receipt exists. No scheduler is invoked.

Authority verification is read-only Vercel control-plane traffic, not a football
provider call. It creates no infrastructure service or public endpoint. Actual
Production CLI inspection/recovery still needs separate explicit authorization.

## Durable private qualification evidence

The retained replay capture is local-only at
`data/test-evidence/m14-6/retained-replay.json` (relative to repository root),
inside Git-ignored `data/`. Directory permissions0700; capture/source/provenance
files0600. No raw provider response or result-context export is committed.
`ELEVENVECTOR_RECOVERY_REPLAY_PATH` remains an explicit optional local override;
no temporary path or silently missing replay dependency is required. Database
qualification fails clearly if its capture is missing/insecure, rather than
skipping genuine recovery verification. Capture loading verifies the exact seven
fixture IDs, original attempts, request/response hashes against immutable manifests.
The recovery executor independently rechecks timestamps, mappings and row counts.

The restored seven responses came from one explicitly bounded authenticated Neon
SELECT; a separately approved SELECT supplied only the seven canonical final-result
contexts required by the existing tests. Response values, original acquisition
clocks and context observation clocks/hashes were preserved. Normalized rows540,
team groups14. Export source files and local `provenance.json` remain access-controlled
beside the capture. Public qualification records retain only hashes/counts, not
raw responses. Protect this directory in local backups; re-export requires exact
cohort authorization again if it is lost. No test automatically contacts Production.
