"""Private administration: genuine SSH signatures, never a Production write grant."""

import json
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from elevenvector_quantitative import recovery_admin as admin

TEST_SHA = "e4674f983d93a2e6edd59cf8c2ecdf17d0941270"


@pytest.fixture(autouse=True)
def verified_test_release(monkeypatch):
    from elevenvector_quantitative.recovery_authority import Release

    monkeypatch.setattr(admin, "resolve_release", lambda: Release("dpl_testA", TEST_SHA))


@pytest.fixture
def signing_owner(tmp_path, monkeypatch):
    # Ephemeral test-only key; no user's trust configuration is created/modified.
    directory = tmp_path / "owner"
    directory.mkdir(mode=0o700)
    key = directory / "test_signer"
    subprocess.run(
        ["/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)],
        check=True,
        capture_output=True,
    )
    public = key.with_suffix(".pub").read_text().split()
    trust = directory / "allowed_signers"
    trust.write_text(f"{admin.SIGNER} {public[0]} {public[1]}\n")
    trust.chmod(0o600)
    monkeypatch.setattr(admin, "TRUST_FILE", trust)

    def sign(change=None, *, raw=None, namespace=admin.NAMESPACE):
        now = datetime.now(UTC)
        grant = {
            **admin.grant_scope(),
            "not_before": (now - timedelta(minutes=1)).isoformat(),
            "expires_at": (now + timedelta(hours=1)).isoformat(),
        }
        if change:
            change(grant)
        document = raw if raw is not None else json.dumps(grant, sort_keys=True).encode()
        payload = directory / "grant.json"
        signature = directory / "grant.json.sig"
        signature.unlink(missing_ok=True)
        payload.write_bytes(document)
        subprocess.run(
            ["/usr/bin/ssh-keygen", "-Y", "sign", "-f", str(key), "-n", namespace, str(payload)],
            check=True,
            capture_output=True,
        )
        return admin.Authorization(document, signature.read_bytes())

    yield sign
    key.unlink(missing_ok=True)


def test_default_deny_before_database_or_trust(capsys, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("database must not be opened without independent authorization")

    monkeypatch.setattr(admin.psycopg, "connect", forbidden)
    assert admin.main(["--execute"]) == 1
    assert "SIGNED_AUTHORIZATION_REQUIRED" in capsys.readouterr().out
    with pytest.raises(admin.AuthorizationError):
        admin.verify_authorization(None)


def test_valid_independent_signature_and_pinned_manifest(signing_owner):
    authorization = signing_owner()
    grant = admin.verify_authorization(authorization)
    assert grant["manifest_sha256"] == admin.MANIFEST_SHA256
    assert len(grant["fixtures"]) == 7
    assert sum(f["expected_statistics_rows"] for f in grant["fixtures"]) == 540
    assert grant["provider_calls"] == 0
    assert admin.execution_manifest()["execution_authorized"] is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("production_sha", "0" * 40),
        ("manifest_sha256", "0" * 64),
        ("max_statistics_rows", 541),
        ("provider_calls", 1),
        ("provider_calls", False),
        ("operation", "generic-production-write"),
        ("extra", "override"),
        ("fixtures", []),
        ("database", {"database": "other"}),
    ],
)
def test_even_signed_scope_changes_are_denied(signing_owner, field, value):
    authorization = signing_owner(lambda grant: grant.update({field: value}))
    with pytest.raises(admin.AuthorizationError, match="SCOPE"):
        admin.verify_authorization(authorization)


@pytest.mark.parametrize(
    "field",
    [
        "fixture_id",
        "provider_match_id",
        "original_attempt_id",
        "request_fingerprint",
        "response_hash",
        "recovery_identity",
    ],
)
def test_exact_fixture_identity_is_signed_and_immutable(signing_owner, field):
    def alter(grant):
        grant["fixtures"][0][field] = "changed"

    with pytest.raises(admin.AuthorizationError, match="SCOPE"):
        admin.verify_authorization(signing_owner(alter))


