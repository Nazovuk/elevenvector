from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

from elevenvector_quantitative.bootstrap import (
    ODDS_API_IO_TEAM_ALIASES,
    TARGETS,
    THE_ODDS_API_SPORT_KEYS,
    _exact_odds_api_io_alias,
    _exact_the_odds_api_alias,
)
from elevenvector_quantitative.decision import DecisionPolicy
from elevenvector_quantitative.market import FreshnessState
from elevenvector_quantitative.product_refresh import (
    FIXTURE_REQUESTS_PER_DATE,
    HIGHLIGHTLY_RESERVE,
    M9_MINIMUM_FEQ,
    PRODUCT_HORIZON_DAYS,
    PRODUCT_REFRESH_POLICY_VERSION,
    _artifact_scope,
    _environment,
    _json_safe,
    _market_decision_value_priority,
    _market_due_rows,
    _market_provider_route,
    _mean_feq_dimension,
    _prediction_synchronization_plan,
    build_product_refresh_plan,
)

ROOT = Path(__file__).resolve().parents[2]


class _Result:
    def __init__(
        self, *, rows: list[tuple[Any, ...]] | None = None, one: tuple[Any, ...] | None = None
    ):
        self.rows = rows or []
        self.one = one

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self.rows

    def fetchone(self) -> tuple[Any, ...] | None:
        return self.one


class _PlanConnection:
    def __init__(
        self,
        *,
        usage: list[tuple[Any, ...]] | None = None,
        market_rows: list[tuple[Any, ...]] | None = None,
        recent: tuple[Any, ...] | None = None,
        fixture_checkpoints: list[tuple[Any, ...]] | None = None,
        persisted_dates: list[tuple[Any, ...]] | None = None,
        mapped_fixture_ids: set[Any] | None = None,
    ) -> None:
        self.usage = usage or []
        self.market_rows = market_rows or []
        self.recent = recent
        self.fixture_checkpoints = fixture_checkpoints or []
        self.persisted_dates = persisted_dates or []
        self.mapped_fixture_ids = mapped_fixture_ids or set()

    class _Cursor:
        def __init__(self, connection: _PlanConnection) -> None:
            self.connection = connection
            self.result = _Result()

        def __enter__(self) -> _PlanConnection._Cursor:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def execute(self, sql: str, params: object = None) -> None:
            self.result = self.connection.execute(sql, params)

        def fetchall(self) -> list[tuple[Any, ...]]:
            return self.result.fetchall()

    def cursor(self, **_kwargs: object) -> _PlanConnection._Cursor:
        return self._Cursor(self)

    def execute(self, sql: str, _params: object = None) -> _Result:
        if "FROM product_refresh_runs" in sql:
            assert "status = 'COMPLETED'" in sql
            return _Result(one=self.recent)
        if "FROM usage_ledger" in sql:
            return _Result(rows=self.usage)
        if "FROM fixture_discovery_checkpoints" in sql:
            return _Result(rows=self.fixture_checkpoints)
        if "FROM fixture_discovery_ingestion_debts" in sql:
            return _Result(rows=[])
        if "SELECT registry_version FROM canonical_country_registry" in sql:
            return _Result(one=("canonical-football-universe-v1.1.0",))
        if "SELECT DISTINCT (fixture.kickoff_at AT TIME ZONE" in sql:
            return _Result(rows=self.persisted_dates)
        if (
            "FROM fixtures fixture" in sql
            and "market_snapshots" in sql
            and "SELECT fixture.id, competition.canonical_name, fixture.kickoff_at" in sql
        ):
            return _Result(rows=self.market_rows)
        if "FROM model_artifacts" in sql:
            return _Result(rows=[])
        if "FROM provider_response_cache" in sql:
            return _Result(one=None)
        if "FROM provider_entity_mappings" in sql and "provider = 'ODDS_API_IO'" in sql:
            return _Result(
                rows=[
                    (uuid4(), f"event-{fixture_id}", fixture_id)
                    for fixture_id in self.mapped_fixture_ids
                ]
            )
        if "FROM fixtures fixture" in sql:
            return _Result(rows=[])
        raise AssertionError(f"unexpected planning SQL: {sql[:80]}")


