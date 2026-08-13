from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "apps" / "web" / "src"


def read(path: str) -> str:
    return (WEB / path).read_text(encoding="utf-8")


def test_primary_navigation_is_today_and_performance_only() -> None:
    source = read("components/shell-navigation.tsx")
    primary = source.split('className="primary-navigation"', 1)[1].split("</nav>", 1)[0]
    assert 'href="/"' in primary
    assert 'href="/performance"' in primary
    secondary_paths = (
        'href="/top"',
        'href="/decisions"',
        'href="/markets"',
        'href="/cost"',
        'href="/system"',
    )
    assert all(path not in primary for path in secondary_paths)
    secondary_labels = ("System & data", "Usage & cost", "Decision audit", "Market monitor")
    assert all(label in source for label in secondary_labels)


def test_today_integrates_opportunities_and_starts_with_fixture_board() -> None:
    source = read("app/page.tsx")
    controls = read("components/today-controls.tsx")
    assert "summary-grid" not in source
    assert "fixtureUniverse" in source and "FixtureIntelligenceCard" in source
    assert "All matches" in controls and "Opportunities" in controls
    assert "getTopSelections" in source


def test_card_keeps_core_mobile_decision_hierarchy_and_ev_is_not_hero() -> None:
    source = read("components/fixture-intelligence-card.tsx")
    for marker in ("card-probabilities", "card-disagreement", "card-trust", "card-decision"):
        assert marker in source
    assert "formatEv" not in source
    assert "Football evidence" in source and "Market evidence" in source


def test_drawer_uses_intercepted_route_and_replace_navigation() -> None:
    assert (WEB / "app" / "@match" / "default.tsx").exists()
    assert (WEB / "app" / "@match" / "[...catchAll]" / "page.tsx").exists()
    intercepted = WEB / "app" / "@match" / "(.)matches" / "[fixtureId]" / "page.tsx"
    assert intercepted.exists()
    content = read("components/match-intelligence.tsx")
    drawer = read("components/match-drawer.tsx")
    assert "replace scroll={false}" in content
    assert 'role="dialog"' in drawer and 'aria-modal="true"' in drawer
    assert 'event.key === "Escape"' in drawer
    assert "fixtureUniverse" in content and "neighbourFixtures" in content


def test_mode_queries_remain_registry_isolated_and_read_only() -> None:
    db = read("lib/db.ts")
    assert 'mode === "PRODUCTION" ? "CHAMPION"' in db
    assert 'mode === "SHADOW" ? "CHALLENGER"' in db
    assert "comparison_scope = '${mode}'" in db
    assert "BEGIN READ ONLY" in db
    assert "INSERT INTO" not in db.upper()


def test_difference_selection_human_terms_and_compact_missing_states() -> None:
    product = read("lib/product.ts")
    formatting = read("lib/format.ts")
    detail = read("components/match-intelligence.tsx")
    assert "Math.abs(value.edgePp" in product
    assert 'PASS_DATA: "Pass — evidence too weak"' in formatting
    assert 'value === "RAW" ? "Uncalibrated"' in formatting
    assert "<strong>XI</strong><span>Not available</span>" in detail
    assert "No canonical meetings" in detail
    assert 'value === "MATCH_RESULT_1X2"' in product
    assert "isOneXTwoMarket(value.market)" in product


def test_why_is_deterministic_model_linked_and_parity_guarded() -> None:
    why = read("lib/why.ts")
    db = read("lib/db.ts")
    assert 'const VERSION = "why-presentation-v1.0.0"' in why
    assert "const PARITY_TOLERANCE = 1e-9" in why
    assert "Math.exp(etaHome)" in why and "Math.exp(etaAway)" in why
    assert "intercept! + homeAdvantage! + homeAttack! - awayDefence!" in why
    assert "intercept! + awayAttack! - homeDefence!" in why
    assert "Driver breakdown unavailable · Forecast values remain valid." in why
    assert "artifact.fitted_parameters" in db
    assert "prediction.feature_snapshot_id" in db


def test_rendering_has_no_provider_acquisition_or_client_secret() -> None:
    source = "\n".join(path.read_text(encoding="utf-8") for path in WEB.rglob("*.ts*"))
    assert "NEXT_PUBLIC_DATABASE" not in source
    assert "NEXT_PUBLIC_PROVIDER" not in source
    assert "HighlightlyAdapter" not in source
    assert "OddsApiIoAdapter" not in source
    assert 'fetch("https://' not in source
