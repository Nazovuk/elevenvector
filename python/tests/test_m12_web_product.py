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
    assert "No production model is approved yet." in source
    assert "William Hill prices remain available." not in source
    assert "No persisted market prices for this view." in source
    assert "whCount ?" in source
    assert "FixtureIntelligenceCard" in source
    assert 'decisionState: row.decision_state ?? "NO_DECISION"' in db


def test_top_is_persisted_production_first_and_never_exceeds_five() -> None:
    db = read("lib/db.ts")
    top = read("app/top/page.tsx")
    assert "decision.state = 'ACTIONABLE'" in db
    assert "decision.is_primary" in db
    assert "LIMIT 5" in db
    assert "redirect" in top
    assert 'query.set("view", "opportunities")' in top


def test_fixture_detail_preserves_quality_and_missing_evidence_semantics() -> None:
    source = read("components/match-intelligence.tsx")
    db = read("lib/db.ts")
    assert 'label="Football evidence"' in source
    assert 'label="Market evidence"' in source
    assert "Separate evidence channels" in source
    assert "Not production validated" in source
    assert "<strong>XI</strong><span>Not available</span>" in source
    assert "<strong>Context</strong><span>Not available</span>" in source
    assert "No canonical meetings" in source
    assert "No model-market comparison" in source
    assert "Model route" in source
    assert "Dixon–Coles · Team-specific" in db
    assert "DIXON_COLES_TEAM_SPECIFIC_STRICT" in db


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


def test_web_reads_remain_read_only_and_only_owner_watchlist_mutates() -> None:
    source = "\n".join(path.read_text(encoding="utf-8") for path in WEB.rglob("*.ts*"))
    assert "NEXT_PUBLIC_DATABASE" not in source
    assert "NEXT_PUBLIC_PROVIDER" not in source
    assert "DATABASE_URL_UNPOOLED" not in source
    routes = list((WEB / "app").rglob("route.ts"))
    cron_routes = [path for path in routes if "/api/cron/" in path.as_posix()]
    assert len(cron_routes) == 1
    assert any("/api/auth/[...nextauth]/route.ts" in path.as_posix() for path in routes)
    cron_source = cron_routes[0].read_text(encoding="utf-8")
    assert "CRON_SECRET" in cron_source and "Bearer" in cron_source
    assert "provider" not in cron_source.lower() or "providerCalls" in cron_source
    assert "BEGIN READ ONLY" in read("lib/db.ts")
    assert "server-only" in read("lib/db.ts")
    database = read("lib/db.ts").upper()
    assert database.count("INSERT INTO PERSONAL_WATCHLIST") == 1
    assert database.count("DELETE FROM PERSONAL_WATCHLIST") == 1
