from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest

from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.product_refresh import (
    ProductRefreshPlan,
    _persist_refresh_run,
)
from elevenvector_quantitative.shadow import ShadowService

pytestmark = pytest.mark.database


@pytest.fixture()
def connection() -> psycopg.Connection:
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("ELEVENVECTOR_DATABASE_URL is required for database tests")
    with psycopg.connect(url) as connection:
        yield connection


def _match(provider_id: str, kickoff: datetime) -> dict[str, object]:
    suffix = uuid4().hex[:8]
    return {
        "id": provider_id,
        "date": kickoff.isoformat(),
        "state": {"description": "Not started"},
        "round": "M13.10 test",
        "league": {"id": "34824", "name": "Championship", "season": 2026},
        "homeTeam": {"id": f"home-{suffix}", "name": f"Refresh Home {suffix}"},
        "awayTeam": {"id": f"away-{suffix}", "name": f"Refresh Away {suffix}"},
    }


def test_m13_10_migration_and_reschedule_are_forward_only_and_duplicate_safe(
    connection: psycopg.Connection,
) -> None:
    assert ("0014_m13_10_product_coverage.sql",) in connection.execute(
        "SELECT version FROM schema_migrations"
    ).fetchall()
    provider_id = f"m13-10-{uuid4()}"
    first_kickoff = datetime.now(UTC) + timedelta(days=4)
    match = _match(provider_id, first_kickoff)
    first = persist_highlightly_fixture(connection, match)
    second_kickoff = first_kickoff + timedelta(hours=3)
    match["date"] = second_kickoff.isoformat()
    second = persist_highlightly_fixture(connection, match)
    assert first == second
    row = connection.execute(
        "SELECT kickoff_at, original_kickoff_at FROM fixtures WHERE id = %s", (first,)
    ).fetchone()
    assert row == (second_kickoff, first_kickoff)
    assert (
        connection.execute(
            "SELECT count(*) FROM provider_entity_mappings WHERE provider='highlightly' "
            "AND entity_type='FIXTURE' AND provider_entity_id=%s",
            (provider_id,),
        ).fetchone()[0]
        == 1
    )
    connection.commit()


def test_forecast_and_market_absence_still_materializes_fixture_decision_state(
    connection: psycopg.Connection,
) -> None:
    provider_id = f"m13-10-visible-{uuid4()}"
    kickoff = datetime.now(UTC) + timedelta(days=5)
    fixture_id = persist_highlightly_fixture(connection, _match(provider_id, kickoff))
    connection.execute(
        """UPDATE competitions SET coverage_status='ACTIVE'
           WHERE id = (SELECT season.competition_id FROM fixtures fixture
                       JOIN competition_seasons season ON season.id=fixture.competition_season_id
                       WHERE fixture.id=%s)""",
        (fixture_id,),
    )
    connection.commit()
    as_of = kickoff - timedelta(days=5)
    result = ShadowService(connection).materialize_product_evidence(as_of=as_of, horizon_days=7)
    assert result["fixture_universe"] >= 1
    assert (
        connection.execute(
            "SELECT count(*) FROM decision_snapshots WHERE fixture_id=%s AND mode='SHADOW'",
            (fixture_id,),
        ).fetchone()[0]
        == 3
    )
    connection.commit()


def test_product_refresh_run_persists_typed_coverage_evidence(
    connection: psycopg.Connection,
) -> None:
    started_at = datetime.now(UTC)
    evidence_id = uuid4()
    plan = ProductRefreshPlan(
        as_of=started_at,
        horizon_start=started_at.date(),
        horizon_end=started_at + timedelta(days=7),
        fixture_dates_due=0,
        fixture_requests_max=0,
        fixture_units_max=0,
        history_requests=0,
        history_units=0,
        market_fixtures_due=0,
        market_fixtures_mappable=0,
        market_requests_max=0,
        market_units_max=0,
        highlightly_used_today=0,
        odds_api_io_used_today=0,
        the_odds_api_used_today=0,
        highlightly_allowance_after=100,
        odds_api_io_allowance_after=500,
        the_odds_api_allowance_after=500,
        allowed=True,
    )
    run_id = _persist_refresh_run(
        connection,
        trigger_source="CLI",
        started_at=started_at,
        ended_at=started_at + timedelta(seconds=1),
        status="COMPLETED",
        plan=plan,
        items=[],
        coverage={"measured_at": started_at, "fixture_id": evidence_id},
        provider_usage={"operations": [], "monetary_cost_gbp": "0.00"},
        warnings=[],
    )
    stored = connection.execute(
        "SELECT coverage_metrics, monetary_cost_gbp FROM product_refresh_runs WHERE id=%s",
        (run_id,),
    ).fetchone()
    assert stored[0] == {
        "measured_at": started_at.isoformat(),
        "fixture_id": str(evidence_id),
    }
    assert stored[1] == 0
    connection.commit()