class _SynchronizationConnection:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    class _Cursor:
        def __init__(self, rows: list[dict[str, Any]]) -> None:
            self.rows = rows

        def __enter__(self) -> _SynchronizationConnection._Cursor:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def execute(self, _sql: str, _params: object = None) -> None:
            return None

        def fetchall(self) -> list[dict[str, Any]]:
            return self.rows

    def cursor(self, **_kwargs: object) -> _SynchronizationConnection._Cursor:
        return self._Cursor(self.rows)


def test_product_universe_comes_from_the_expanded_canonical_registry() -> None:
    names = {target.canonical_name for target in TARGETS}
    assert len(TARGETS) == 38
    assert {"Premier League", "Ligue 1", "Brazil Serie A", "J1 League"} <= names
    assert "MLS" not in names


def test_plan_is_bounded_and_blocks_highlightly_reserve_pressure() -> None:
    now = datetime(2026, 8, 14, 9, tzinfo=UTC)
    plan = build_product_refresh_plan(
        _PlanConnection(usage=[("highlightly", 41)]),  # type: ignore[arg-type]
        as_of=now,
    )
    assert plan.fixture_requests_max == (PRODUCT_HORIZON_DAYS + 1) * FIXTURE_REQUESTS_PER_DATE
    assert plan.highlightly_allowance_after < HIGHLIGHTLY_RESERVE
    assert not plan.allowed
    assert plan.serializable()["expected_monetary_cost_gbp"] == "0.00"


def test_complete_date_checkpoints_reuse_schedule_but_stale_dates_are_selective() -> None:
    now = datetime(2026, 8, 14, 9, tzinfo=UTC)
    complete = [
        (
            now.date() + timedelta(days=offset),
            "BOOTSTRAP",
            300,
            250,
            "COMPLETE",
            now - timedelta(minutes=5),
            now + timedelta(hours=1),
        )
        for offset in range(8)
    ]
    plan = build_product_refresh_plan(
        _PlanConnection(fixture_checkpoints=complete),  # type: ignore[arg-type]
        as_of=now,
    )
    source = (
        ROOT / "python" / "src" / "elevenvector_quantitative" / "product_refresh.py"
    ).read_text(encoding="utf-8")
    assert plan.fixture_requests_max == 0
    assert (
        "league_id=target.highlightly_league_id"
        not in source.split("def _refresh_fixture_horizon", 1)[1].split("def _code_commit", 1)[0]
    )
    assert "FIXTURE_DATE_PAGINATION_BOUND_EXCEEDED" in source

    stale = list(complete)
    stale[0] = (*stale[0][:5], now - timedelta(hours=13), stale[0][-1])
    expired = build_product_refresh_plan(
        _PlanConnection(fixture_checkpoints=stale),  # type: ignore[arg-type]
        as_of=now,
    )
    assert expired.fixture_dates_due == 1
    assert expired.fixture_requests_max == 3


def test_fresh_market_needs_no_request_but_aging_market_is_selectively_due() -> None:
    now = datetime(2026, 8, 14, 9, tzinfo=UTC)
    fixture_id = uuid4()
    fresh = build_product_refresh_plan(
        _PlanConnection(
            market_rows=[
                (fixture_id, "Championship", now + timedelta(days=2), now - timedelta(hours=1), now)
            ]
        ),  # type: ignore[arg-type]
        as_of=now,
    )
    aging = build_product_refresh_plan(
        _PlanConnection(
            market_rows=[
                (fixture_id, "Championship", now + timedelta(days=2), now - timedelta(hours=4), now)
            ]
        ),  # type: ignore[arg-type]
        as_of=now,
    )
    assert fresh.market_fixtures_due == 0
    assert fresh.market_requests_max == 0
    assert aging.market_fixtures_due == 1
    assert aging.market_requests_max == 2


