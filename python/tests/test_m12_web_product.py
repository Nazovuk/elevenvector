from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "apps" / "web" / "src"


def read(path: str) -> str:
    return (WEB / path).read_text(encoding="utf-8")


def test_today_is_real_data_filtered_product_screen() -> None:
    source = read("app/page.tsx")
    db = read("lib/db.ts")
    assert "getDailyFixtures" in source
    assert all(name in source for name in ("competition", "wh", "decision", "prediction", "market"))
    assert "No production champion is promoted; this list stays empty." in source
    assert "No shadow probability is substituted" in source
    assert "FixtureRow" in source
    assert 'decisionState: row.decision_state ?? "NO_DECISION"' in db


def test_top_is_persisted_production_first_and_never_exceeds_five() -> None:
    db = read("lib/db.ts")
    top = read("app/top/page.tsx")
    assert "decision.state = 'ACTIONABLE'" in db
    assert "decision.is_primary" in db
    assert "LIMIT 5" in db
    assert "Five is a maximum, never a quota" in top
    assert "ProductModeControl" in top
    assert "not production picks" in top


def test_fixture_detail_preserves_quality_and_missing_evidence_semantics() -> None:
    source = read("app/matches/[fixtureId]/page.tsx")
    assert "Football evidence quality (FEQ)" in source
    assert "Betting actionability quality (BAQ)" in source
    assert "Confidence model not yet validated" in source
    assert "No production champion is promoted. Shadow values are never substituted." in source
    assert "not production validated" in source
    assert "Player/XI evidence not available" in source
    assert "Context evidence not available" in source
    assert "No canonical H2H history available" in source
    assert "No model-market comparison" in source


def test_edge_and_ev_have_unambiguous_display_units() -> None:
    source = read("lib/format.ts")
    assert '`${value >= 0 ? "+" : ""}${value.toFixed(digits)} pp`' in source
    assert '`${value >= 0 ? "+" : ""}${(value * 100).toFixed(digits)}%`' in source
    assert 'return value === null ? "Unknown"' in source


def test_market_and_decision_filters_use_persisted_rows_only() -> None:
    filters = read("lib/filters.ts")
    markets = read("app/markets/page.tsx")
    decisions = read("app/decisions/page.tsx")
    assert "filterMarkets" in filters and "filterDecisions" in filters
    assert "getLatestMarkets" in markets
    assert "getDecisions" in decisions
    assert "fetch(" not in markets + decisions + filters


def test_web_is_server_read_only_and_has_no_public_secret_or_provider_route() -> None:
    source = "\n".join(path.read_text(encoding="utf-8") for path in WEB.rglob("*.ts*"))
    assert "NEXT_PUBLIC_DATABASE" not in source
    assert "NEXT_PUBLIC_PROVIDER" not in source
    assert "DATABASE_URL_UNPOOLED" not in source
    cron_routes = list((WEB / "app").rglob("route.ts"))
    assert len(cron_routes) == 1
    cron_source = cron_routes[0].read_text(encoding="utf-8")
    assert "CRON_SECRET" in cron_source and "Bearer" in cron_source
    assert "provider" not in cron_source.lower() or "providerCalls" in cron_source
    assert "BEGIN READ ONLY" in read("lib/db.ts")
    assert "server-only" in read("lib/db.ts")
