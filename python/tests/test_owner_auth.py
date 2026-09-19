from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "apps" / "web" / "src"


def read(path: str) -> str:
    return (WEB / path).read_text(encoding="utf-8")


def test_owner_auth_is_single_owner_and_fails_closed() -> None:
    auth = read("auth.ts")
    policy = read("lib/owner-auth-policy.ts")
    assert "provider !== OWNER_AUTH_PROVIDER" in policy
    assert "getActiveOwnerByAuthIdentity" in auth
    assert "getActiveOwnerById" in auth
    assert "OWNER_AUTHENTICATION_REQUIRED" in auth
    assert "requireOwner" in auth
    assert "Credentials" not in auth


def test_session_and_csrf_use_framework_primitives() -> None:
    auth = read("auth.ts")
    control = read("components/owner-session-control.tsx")
    assert 'strategy: "jwt"' in auth
    assert "maxAge: 12 * 60 * 60" in auth
    assert 'signIn("github"' in control
    assert "signOut(" in control
    assert "skipCSRFCheck" not in auth
    assert "document.cookie" not in "\n".join(
        path.read_text(encoding="utf-8") for path in WEB.rglob("*.ts*")
    )


def test_public_routes_are_not_placed_behind_authentication() -> None:
    for path in ("app/page.tsx", "app/performance/page.tsx", "app/system/page.tsx"):
        source = read(path)
        assert "requireOwner" not in source
        assert "getOwner" not in source
    assert not list(WEB.rglob("middleware.ts"))


def test_owner_database_reads_are_bounded_and_read_only() -> None:
    db = read("lib/db.ts")
    assert db.count("FROM product_owners") == 2
    assert db.count("LIMIT 1") >= 2
    assert "BEGIN READ ONLY" in db


def test_secrets_remain_server_only() -> None:
    auth = read("auth.ts")
    assert 'import "server-only"' in auth
    assert "AUTH_GITHUB_SECRET" in auth
    assert "AUTH_SECRET" in auth
    client_sources = "\n".join(
        path.read_text(encoding="utf-8")
        for path in WEB.rglob("*.tsx")
        if '"use client"' in path.read_text(encoding="utf-8")
    )
    assert "AUTH_GITHUB_SECRET" not in client_sources
    assert "AUTH_SECRET" not in client_sources
