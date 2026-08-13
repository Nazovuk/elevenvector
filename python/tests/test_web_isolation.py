from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "apps" / "web" / "src"


def test_web_is_read_only_and_has_no_provider_or_http_dependency() -> None:
    source = "\n".join(path.read_text(encoding="utf-8") for path in WEB.rglob("*.ts*"))
    forbidden = (
        "elevenvector_quantitative.acquisition",
        "HighlightlyAdapter",
        "OddsApiIoAdapter",
        "TheOddsApiAdapter",
        'fetch("https://soccer.highlightly.net',
        'fetch("https://api.odds-api.io',
        'fetch("https://api.the-odds-api.com',
    )
    assert all(marker not in source for marker in forbidden)
    routes = list((WEB / "app").rglob("route.ts"))
    assert len(routes) == 1
    cron = routes[0].read_text(encoding="utf-8")
    assert "CRON_SECRET" in cron and "Bearer" in cron


def test_db_adapter_enforces_read_only_transactions() -> None:
    source = (WEB / "lib" / "db.ts").read_text(encoding="utf-8")
    assert "BEGIN READ ONLY" in source
    assert "INSERT INTO" not in source.upper()
    assert "UPDATE " not in source.upper()
    assert "DELETE FROM" not in source.upper()


def test_m10_fixture_render_reads_persisted_xi_and_never_acquires() -> None:
    db_source = (WEB / "lib" / "db.ts").read_text(encoding="utf-8")
    fixture_source = (WEB / "app" / "matches" / "[fixtureId]" / "page.tsx").read_text(
        encoding="utf-8"
    )
    assert "FROM expected_xi_snapshots" in db_source
    assert "Player/XI evidence not available" in fixture_source
    assert "acquisition" not in fixture_source.lower()
    assert "fetch(" not in fixture_source


def test_m11_fixture_render_reads_persisted_context_and_never_acquires() -> None:
    db_source = (WEB / "lib" / "db.ts").read_text(encoding="utf-8")
    fixture_source = (WEB / "app" / "matches" / "[fixtureId]" / "page.tsx").read_text(
        encoding="utf-8"
    )
    assert "FROM fixture_context_snapshots" in db_source
    assert "Context evidence not available" in fixture_source
    assert "fetch(" not in fixture_source
    assert "acquisition" not in fixture_source.lower()


def test_hosted_postgres_uses_verify_full_without_disabling_tls_verification() -> None:
    source = (WEB / "lib" / "db.ts").read_text(encoding="utf-8")
    assert 'parsed.searchParams.set("sslmode", "verify-full")' in source
    assert "rejectUnauthorized: false" not in source
