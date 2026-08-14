from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from elevenvector_quantitative.bootstrap import TARGETS
from elevenvector_quantitative.product_refresh import (
    FIXTURE_REQUESTS_PER_DATE,
    HIGHLIGHTLY_RESERVE,
    PRODUCT_HORIZON_DAYS,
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
    ) -> None:
        self.usage = usage or []
        self.market_rows = market_rows or []
        self.recent = recent

    def execute(self, sql: str, _params: object = None) -> _Result:
        if "FROM product_refresh_runs" in sql:
            assert "status = 'COMPLETED'" in sql
            return _Result(one=self.recent)
        if "FROM usage_ledger" in sql:
            return _Result(rows=self.usage)
        if "FROM fixtures fixture" in sql and "market_snapshots" in sql:
            return _Result(rows=self.market_rows)
        raise AssertionError(f"unexpected planning SQL: {sql[:80]}")


def test_current_operational_universe_remains_the_five_governed_targets() -> None:
    assert [(target.canonical_name, target.highlightly_league_id) for target in TARGETS] == [
        ("Championship", "34824"),
        ("2. Bundesliga", "68013"),
        ("Ligue 2", "53546"),
        ("K League 1", "249276"),
        ("Eliteserien", "88437"),
    ]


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


def test_completed_refresh_reuses_schedule_but_league_scoped_discovery_is_explicit() -> None:
    now = datetime(2026, 8, 14, 9, tzinfo=UTC)
    plan = build_product_refresh_plan(
        _PlanConnection(recent=(now - timedelta(minutes=5), now + timedelta(days=7))),  # type: ignore[arg-type]
        as_of=now,
    )
    source = (
        ROOT / "python" / "src" / "elevenvector_quantitative" / "product_refresh.py"
    ).read_text(encoding="utf-8")
    assert plan.fixture_requests_max == 0
    assert "league_id=target.highlightly_league_id" in source
    assert "FIXTURE_COMPETITION_DATE_BOUND_EXCEEDED" in source

    near_boundary = build_product_refresh_plan(
        _PlanConnection(recent=(now - timedelta(hours=1), now + timedelta(days=7, hours=-5))),  # type: ignore[arg-type]
        as_of=now,
    )
    expired_boundary = build_product_refresh_plan(
        _PlanConnection(recent=(now - timedelta(hours=1), now + timedelta(days=7, hours=-7))),  # type: ignore[arg-type]
        as_of=now,
    )
    assert near_boundary.fixture_requests_max == 0
    assert expired_boundary.fixture_requests_max == 40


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
