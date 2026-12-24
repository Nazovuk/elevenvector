# M14.6 administrative authorization repair qualification

Verdict: PASS. Local qualification only; no Production inspection command or
recovery execution was performed.

## Authority and root causes

HEAD, origin/main and direct remote main were verified at
e4674f983d93a2e6edd59cf8c2ecdf17d0941270 before editing.
Vercel dpl_FE26kCQ5h8Vjg1yas59DVUTECh6N was independently verified READY with
the canonical Production alias. Authenticated Neon Production SELECT at
2026-11-01T10:59:08.765257Z returned neondb, ep-square-morning-zawol1zz,
br-late-field-za45nub7 and latest scheduler SHA e4674f983d93a2e6edd59cf8c2ecdf17d0941270.
Migration0036 checksum:
ae7ebcef901515327401ba99a545dd050c3fbdcc5a73c4a082cff8008137d4ac.
Manifest checksum unchanged:
bb6da7c4648783034982638ad3e9f84f5c407bdf52e49b3f0d330f9a48113e2f.

Root causes: INCORRECT_DRY_RUN_AUTHORIZATION_ORDER and STALE_RELEASE_SHA_BINDING.
CLI main previously verified a signed execution grant before distinguishing modes;
both the grant scope and latest scheduler check pinned the obsolete2131 release.
The reviewed authority now pins the independently verified e467 release and
records its deployment ID. No user/env supplied SHA override exists.
Future release changes require a separate reviewed authority requalification;
an old signed grant cannot authorize the updated release scope.

## Correction and security

Default DRY_RUN verifies manifest before connection without reading signer/grant
material. Every unit enters database-enforced READ ONLY before inspecting the
canonical TLS endpoint, database/branch, migration, latest24h claimed release and
exact retained evidence. Its internal inspection scope is rejected for writes.

EXECUTE still verifies Ed25519 signature, owner-only trusted signer, expiry,
exact release/manifest/seven units/540-row/zero-provider scope before connection,
inside unit transactions and immediately before writes. Default nonlocal denial,
immutable receipts, advisory locks, retries/idempotency and atomic rollback stay
unchanged. No grants or trust configuration were provisioned.

## Executed verification

Clean disposable PostgreSQL17, newly initialized localhost cluster port54339,
all migrations applied locally. Complete suite:933 passed,10 established skips,
zero failures/errors,671.98 seconds. No new skips; missing local captures for older
result/cardinality replay tests are the same established intentional skips.
The genuine retained seven-fixture recovery/admin database tests were executed,
not skipped, using the existing local retained replay.

Verified grant-free dry-run0 writes; READ ONLY rejects injected INSERT;
wrong identity/migration/SHA/retained preimages fail before mutations; old/expired/
invalid/altered grants denied; inspection cannot execute. Real Ed25519 verification
used disposable test keys only. Execution produced540 canonical rows,540 observation
markers,540 availability records and7 immutable receipts. Repeat inserted0;
crash/restart retained80 then inserted460. Fixture/scheduler lock coexistence,
rollback and historical snapshot/terminal/boundary immutability passed.
Provider and scheduler dispatch traps remained0.

make verify: PASS (601 tests;342 database tests deselected there and covered in
the full PG run). Lint/format, typecheck, optimized build, secret guard and
git diff --check PASS. An initial overlapping run had a five-second signature
verification timeout and stale grant-bearing CLI test; an interrupted full run
left disposable seed rows. Corrected CLI test, recreated disposable database,
ran full suite serially. Signature timeout and all safety limits were unchanged.

Evidence: /private/tmp/ev-admin-auth-repair/clean-full.log and clean-full.xml,
verify.log,build.log and migration logs. PostgreSQL cluster stopped after proof.

## Boundaries

Migration required:NO. One local commit only. No push/deployment/Production writes,
Production dry-run/recovery, operational grant, manual provider/scheduler call,
QStash/secret/model/research changes. Protected audit hashes unchanged.
This PASS is local repair qualification, not Production activation or recovery
authorization. Any subsequent release/activation requires separate authorization.
External incremental cost:$0/GBP0.
