# M14.6 release authority repair — final qualification

M14_6_RELEASE_AUTHORITY_REPAIR = PASS

Local qualification only. No push, deployment, Production dry-run/recovery or
operational execution grant was performed. This supersedes the incomplete local
qualification blocked by loss of the temporary retained replay capture.

## Authority and preserved implementation

Initial HEAD30a1fb25175e45e77039867df22f7a045fedccd8; canonical Vercel Production
READY at e4674f983d93a2e6edd59cf8c2ecdf17d0941270,
dpl_FE26kCQ5h8Vjg1yas59DVUTECh6N. Exact manifest SHA256
bb6da7c4648783034982638ad3e9f84f5c407bdf52e49b3f0d330f9a48113e2f unchanged.
Existing six uncommitted files were hashed before work; all original contents
were preserved (administrative documentation only received an append).

Root cause: fixed Production SHA authority became stale upon its own deployment.
The preserved repair resolves current canonical Vercel alias/deployment/alias
through fresh authenticated, bounded TLS reads. It verifies canonical team/project,
Production READY, exact deployment and matching metadata/Git commit. No source SHA
constant, caller SHA override, identity file or cached authority is accepted.
Grant schema v2 binds independently verified deployment ID and SHA alongside the
unchanged manifest/database/seven-unit/540-row/zero-provider scope. Old grants fail
following promotion. Grant-free inspections still require database READ ONLY and
revalidate their original release. EXECUTE still requires owner Ed25519 signature,
validity and immediate pre-write authority verification; default nonlocal denial
and receipt/locking/rollback semantics are preserved. No new infrastructure service
or public endpoint. Future operational credential provisioning/activation is outside
this local proof; no Vercel auth store or operational bearer was accessed.

## Genuine private evidence recovery

Bounded local search found no exact capture. Explicitly authorized authenticated
Neon SELECT exported only the seven manifest-pinned statistics responses and their
identity/terminal/provenance metadata. Database identity was enforced in the SELECT:
neondb,branch br-late-field-za45nub7,endpoint ep-square-morning-zawol1zz. Every UUID,
provider match ID, original attempt ID, request fingerprint, retained SHA256,
original acquisition timestamp, INVALID_SCHEMA/TERMINAL state and normalized row
count was checked against the pinned manifests. Bodies are genuine retained JSON;
no provider fetch or synthetic replacement was used.

Existing replay setup also needs result_context, which is absent from statistics
bodies. Separate explicit user approval was obtained before exporting exactly seven
canonical FINAL result contexts (scores, original observed_at and content_hash).
Latest contexts predating the original October29 capture were retained, without
inventing values or altering timestamps. No other cohort/records were exported.

Durable capture:data/test-evidence/m14-6/retained-replay.json (repository-relative).
Directory0700; capture/export/context/provenance files0600. Existing data/ ignore
rule excludes all raw evidence from Git. Optional ELEVENVECTOR_RECOVERY_REPLAY_PATH
is retained, but tests default to this durable location and fail clearly for a
missing/insecure/mismatched capture when database tests are requested. No automatic
Production export occurs. A future loss requires explicit exact-cohort export
approval; preserve the private folder in local backups.

Capture SHA256:ae21297e490fae34b7048ea5402b3db9d0b37302b00937118e62afdb6a6d00d7

| Provider match | Fixture UUID | Retained response SHA256 | Rows |
|---|---|---|---:|
| 1321764623 | 46488250-b676-4f31-a7f4-6920589cf5f7 | 6b12c8f26165d72f8bb4eda2dfbd552ce2c2ef6c02bd99ab0936b107b7b170c0 | 76 |
| 1319170775 | 6c3503e8-46e8-4939-8d8d-037bcd6ab6fa | 345935cc6e01537e2ef00372c48843333b801fa73787261e8b6462c3362fa5e6 | 78 |
| 1362918983 | 9ca83f07-b442-4456-ab31-55bafa066718 | 9b26bb759f8bbcbf876a897795191edf680f4c8e6ade53108a3a2f170f9d4da3 | 76 |
| 1271646680 | adb409ac-146a-48fd-a358-43f4e148ac01 | 60e9724c7895bd98cbb0cc13b8fff58ffab9efba5661b3085afc202bdc8b5e8b | 76 |
| 1348349012 | da575d47-a08e-4aa9-9b96-0bc4a0666380 | 7ae9e7569772185317f16af805ec1eb8e2d056fec3f14f10b07aba506f213a99 | 80 |
| 1272056862 | f028367c-659c-4559-9645-f585a21ecdf3 | 579b1656589fa5305a0b3fc35951aaca4394b4ba5dae86443fd6819d38a93540 | 76 |
| 1321413160 | f0327000-9da6-4bd7-9b90-eafc058daad2 | 33f8d409fa94335197da715c03f5cc490ed28ea022cb5c26a91061bba29ac6b1 | 78 |

Total:7 fixtures,14 team groups,540 statistics rows.

## Executed qualification

Clean disposable PostgreSQL17 on127.0.0.1:54341; migrations applied locally only.
35 formerly blocked administrative/recovery tests:35 passed,19.85s,using durable
path without temporary-file environment override. Execution proves540 statistics,
540 observation markers,540 availability records,7 immutable receipts; repeat0,
crash/restart80+460; scheduler coexistence and atomic rollback; terminal markers,
historical snapshots and activation boundary preserved; dispatch traps0.

Final complete suite from documented python/ working directory, fresh disposable
database:952 passed,10 established intentional skips,0 errors/failures,114.27s.
Authority-binding/releaseA-B-C transitions:19 passed. Ed25519/admin policy:33 passed.
Administrative database:19 passed. Recovery executor:16 passed. Genuine replay
subsets ran, not skipped. The10 unrelated established missing-capture skips match
the prior suite baseline. The first full invocation from repository root had one
existing cwd-relative file lookup failure (951 passed); reran from python/ on a
fresh local database without modifying that test or weakening any assertion.

make verify PASS:620 passed,342 DB deselected there and covered in fullPG.
Lint/format,typecheck,optimized build,secret guard,git diff --check PASS.
Logs/JUnit:/private/tmp/ev-retained-evidence-recovery/.

Migration required:NO. One local commit after qualification; Production activation
requires separate authorization. Production writes/provider/scheduler calls/QStash
changes/push/deploy/operational grants0. Protected audit script hashes unchanged.
Raw provider captures and credentials are not committed. External cost:$0/GBP0.