def test_verified_event_mapping_removes_repeat_discovery_from_market_plan() -> None:
    now = datetime(2026, 8, 14, 9, tzinfo=UTC)
    fixture_id = uuid4()
    plan = build_product_refresh_plan(
        _PlanConnection(
            market_rows=[
                (fixture_id, "Championship", now + timedelta(days=2), now - timedelta(hours=4), now)
            ],
            mapped_fixture_ids={fixture_id},
        ),  # type: ignore[arg-type]
        as_of=now,
    )
    reuse = plan.diagnostics["market"]["odds_api_io_mapping_reuse"]
    assert plan.market_requests_max == 1
    assert reuse == {
        "targets": 1,
        "verified_durable_mappings": 1,
        "discovery_requests": 0,
        "policy": "DIRECT_EVENT_REFRESH_AFTER_UNAMBIGUOUS_VERIFIED_MAPPING",
    }


def test_market_due_rows_prioritize_high_feq_without_refetching_fresh_market() -> None:
    now = datetime(2026, 8, 14, 12, tzinfo=UTC)
    high, moderate, fresh = uuid4(), uuid4(), uuid4()
    high_feq = {
        "home": {"history": {"value": 90.0}, "team_process": {"value": 100.0}},
        "away": {"history": {"value": 90.0}, "team_process": {"value": 100.0}},
    }
    moderate_feq = {
        "home": {"history": {"value": 50.0}},
        "away": {"history": {"value": 50.0}},
    }
    connection = _PlanConnection(
        market_rows=[
            (
                moderate,
                "Championship",
                now + timedelta(hours=4),
                now - timedelta(hours=3),
                now,
                moderate_feq,
            ),
            (
                fresh,
                "Championship",
                now + timedelta(days=2),
                now - timedelta(hours=1),
                now,
                high_feq,
            ),
            (high, "Ligue 2", now + timedelta(hours=4), now - timedelta(hours=8), now, high_feq),
        ]
    )
    due = _market_due_rows(connection, now, now + timedelta(days=7))  # type: ignore[arg-type]
    assert [item[0] for item in due] == [high, moderate]


def test_market_priority_keeps_missing_high_feq_ahead_of_moderate_and_low() -> None:
    assert _market_decision_value_priority(
        feq=90.0, freshness=FreshnessState.UNKNOWN, has_market=False
    ) < _market_decision_value_priority(feq=60.0, freshness=FreshnessState.STALE, has_market=True)
    assert _market_decision_value_priority(
        feq=60.0, freshness=FreshnessState.STALE, has_market=True
    ) < _market_decision_value_priority(feq=20.0, freshness=FreshnessState.STALE, has_market=True)


def test_market_after_old_prediction_requires_one_stage_compatible_synchronization() -> None:
    now = datetime(2026, 8, 14, 12, tzinfo=UTC)
    fixture_id = uuid4()
    prediction_cutoff = now - timedelta(minutes=10)
    row = {
        "id": fixture_id,
        "kickoff_at": now + timedelta(hours=6),
        "competition": "Ligue 2",
        "home_team": "Home",
        "away_team": "Away",
        "feature_id": uuid4(),
        "feature_cutoff": prediction_cutoff,
        "prediction_id": uuid4(),
        "prediction_cutoff": prediction_cutoff,
        "market_id": uuid4(),
        "provider_updated_at": now - timedelta(minutes=20),
        "market_observed_at": now - timedelta(minutes=1),
        "retrieved_at": now - timedelta(minutes=1),
        "market_created_at": now,
        "prospective_early_captured": True,
    }
    plan = _prediction_synchronization_plan(
        _SynchronizationConnection([row]),  # type: ignore[arg-type]
        as_of=now,
        horizon_end=now + timedelta(days=7),
    )
    assert plan["fixture_ids"] == [str(fixture_id)]
    assert plan["fixtures_requiring_new_feature_prediction"] == 1
    assert plan["details"][0]["reason"] == "MARKET_AFTER_LATEST_PREDICTION"  # type: ignore[index]
    assert plan["model_market_inputs"] == 0


