from __future__ import annotations

from datetime import date, timedelta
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
    markers = (
        "fixture-card-teams",
        "card-model-market",
        "card-disagreement",
        "card-trust",
        "card-decision",
    )
    for marker in markers:
        assert marker in source
    positions = [source.index(marker) for marker in markers]
    assert positions == sorted(positions)
    assert "ranked && comparison?.expectedValue" in source
    assert 'className="card-ev"' in source
    assert "Football evidence" in source and "Market evidence" in source


def test_card_v2_compares_probability_to_probability_and_synthesizes_decision() -> None:
    card = read("components/fixture-intelligence-card.tsx")
    assert "ElevenVector and William Hill fair probabilities" in card
    assert "marketFairProbabilities" in card
    assert ">WH fair<" in card
    assert "Largest disagreement" in card and "Ranked opportunity" in card
    assert "decisionHeading" in card and "decisionDetail" in card
    assert "decisionReasonSentence" in card
    assert "combined confidence" not in card.lower()


def test_evidence_is_separate_numeric_and_market_quality_is_not_actionability() -> None:
    card = read("components/fixture-intelligence-card.tsx")
    formatting = read("lib/format.ts")
    ui = read("components/ui.tsx")
    assert 'label="Football evidence" value={fixture.feq} kind="FEQ"' in card
    assert 'label="Market evidence" value={fixture.baq} kind="BAQ"' in card
    assert "`${Math.round(value)} / 100 · ${qualityLabel(value, kind)}`" in formatting
    assert 'return "Not actionable"' not in formatting
    assert 'return "Watch only"' not in formatting
    assert 'role="meter"' in ui


def test_governance_copy_is_page_level_and_opportunity_rank_is_observational() -> None:
    page = read("app/page.tsx")
    card = read("components/fixture-intelligence-card.tsx")
    assert "No production model is approved yet." in page
    assert "Shadow intelligence" in page and "Unvalidated" in page
    assert "NO_PRODUCTION_CHAMPION" not in card
    assert "Not production validated" not in card
    assert "by Shadow ranking" in card
    assert "decisionReadinessLabel" in card
    assert "No decision-ready matches" in page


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
    assert db.upper().count("INSERT INTO PERSONAL_WATCHLIST") == 1
    assert db.upper().count("DELETE FROM PERSONAL_WATCHLIST") == 1


def test_difference_selection_human_terms_and_compact_missing_states() -> None:
    product = read("lib/product.ts")
    formatting = read("lib/format.ts")
    detail = read("components/match-intelligence.tsx")
    assert "Math.abs(value.edgePp" in product
    assert 'PASS_DATA: "Pass · Football evidence insufficient"' in formatting
    assert 'PASS_UNCERTAINTY: "Pass · Model uncertainty not validated"' in formatting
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
    assert "baselineHeavy" in why
    assert ".every((value) => Math.abs(value) <= 1e-10)" in why
    assert "toSorted((left, right) => right.magnitude - left.magnitude)" in why
    assert "Baseline-heavy forecast" in read("components/match-intelligence.tsx")
    assert "artifact.fitted_parameters" in db
    assert "prediction.feature_snapshot_id" in db


def test_drawer_top_is_one_decision_cockpit_with_one_action_to_why() -> None:
    detail = read("components/match-intelligence.tsx")
    assert 'className="decision-cockpit"' in detail
    assert "cockpit-decision" in detail
    assert "cockpit-comparison" in detail
    assert "cockpit-difference" in detail
    assert "cockpit-evidence" in detail
    assert 'href="#why-model"' in detail
    assert 'id="why-model"' in detail


def test_baq_breakdown_is_snapshot_linked_truthful_and_accessible() -> None:
    detail = read("components/match-intelligence.tsx")
    database = read("lib/db.ts")
    styles = read("app/globals.css")
    assert "decision.id === fixture.decisionSnapshotId" in detail
    assert "BAQ_COMPONENT_LABELS" in detail
    assert "Prediction/quote timing integrity" in detail
    assert "Component breakdown unavailable" in detail
    assert "predates component persistence" in detail
    assert "missing components are not treated as zero" in detail
    assert "It is not validated predictive confidence" in detail
    assert "Governed cap applied" in detail
    assert '<details className="baq-breakdown">' in detail
    assert "baq_component_status" in database
    assert "baq_components" in database
    assert "LIMIT 100" in database
    assert ".baq-breakdown > summary" in styles
    assert ":focus-visible" in styles


def test_rendering_has_no_provider_acquisition_or_client_secret() -> None:
    source = "\n".join(path.read_text(encoding="utf-8") for path in WEB.rglob("*.ts*"))
    assert "NEXT_PUBLIC_DATABASE" not in source
    assert "NEXT_PUBLIC_PROVIDER" not in source
    assert "HighlightlyAdapter" not in source
    assert "OddsApiIoAdapter" not in source
    assert 'fetch("https://' not in source


def test_performance_does_not_reconstruct_history_or_infer_missing_report() -> None:
    performance = read("app/performance/page.tsx")
    database = read("lib/db.ts")
    assert "Shadow performance" in performance
    assert "prospective production/shadow observations only" in performance
    assert "no M13.40 holdout evidence" in performance
    assert "getProspectivePerformance" in database
    assert "FROM prospective_evaluations" in database
    assert "LIMIT 12" in database
    assert "PROSPECTIVE_EVIDENCE_ONLY" in database
    assert "canonical_name" in database
    assert "home.name" not in database
    assert "away.name" not in database
    assert "c.name" not in database
    assert "ORDER BY samples::int" not in database
    assert "Subgroup evidence" in performance
    assert "p.slices" in performance


def test_m13_91_coverage_read_model_is_bounded_and_exposes_truthful_state() -> None:
    source = read("lib/db.ts")
    coverage = source.split("export async function getProductCoverage", 1)[1].split(
        "interface PredictionRow", 1
    )[0]
    markers = (
        "horizonStart",
        "latestRefreshAt",
        "latestForecastAt",
        "lastRunAt",
        "nextOpportunityAt",
    )
    for marker in markers:
        assert marker in source
    assert "LIMIT 1001" in coverage
    assert "BEGIN READ ONLY" in source
    assert "QSTASH_FREE_SIGNED_SCHEDULE" in source
    assert "23 * * * * UTC" in source
    assert "SELECT *" not in coverage.upper()


def test_m13_93_horizon_dates_are_independent_of_empty_fixture_rows() -> None:
    source = read("lib/db.ts")
    coverage = source.split("export async function getProductCoverage", 1)[1].split(
        "interface PredictionRow", 1
    )[0]
    horizon_start_sql = (
        "(CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date::text AS horizon_start"
    )
    assert horizon_start_sql in coverage
    assert (
        "((CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date+7)::text AS horizon_end"
        in coverage
    )
    assert "min((CURRENT_TIMESTAMP AT TIME ZONE" not in coverage
    page = read("app/page.tsx")
    system = read("app/system/page.tsx")
    assert "displayDateRange(coverage.data.horizonStart, coverage.data.horizonEnd)" in page
    assert "displayDateRange(coverage.data.horizonStart, coverage.data.horizonEnd)" in system
    css = read("app/globals.css")
    assert "overflow-wrap: anywhere" in css


def test_m13_93_d0_d7_calendar_boundaries() -> None:
    cases = {
        date(2026, 3, 28): date(2026, 4, 4),
        date(2026, 10, 24): date(2026, 10, 31),
        date(2026, 9, 29): date(2026, 10, 6),
        date(2026, 12, 26): date(2027, 1, 2),
    }
    for start, expected_end in cases.items():
        assert start + timedelta(days=7) == expected_end
