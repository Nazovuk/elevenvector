"""Private, signed, fixed-manifest M14.6 administration. Default mode is DRY_RUN.

No trust bootstrap, HTTP endpoint, transport, scheduler or arbitrary SQL interface.
The owner provisions the public signer independently, outside this repository.
The seven immutable receipt identities are the one-shot operation's durable state.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg

from . import statistics_recovery as recovery
from .db_safety import LOCAL_HOSTS
from .recovery_authority import resolve_release
from .scheduler_budget import SchedulerBudgetExceeded, SchedulerYield

MANIFEST_SHA256 = "bb6da7c4648783034982638ad3e9f84f5c407bdf52e49b3f0d330f9a48113e2f"
MIGRATION_SHA256 = "ae7ebcef901515327401ba99a545dd050c3fbdcc5a73c4a082cff8008137d4ac"
EXECUTION_MANIFEST = recovery.MANIFEST.with_name("M14_6_RECOVERY_EXECUTION_MANIFEST.json")
DATABASE = {
    "project_id": "frosty-meadow-86426142",
    "branch_id": "br-late-field-za45nub7",
    "endpoint_id": "ep-square-morning-zawol1zz",
    "database": "neondb",
}
SIGNER = "elevenvector-recovery-owner"
NAMESPACE = "elevenvector-m14.6-recovery"
# No CLI/env override: authority cannot travel with the submitted grant/key.
TRUST_FILE = Path.home() / ".config/elevenvector/recovery_allowed_signers"
MAX_DOCUMENT_BYTES = 16_384
MAX_SIGNATURE_BYTES = 4_096


class AuthorizationError(ValueError):
    """A controlled, credential-free denial code."""


@dataclass(frozen=True)
class Authorization:
    document: bytes
    signature: bytes


@dataclass(frozen=True)
class ReadOnlyInspection:
    """Internal read-only scope; never accepted as execution authorization."""

    production_sha: str | None = None
    deployment_id: str | None = None


def execution_manifest():
    raw = EXECUTION_MANIFEST.read_bytes()
    if hashlib.sha256(raw).hexdigest() != MANIFEST_SHA256:
        raise AuthorizationError("RECOVERY_EXECUTION_MANIFEST_INTEGRITY")
    manifest = json.loads(raw)
    units = recovery.canonical_units()
    if (
        len(manifest["fixtures"]) != 7
        or sum(f["expected_statistics_rows"] for f in manifest["fixtures"]) != 540
        or any(
            {k: f[k] for k in units[f["fixture_id"]]} != units[f["fixture_id"]]
            for f in manifest["fixtures"]
        )
    ):
        raise AuthorizationError("RECOVERY_EXECUTION_MANIFEST_SCOPE")
    return manifest


def grant_scope():
    """Public unsigned scope only; this function grants no execution authority."""
    release = resolve_release()
    return {
        "schema": "m14.6-private-recovery-grant-v2",
        "operation": recovery.EXECUTOR_VERSION,
        "production_sha": release.sha,
        "production_deployment_id": release.deployment_id,
        "manifest_sha256": MANIFEST_SHA256,
        "database": dict(DATABASE),
        "fixtures": execution_manifest()["fixtures"],
        "max_statistics_rows": 540,
        "provider_calls": 0,
    }


def _read_bounded(path, limit):
    with Path(path).open("rb") as stream:
        raw = stream.read(limit + 1)
    if not raw or len(raw) > limit:
        raise AuthorizationError("RECOVERY_AUTHORIZATION_SIZE")
    return raw


def _trusted_signer():
    """Owner-only trust directory/file; never accept a key inside the grant."""
    parent = TRUST_FILE.parent
    for path in (parent, TRUST_FILE):
        info = path.lstat()
        if (
            stat.S_ISLNK(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or (path == parent and not stat.S_ISDIR(info.st_mode))
            or (path == TRUST_FILE and not stat.S_ISREG(info.st_mode))
        ):
            raise AuthorizationError("RECOVERY_SIGNER_TRUST_PERMISSIONS")
    fd = os.open(TRUST_FILE, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise AuthorizationError("RECOVERY_SIGNER_TRUST_PERMISSIONS")
        raw = stream.read(8193)
    fields = raw.decode("ascii").strip().split()
    if len(raw) > 8192 or len(fields) != 3 or fields[:2] != [SIGNER, "ssh-ed25519"]:
        raise AuthorizationError("RECOVERY_SIGNER_TRUST_FORMAT")
    return raw


def verify_authorization(authorization):
    if not isinstance(authorization, Authorization):
        raise AuthorizationError("RECOVERY_SIGNED_AUTHORIZATION_REQUIRED")
    if (
        not isinstance(authorization.document, bytes)
        or not isinstance(authorization.signature, bytes)
        or not 0 < len(authorization.document) <= MAX_DOCUMENT_BYTES
        or not 0 < len(authorization.signature) <= MAX_SIGNATURE_BYTES
    ):
        raise AuthorizationError("RECOVERY_AUTHORIZATION_SIZE")
    trust = _trusted_signer()
    # Only public signature/key material is written; never a private key or DSN.
    with tempfile.TemporaryDirectory(prefix="ev-recovery-verify-") as directory:
        signer_file = Path(directory) / "allowed_signers"
        signature_file = Path(directory) / "signature"
        signer_file.write_bytes(trust)
        signature_file.write_bytes(authorization.signature)
        checked = subprocess.run(
            [
                "/usr/bin/ssh-keygen",
                "-Y",
                "verify",
                "-f",
                str(signer_file),
                "-I",
                SIGNER,
                "-n",
                NAMESPACE,
                "-s",
                str(signature_file),
            ],
            input=authorization.document,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    if checked.returncode != 0:
        raise AuthorizationError("RECOVERY_AUTHORIZATION_SIGNATURE_INVALID")
    grant = json.loads(authorization.document, object_pairs_hook=_unique_keys)
    scope = grant_scope()
    if (
        not isinstance(grant, dict)
        or set(grant) != set(scope) | {"not_before", "expires_at"}
        or json.dumps({k: grant[k] for k in scope}, sort_keys=True)
        != json.dumps(scope, sort_keys=True)
    ):
        raise AuthorizationError("RECOVERY_AUTHORIZATION_SCOPE")
    if not all(isinstance(grant[k], str) for k in ("not_before", "expires_at")):
        raise AuthorizationError("RECOVERY_AUTHORIZATION_TIME")
    start, end = (datetime.fromisoformat(grant[k]) for k in ("not_before", "expires_at"))
    now = datetime.now(UTC)
    if (
        start.utcoffset() != timedelta(0)
        or end.utcoffset() != timedelta(0)
        or not start <= now < end
        or not timedelta(0) < end - start <= timedelta(hours=24)
    ):
        raise AuthorizationError("RECOVERY_AUTHORIZATION_TIME")
    return grant


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AuthorizationError("RECOVERY_AUTHORIZATION_DUPLICATE_KEY")
        result[key] = value
    return result


def authorize_unit(connection, fixture_id, authorization):
    """Called inside each bounded transaction, including dry run; always reverify."""
    inspection = isinstance(authorization, ReadOnlyInspection)
    if inspection:
        if connection.execute("SHOW transaction_read_only").fetchone() != ("on",):
            raise AuthorizationError("RECOVERY_READ_ONLY_REQUIRED")
        grant = grant_scope()
        if (authorization.production_sha, authorization.deployment_id) != (
            grant["production_sha"],
            grant["production_deployment_id"],
        ):
            raise AuthorizationError("RECOVERY_RELEASE_CHANGED")
    else:
        grant = verify_authorization(authorization)
    unit = next((f for f in grant["fixtures"] if f["fixture_id"] == fixture_id), None)
    if unit is None:
        raise AuthorizationError("RECOVERY_AUTHORIZATION_FIXTURE")
    if connection.info.host not in LOCAL_HOSTS:
        host = connection.info.host
        if (
            host.split(".")[0] != DATABASE["endpoint_id"]
            or not host.endswith(".neon.tech")
            or not connection.pgconn.ssl_in_use
            or connection.info.get_parameters().get("sslmode") != "verify-full"
        ):
            raise AuthorizationError("RECOVERY_DATABASE_CHANNEL")
    identity = connection.execute(
        "SELECT current_database(),current_setting('neon.endpoint_id',true),"
        "current_setting('neon.branch_id',true),clock_timestamp() LIMIT 1"
    ).fetchone()
    if identity[:3] != (DATABASE["database"], DATABASE["endpoint_id"], DATABASE["branch_id"]):
        raise AuthorizationError("RECOVERY_DATABASE_IDENTITY")
    if not inspection and not (
        datetime.fromisoformat(grant["not_before"])
        <= identity[3]
        < datetime.fromisoformat(grant["expires_at"])
    ):
        raise AuthorizationError("RECOVERY_DATABASE_CLOCK")
    migration = connection.execute(
        "SELECT checksum FROM schema_migrations WHERE "
        "version='0036_m14_6_statistics_recovery.sql' LIMIT 1"
    ).fetchone()
    if migration != (MIGRATION_SHA256,):
        raise AuthorizationError("RECOVERY_DATABASE_MIGRATION")
    latest = connection.execute(
        "SELECT code_commit,trigger_source FROM football_scheduler_runs WHERE started_at>=%s "
        "AND started_at<=%s ORDER BY started_at DESC,id DESC LIMIT 1",
        (identity[3] - timedelta(hours=24), identity[3]),
    ).fetchone()
    if latest != (grant["production_sha"], "QSTASH_SCHEDULE_CLAIMED"):
        raise AuthorizationError("RECOVERY_PRODUCTION_SHA_UNVERIFIED")
    return unit


def administer(connection, authorization=None, *, execute=False):
    """Preflight all seven before any writes. Receipts bound all restarts to540 rows."""
    if execute:
        grant = verify_authorization(authorization)
    else:
        grant = grant_scope()
        authorization = ReadOnlyInspection(
            grant["production_sha"], grant["production_deployment_id"]
        )
    planned = [
        recovery.recover_fixture(
            connection, f["fixture_id"], authorization=authorization, dry_run=True
        )
        for f in grant["fixtures"]
    ]
    if sum(r.get("expected_rows", 0) for r in planned) > 540:
        raise AuthorizationError("RECOVERY_PLANNED_ROWS_EXCEEDED")
    results = planned
    if execute:
        results = [
            recovery.recover_fixture(connection, f["fixture_id"], authorization=authorization)
            for f in grant["fixtures"]
        ]
    return {
        "mode": "EXECUTE" if execute else "DRY_RUN",
        "manifest_sha256": MANIFEST_SHA256,
        "provider_calls": 0,
        "expected_statistics_rows": sum(r.get("expected_rows", 0) for r in planned),
        "inserted_rows": sum(r["inserted_rows"] for r in results),
        "fixtures": results,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorization", type=Path)
    parser.add_argument("--signature", type=Path)
    parser.add_argument("--execute", action="store_true", help="requires signed exact-scope grant")
    args = parser.parse_args(argv)
    try:
        authorization = None
        if args.execute:
            if args.authorization is None or args.signature is None:
                raise AuthorizationError("RECOVERY_SIGNED_AUTHORIZATION_REQUIRED")
            authorization = Authorization(
                _read_bounded(args.authorization, MAX_DOCUMENT_BYTES),
                _read_bounded(args.signature, MAX_SIGNATURE_BYTES),
            )
            verify_authorization(authorization)  # Execute denial precedes connection.
        else:
            grant_scope()  # Validate pinned manifest before opening a read connection.
            if args.authorization is not None or args.signature is not None:
                raise AuthorizationError("RECOVERY_DRY_RUN_DOES_NOT_ACCEPT_GRANT")
        dsn = os.environ.get("ELEVENVECTOR_RECOVERY_DATABASE_URL")
        if not dsn:
            raise AuthorizationError("RECOVERY_DATABASE_NOT_CONFIGURED")
        with psycopg.connect(dsn, autocommit=True, sslmode="verify-full") as connection:
            result = administer(connection, authorization, execute=args.execute)
    except (
        OSError,
        ValueError,
        psycopg.Error,
        subprocess.SubprocessError,
        SchedulerBudgetExceeded,
        SchedulerYield,
    ) as error:
        # Never print a DSN, provider body, signature, grant or driver error text.
        reason = str(error) if isinstance(error, AuthorizationError) else type(error).__name__
        print(json.dumps({"status": "DENIED", "reason": reason}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    # Keep the grant's class/module identity stable when invoked with python -m.
    from .recovery_admin import main as entry

    raise SystemExit(entry())