@pytest.mark.parametrize(
    "failure",
    [
        "signature",
        "namespace",
        "permissions",
        "symlink",
        "missing_trust",
        "expired",
        "future",
        "long_lived",
        "malformed",
        "duplicate",
        "oversized",
    ],
)
def test_authentication_refusals(signing_owner, failure, tmp_path):
    def change(grant):
        if failure == "expired":
            grant["expires_at"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
        if failure == "future":
            grant["not_before"] = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
        if failure == "long_lived":
            grant["expires_at"] = (datetime.now(UTC) + timedelta(days=2)).isoformat()

    raw = b"[]" if failure == "malformed" else None
    if failure == "duplicate":
        raw = b'{"a":1,"a":2}'
    authorization = signing_owner(
        change, raw=raw, namespace="wrong" if failure == "namespace" else admin.NAMESPACE
    )
    if failure == "signature":
        authorization = admin.Authorization(authorization.document + b" ", authorization.signature)
    if failure == "oversized":
        authorization = admin.Authorization(b"x" * 16385, authorization.signature)
    if failure == "permissions":
        admin.TRUST_FILE.chmod(0o644)
    if failure == "missing_trust":
        admin.TRUST_FILE.unlink()
    if failure == "symlink":
        original = tmp_path / "public_key_copy"
        admin.TRUST_FILE.rename(original)
        admin.TRUST_FILE.symlink_to(original)
    with pytest.raises((admin.AuthorizationError, OSError)):
        admin.verify_authorization(authorization)


def test_changed_execution_manifest_is_refused(signing_owner, monkeypatch, tmp_path):
    authorization = signing_owner()
    changed = tmp_path / "changed_manifest.json"
    changed.write_bytes(admin.EXECUTION_MANIFEST.read_bytes() + b" ")
    monkeypatch.setattr(admin, "EXECUTION_MANIFEST", changed)
    with pytest.raises(admin.AuthorizationError, match="MANIFEST_INTEGRITY"):
        admin.verify_authorization(authorization)


def test_database_channel_rejected_before_sql(signing_owner):
    authorization = signing_owner()
    for host, tls, mode in (
        ("wrong.neon.tech", True, "verify-full"),
        (admin.DATABASE["endpoint_id"] + ".eu.aws.neon.tech", False, "verify-full"),
        (admin.DATABASE["endpoint_id"] + ".eu.aws.neon.tech", True, "require"),
    ):
        connection = SimpleNamespace(
            info=SimpleNamespace(host=host, get_parameters=lambda: {"sslmode": mode}),
            pgconn=SimpleNamespace(ssl_in_use=tls),
        )
        with pytest.raises(admin.AuthorizationError, match="DATABASE_CHANNEL"):
            admin.authorize_unit(
                connection, admin.grant_scope()["fixtures"][0]["fixture_id"], authorization
            )


def test_cli_defaults_dry_run_and_never_prints_driver_secrets(
    signing_owner, tmp_path, monkeypatch, capsys
):
    import psycopg

    authorization = signing_owner()
    document, signature = tmp_path / "grant", tmp_path / "signature"
    document.write_bytes(authorization.document)
    signature.write_bytes(authorization.signature)
    monkeypatch.setenv("ELEVENVECTOR_RECOVERY_DATABASE_URL", "not-a-real-credential")

    def connect(*args, **kwargs):
        assert kwargs == {"autocommit": True, "sslmode": "verify-full"}
        raise psycopg.OperationalError("sensitive-driver-detail")

    monkeypatch.setattr(admin.psycopg, "connect", connect)
    assert (
        admin.main(["--execute", "--authorization", str(document), "--signature", str(signature)])
        == 1
    )
    out = capsys.readouterr().out
    assert "OperationalError" in out
    assert "sensitive-driver-detail" not in out
    assert "not-a-real-credential" not in out


def test_grant_free_cli_validates_manifest_before_connection(monkeypatch, capsys):
    monkeypatch.delenv("ELEVENVECTOR_RECOVERY_DATABASE_URL", raising=False)
    monkeypatch.setattr(admin, "verify_authorization", lambda *_: pytest.fail("grant accessed"))
    assert admin.main([]) == 1
    assert "DATABASE_NOT_CONFIGURED" in capsys.readouterr().out


def test_previous_release_grant_denied(signing_owner):
    old = signing_owner(
        lambda g: g.update(production_sha="2131dbfc21d3fec80473690996ad676a1047ff3c")
    )
    with pytest.raises(admin.AuthorizationError, match="SCOPE"):
        admin.verify_authorization(old)
