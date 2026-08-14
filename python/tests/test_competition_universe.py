from __future__ import annotations

from pathlib import Path

from elevenvector_quantitative.competition_universe import (
    ACTIVE_COMPETITIONS,
    COMPETITIONS,
    COUNTRIES,
    REGISTRY_VERSION,
    classify_catalogue_candidate,
    registry_report,
    validate_registry,
)

ROOT = Path(__file__).resolve().parents[2]


def _candidate(provider_id: str, name: str, code: str = "GB-ENG") -> dict[str, object]:
    return {
        "id": provider_id,
        "name": name,
        "country": {"code": code},
        "seasons": [{"season": 2026}],
    }


def test_registry_expands_europe_tier_one_and_tier_two_beyond_big_five() -> None:
    report = registry_report()
    assert report["europe_t1"] == 17
    assert report["europe_t2"] == 16
    names = {item.canonical_name for item in ACTIVE_COMPETITIONS}
    assert {
        "Premier League",
        "Championship",
        "Bulgarian First League",
        "Bulgarian Second League",
        "Scottish Premiership",
        "Scottish Championship",
    } <= names


def test_registry_includes_audited_south_america_and_special_targets_only() -> None:
    report = registry_report()
    assert report["south_america_t1"] == 2
    assert report["special"] == {
        "MLS": "CATALOGUE_EVIDENCE_PENDING",
        "J1 League": "ACTIVE",
        "K League 1": "ACTIVE",
        "Chinese Super League": "ACTIVE",
    }
    assert {"Brazil Serie A", "Liga Profesional Argentina"} <= {
        item.canonical_name for item in ACTIVE_COMPETITIONS
    }


def test_fail_closed_classification_excludes_non_product_competitions() -> None:
    assert (
        classify_catalogue_candidate(_candidate("35675", "League One")).eligibility_reason
        == "TIER_3_PLUS"
    )
    assert (
        classify_catalogue_candidate(_candidate("41632", "League Cup")).eligibility_reason == "CUP"
    )
    assert (
        classify_catalogue_candidate(_candidate("909652", "FA Youth Cup")).eligibility_reason
        == "YOUTH_OR_RESERVE"
    )
    assert classify_catalogue_candidate(_candidate("38228", "FA WSL")).eligibility_reason == "WOMEN"
    unknown = classify_catalogue_candidate(_candidate("9999999", "Premier Elite"))
    assert unknown.status == "REVIEW_REQUIRED"
    assert unknown.confidence == 0


def test_registry_is_unique_current_and_country_scope_is_not_quota_shrunk() -> None:
    validate_registry()
    assert REGISTRY_VERSION == "canonical-football-universe-v1.1.0"
    assert len(COUNTRIES) == 69
    assert len(ACTIVE_COMPETITIONS) == 38
    assert len({item.canonical_competition_id for item in COMPETITIONS}) == len(COMPETITIONS)
    assert len({item.highlightly_league_id for item in COMPETITIONS}) == len(COMPETITIONS)
    assert all(item.active_season in item.available_seasons for item in ACTIVE_COMPETITIONS)


def test_product_reads_keep_fixtures_visible_without_forecast_or_market() -> None:
    database = (ROOT / "apps" / "web" / "src" / "lib" / "db.ts").read_text()
    today = (ROOT / "apps" / "web" / "src" / "app" / "page.tsx").read_text()
    controls = (ROOT / "apps" / "web" / "src" / "components" / "today-controls.tsx").read_text()
    fixture_select = database.split("function fixtureSelect", 1)[1].split(
        "export async function getDailyFixtures", 1
    )[0]
    assert "JOIN canonical_competition_registry" in fixture_select
    assert "product_registry.registry_version" in fixture_select
    assert "FROM canonical_country_registry" in fixture_select
    assert "LEFT JOIN LATERAL" in fixture_select
    assert "market.freshness_state IS NOT NULL AS market_available" in fixture_select
    assert "unique(fixtures.data.map((fixture) => fixture.competition))" in today
    assert "competitions.map" in controls
    assert "analysed" in today and "market-priced" in today
    assert (
        'fixture.marketAvailable ? "William Hill available" : "Market unavailable"'
        in (
            ROOT / "apps" / "web" / "src" / "components" / "fixture-intelligence-card.tsx"
        ).read_text()
    )


def test_refresh_uses_checkpointed_london_dates_and_global_pagination() -> None:
    refresh = (
        ROOT / "python" / "src" / "elevenvector_quantitative" / "product_refresh.py"
    ).read_text()
    discovery = refresh.split("def _refresh_fixture_horizon", 1)[1].split("def _code_commit", 1)[0]
    assert 'ZoneInfo("Europe/London")' in refresh
    assert "fixture_population" in refresh
    assert "date=day.isoformat()" in discovery
    assert "offset=offset" in discovery
    assert "league_id=" not in discovery
    assert "TARGET_BY_LEAGUE.get" in discovery
    assert "MAX_FIXTURE_PAGES_PER_DATE" in discovery
    assert (
        "RESUME_DURABLE_CHECKPOINT"
        in (
            ROOT / "python" / "src" / "elevenvector_quantitative" / "universe_population.py"
        ).read_text()
    )


def test_browser_source_has_no_provider_transport() -> None:
    web_source = "\n".join(
        path.read_text() for path in (ROOT / "apps" / "web" / "src").rglob("*.ts*")
    )
    assert "HighlightlyAdapter" not in web_source
    assert "UrllibTransport" not in web_source