def test_synchronized_prediction_is_idempotent_until_new_evidence_arrives() -> None:
    now = datetime(2026, 8, 14, 12, tzinfo=UTC)
    prediction_cutoff = now - timedelta(minutes=1)
    row = {
        "id": uuid4(),
        "kickoff_at": now + timedelta(hours=6),
        "competition": "Ligue 2",
        "home_team": "Home",
        "away_team": "Away",
        "feature_id": uuid4(),
        "feature_cutoff": prediction_cutoff,
        "prediction_id": uuid4(),
        "prediction_cutoff": prediction_cutoff,
        "market_id": uuid4(),
        "provider_updated_at": now - timedelta(hours=1),
        "market_observed_at": now - timedelta(minutes=2),
        "retrieved_at": now - timedelta(minutes=2),
        "market_created_at": now - timedelta(minutes=2),
        "prospective_early_captured": True,
    }
    plan = _prediction_synchronization_plan(
        _SynchronizationConnection([row]),  # type: ignore[arg-type]
        as_of=now,
        horizon_end=now + timedelta(days=7),
    )
    assert plan["fixture_ids"] == []
    assert plan["details"][0]["reason"] == "CURRENT_CHAIN_SYNCHRONIZED"  # type: ignore[index]


def test_plan_reports_separate_local_synchronization_comparison_and_decision_work() -> None:
    now = datetime(2026, 8, 14, 9, tzinfo=UTC)
    serial = build_product_refresh_plan(_PlanConnection(), as_of=now).serializable()  # type: ignore[arg-type]
    assert serial["prediction_synchronization"]["provider_calls"] == 0  # type: ignore[index]
    assert serial["comparison"]["provider_calls"] == 0  # type: ignore[index]
    assert serial["decisions"]["provider_calls"] == 0  # type: ignore[index]
    assert serial["prospective_captures"]["provider_calls"] == 0  # type: ignore[index]
    assert serial["expected_monetary_cost_gbp"] == "0.00"


def test_product_read_model_never_caps_or_requires_forecast_for_fixture_presence() -> None:
    source = (ROOT / "apps" / "web" / "src" / "lib" / "db.ts").read_text(encoding="utf-8")
    coverage = source.split("export async function getProductCoverage", 1)[1].split(
        "interface PredictionRow", 1
    )[0]
    daily = source.split("export async function getDailyFixtures", 1)[1].split(
        "interface MarketRow", 1
    )[0]
    assert "LIMIT 12" not in coverage
    assert "LEFT JOIN LATERAL" in coverage
    assert "getDailyFixtures" not in daily or "WHERE (fixture.kickoff_at" in daily
    assert "prediction.id IS NOT NULL" not in daily


def test_shadow_opportunities_use_persisted_decisions_and_canonical_multifactor_order() -> None:
    source = (ROOT / "apps" / "web" / "src" / "lib" / "db.ts").read_text(encoding="utf-8")
    query = source.split("export async function getTopSelections", 1)[1].split(
        "interface DecisionRunRow", 1
    )[0]
    assert "FROM decision_snapshots AS decision" in query
    assert "robustness_tier" in query
    assert "feq DESC NULLS LAST, baq DESC" in query
    assert "expected_value DESC, edge DESC" in query
    assert "ORDER BY edge DESC, expected_value DESC" not in query


def test_fixture_drawer_uses_only_latest_comparison_per_market_outcome() -> None:
    source = (ROOT / "apps" / "web" / "src" / "lib" / "db.ts").read_text(encoding="utf-8")
    detail = source.split("export async function getFixtureDetail", 1)[1].split(
        "const predictionRow", 1
    )[0]
    assert "SELECT DISTINCT ON (market, outcome)" in detail
    assert "ORDER BY market, outcome, created_at DESC, id DESC" in detail


def test_free_daily_product_cron_and_manual_intraday_command_are_explicit() -> None:
    configuration = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    product = next(item for item in configuration["crons"] if item["path"] == "/api/cron/product")
    assert product["schedule"] == "17 3 * * *"
    module = (
        ROOT / "python" / "src" / "elevenvector_quantitative" / "product_refresh.py"
    ).read_text(encoding="utf-8")
    assert 'choices=("plan", "live")' in module
    assert "RegistryRole.CHALLENGER" in module
    assert '"production_champion_promotions": 0' in module


def test_product_refresh_environment_merges_local_provider_and_hosted_database(
    monkeypatch: Any, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env.local").write_text("THE_ODDS_API_KEY=local-provider\n")
    (tmp_path / ".vercel").mkdir()
    (tmp_path / ".vercel" / ".env.production.local").write_text(
        "DATABASE_URL=hosted-database\nTHE_ODDS_API_KEY=stale-hosted-provider\n"
    )
    monkeypatch.delenv("THE_ODDS_API_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    values = _environment()
    assert values["DATABASE_URL"] == "hosted-database"
    assert values["THE_ODDS_API_KEY"] == "local-provider"


def test_forecast_gap_targeting_rejects_history_when_current_artifact_scope_cannot_convert() -> (
    None
):
    competition_id, home_id, away_id = uuid4(), uuid4(), uuid4()
    compatible, failures = _artifact_scope(
        [
            (
                uuid4(),
                "INDEPENDENT_POISSON",
                None,
                {
                    "competition_intercepts": {str(competition_id): 0.1},
                    "attack": {str(home_id): 0.0},
                    "defence": {str(home_id): 0.0},
                },
            )
        ],
        competition_id=competition_id,
        home_team_id=home_id,
        away_team_id=away_id,
    )
    assert not compatible
    assert failures[0]["missing"] == ["away_team"]


def test_new_wh_aliases_reconcile_only_exact_observed_provider_names() -> None:
    assert ODDS_API_IO_TEAM_ALIASES[("England - Championship", "Bolton Wanderers")] == "Bolton"
    assert _exact_odds_api_io_alias(
        canonical_name="Bolton",
        provider_name="Bolton Wanderers",
        provider_league_name="England - Championship",
    )
    assert not _exact_odds_api_io_alias(
        canonical_name="Bolton",
        provider_name="Bolton Wanderers",
        provider_league_name="Germany - 2. Bundesliga",
    )
    assert THE_ODDS_API_SPORT_KEYS["Ligue 2"] == "soccer_france_ligue_two"
    assert _exact_the_odds_api_alias(
        canonical_name="Saint-Étienne",
        provider_name="Saint Etienne",
        sport_key="soccer_france_ligue_two",
    )
    assert not _exact_the_odds_api_alias(
        canonical_name="Saint-Étienne",
        provider_name="Saint Etienne",
        sport_key="soccer_efl_champ",
    )


def test_market_provider_route_is_freshness_and_feq_only_never_edge_or_ev() -> None:
    assert (
        _market_provider_route(competition="Ligue 2", feq=88.0, freshness=FreshnessState.STALE)
        == "the_odds_api"
    )
    assert (
        _market_provider_route(competition="Ligue 2", feq=69.9, freshness=FreshnessState.STALE)
        == "odds_api_io"
    )
    assert (
        _market_provider_route(competition="Ligue 2", feq=88.0, freshness=FreshnessState.FRESH)
        == "odds_api_io"
    )
    parameters = _market_provider_route.__annotations__
    assert "edge" not in parameters and "expected_value" not in parameters


def test_feq_decomposition_uses_existing_product_dimensions_and_m9_floor() -> None:
    feq_inputs = {
        "home": {"history": {"value": 80.0}, "team_process": {"value": 100.0}},
        "away": {"history": {"value": 60.0}, "team_process": {"value": 100.0}},
    }
    assert _mean_feq_dimension(feq_inputs, "history") == 70.0
    assert _mean_feq_dimension(feq_inputs, "team_process") == 100.0
    assert (
        M9_MINIMUM_FEQ
        == DecisionPolicy().thresholds[next(iter(DecisionPolicy().thresholds))].minimum_feq
    )
    assert PRODUCT_REFRESH_POLICY_VERSION == "product-refresh-v1.8.0"


def test_stats_enrichment_is_narrow_and_comparison_decision_funnel_remains_existing_path() -> None:
    ingestion = (ROOT / "python" / "src" / "elevenvector_quantitative" / "ingestion.py").read_text(
        encoding="utf-8"
    )
    narrow = ingestion.split("def ingest_completed_statistics", 1)[1].split(
        "def _persist_result", 1
    )[0]
    assert "_persist_statistics" in narrow
    assert "_persist_lineups" not in narrow
    assert "_persist_player_box" not in narrow
    assert "UPDATE fixtures" not in narrow

    refresh = (
        ROOT / "python" / "src" / "elevenvector_quantitative" / "product_refresh.py"
    ).read_text(encoding="utf-8")
    assert "materialize_product_evidence" in refresh
    assert '"decision_package_funnel"' in refresh
    assert '"F_currently_achievable_full_package"' in refresh
    assert "max(latest_feature.prediction_timestamp)" in refresh


def test_live_refresh_orders_market_before_local_prediction_and_decision_before_capture() -> None:
    refresh = (
        ROOT / "python" / "src" / "elevenvector_quantitative" / "product_refresh.py"
    ).read_text(encoding="utf-8")
    execution = refresh.split("def execute_product_refresh", 1)[1].split("def _environment", 1)[0]
    assert execution.index("executor._markets") < execution.index("_materialize_forecasts")
    assert execution.index("_materialize_forecasts") < execution.index(
        "materialize_product_evidence"
    )
    assert execution.index("materialize_product_evidence") < execution.index(
        "_capture_due_prospective"
    )
    inference = refresh.split("def _materialize_forecasts", 1)[1].split(
        "def _capture_due_prospective", 1
    )[0]
    assert "market_snapshots" not in inference
    assert "MarketService" not in inference


def test_browser_read_models_contain_no_provider_adapter_or_live_transport() -> None:
    web_source = "\n".join(
        path.read_text(encoding="utf-8") for path in (ROOT / "apps" / "web" / "src").rglob("*.ts*")
    )
    assert "HighlightlyAdapter" not in web_source
    assert "OddsApiIoAdapter" not in web_source
    assert "UrllibTransport" not in web_source


def test_shadow_cards_expose_compact_route_without_registry_or_artifact_terms() -> None:
    database = (ROOT / "apps" / "web" / "src" / "lib" / "db.ts").read_text(encoding="utf-8")
    card = (
        ROOT / "apps" / "web" / "src" / "components" / "fixture-intelligence-card.tsx"
    ).read_text(encoding="utf-8")
    assert "THEN 'Team-specific' ELSE 'Pooled baseline' END" in database
    assert "THEN ' · Broad evidence' ELSE '' END" in database
    assert "fixture.routeLabel" in card
    assert "fixture.probabilities" in card
    assert "artifactId" not in card
    assert "registryRole" not in card


def test_primary_ux_translates_pass_reasons_and_keeps_uncertainty_observational() -> None:
    formatting = (ROOT / "apps" / "web" / "src" / "lib" / "format.ts").read_text(encoding="utf-8")
    today = (ROOT / "apps" / "web" / "src" / "app" / "page.tsx").read_text(encoding="utf-8")
    assert 'PASS_DATA: "Pass · Football evidence insufficient"' in formatting
    assert 'PASS_MARKET: "Pass · Market evidence insufficient"' in formatting
    assert 'PASS_NO_EDGE: "Pass · No meaningful disagreement"' in formatting
    assert 'PASS_UNCERTAINTY: "Pass · Model uncertainty not validated"' in formatting
    assert "The discrepancy is observational" in formatting
    assert "No decision-ready matches" in today


def test_broad_refresh_uses_governed_compatibility_and_never_networks_for_routing() -> None:
    refresh = (
        ROOT / "python" / "src" / "elevenvector_quantitative" / "product_refresh.py"
    ).read_text(encoding="utf-8")
    registry = (ROOT / "python" / "src" / "elevenvector_quantitative" / "registry.py").read_text(
        encoding="utf-8"
    )
    shadow = (ROOT / "python" / "src" / "elevenvector_quantitative" / "shadow.py").read_text(
        encoding="utf-8"
    )
    drawer = (ROOT / "apps" / "web" / "src" / "components" / "match-intelligence.tsx").read_text(
        encoding="utf-8"
    )
    assert "artifact.data_class is not feature.data_class" not in refresh
    assert "model_artifact_supports_feature_snapshot" in registry
    assert "data_class = 'MODEL_BASIC' AND %s = 'MODEL_BROAD'" in shadow
    assert "supporting_evidence_consumed_by_model" in registry
    assert "Shots, possession and passing improve football evidence quality" in drawer


def test_refresh_audit_payload_serializes_database_decimals_without_precision_loss() -> None:
    payload = _json_safe({"cost": Decimal("0.000000"), "nested": [Decimal("99.125")]})
    assert payload == {"cost": "0.000000", "nested": ["99.125"]}
    assert json.loads(json.dumps(payload)) == payload
