from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest

from elevenvector_quantitative.forecast_readiness import feature_facts

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "apps/web/src"


def test_unknown_counts_are_not_synthesized_as_zero() -> None:
    facts = feature_facts({"features": {}})
    assert facts == {
        "home_history_count": None,
        "away_history_count": None,
        "core_ready": False,
        "priors_ready": False,
    }


def test_core_readiness_requires_both_attack_and_defence_even_with_elo() -> None:
    content = {
        "features": {
            s: {"team.elo_state": {"value": 1500, "sample_count": 1}} for s in ("home", "away")
        }
    }
    assert not feature_facts(content)["core_ready"]
    for side in ("home", "away"):
        for key in ("team.attack_state", "team.defence_state"):
            content["features"][side][key] = {"value": 0.0}
    assert feature_facts(content)["core_ready"]  # observed fitted zero is a valid value


def test_normal_render_has_no_research_or_ledger_queries() -> None:
    db = (WEB / "lib/db.ts").read_text()
    layout = (WEB / "app/layout.tsx").read_text()
    assert "getProductShellStatus" in layout and "getSystemStatus" not in layout
    for forbidden in (
        "FROM provider_requests",
        "FROM usage_ledger",
        "WITH targets AS",
        "SELECT *",
        "SELECT fixture.*",
    ):
        assert forbidden not in db
    assert "forecast_blocker_v1(" in db
    assert "${READINESS_JOINS}" in db
    assert "r.kickoff_at=fixture.kickoff_at" in db
    assert "r.home_team_id=fixture.home_team_id" in db
    assert "newer.prediction_timestamp>r.evidence_cutoff" in db
    assert "LIMIT 1001" in db and "CURRENT_HORIZON_READ_BOUND_EXCEEDED" in db
    assert "getProspectivePerformance" in db
    assert "LIMIT 12" in db


def test_forecast_presence_precedes_blockers_and_board_keeps_unavailable() -> None:
    db = (WEB / "lib/db.ts").read_text()
    classifier = db.split("function unavailableReasonSql", 1)[1].split("function fixtureSelect", 1)[
        0
    ]
    assert classifier.index("prediction.id IS NOT NULL THEN NULL") < classifier.index(
        "forecast_blocker_v1"
    )
    product = (WEB / "lib/product.ts").read_text()
    assert 'view === "all"' in product or 'view !== "opportunities"' in product
    card = (WEB / "components/fixture-intelligence-card.tsx").read_text()
    assert "reasonLabel(fixture.forecastUnavailableReason)" in card
    assert "fixture.probabilities ? null : fixture.forecastUnavailableReason" in card


@pytest.fixture()
def database():
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("local disposable PostgreSQL required")
    with psycopg.connect(url) as connection:
        yield connection
        connection.rollback()


@pytest.mark.database
@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({0: False, 1: False}, "STAGE_WINDOW_CLOSED"),
        ({1: False, 2: 0, 3: 0}, "FEATURE_SNAPSHOT_UNAVAILABLE"),
        ({2: 0, 3: 0, 8: True}, "TEAM_HISTORY_UNAVAILABLE_BOTH"),
        ({2: 0}, "TEAM_HISTORY_UNAVAILABLE_HOME"),
        ({3: 0}, "TEAM_HISTORY_UNAVAILABLE_AWAY"),
        ({2: None}, "HISTORY_STATE_UNAVAILABLE"),
        ({4: False, 9: False}, "TEAM_HISTORY_INSUFFICIENT"),
        ({5: "MODEL_DEGRADED"}, "MODEL_DEGRADED"),
        ({6: False}, "COMPETITION_PRIOR_UNAVAILABLE"),
        ({7: False}, "NO_COMPATIBLE_SHADOW_ARTIFACT"),
        ({8: True, 9: False}, "FINITE_SUPPORT_COMPETITION_EXCLUDED"),
        ({9: False, 10: False}, "ARTIFACT_COMPETITION_SCOPE_INCOMPATIBLE"),
        ({10: False}, "ARTIFACT_TEAM_SCOPE_INCOMPATIBLE"),
        ({11: False}, "ARTIFACT_TEAM_SCOPE_INCOMPATIBLE"),
        ({}, "FORECAST_NOT_CAPTURED"),
    ],
)
def test_canonical_sql_taxonomy_and_precedence(database, changes, expected) -> None:
    args = [True, True, 5, 5, True, "MODEL_BASIC", True, True, False, True, True, True]
    for index, value in changes.items():
        args[index] = value
    row = database.execute(
        "SELECT forecast_blocker_v1(" + ",".join(["%s"] * 12) + ")", args
    ).fetchone()
    assert row[0] == expected


@pytest.mark.database
def test_materialization_is_idempotent_immutable_and_rolls_back(database) -> None:
    from test_database import seed_fixture

    from elevenvector_quantitative.forecast_readiness import persist_readiness

    fixture_id = seed_fixture(database)[3]
    content = {
        "fixture_id": fixture_id,
        "prediction_stage": "EARLY",
        "prediction_timestamp": "2026-08-10T12:00:00Z",
        "provenance_summary": {},
        "data_class": "MODEL_DEGRADED",
        "features": {side: {"team.elo_state": {"sample_count": 0}} for side in ("home", "away")},
    }
    with pytest.raises(RuntimeError, match="injected"):
        with database.transaction():
            persist_readiness(database, content, "a" * 64)
            raise RuntimeError("injected")
    assert (
        database.execute(
            "SELECT id FROM fixture_feature_readiness WHERE fixture_id=%s LIMIT 1", (fixture_id,)
        ).fetchone()
        is None
    )
    persist_readiness(database, content, "a" * 64)
    persist_readiness(database, content, "a" * 64)
    rows = database.execute(
        "SELECT id,home_history_count,away_history_count FROM fixture_feature_readiness "
        "WHERE fixture_id=%s LIMIT 2",
        (fixture_id,),
    ).fetchall()
    assert len(rows) == 1 and rows[0][1:] == (0, 0)
    with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
        with database.transaction():
            database.execute("DELETE FROM fixture_feature_readiness WHERE id=%s", (rows[0][0],))


def test_routing_materializes_gaps_before_compatibility_can_return() -> None:
    source = (ROOT / "python/src/elevenvector_quantitative/product_refresh.py").read_text()
    routing = source.split("def _materialize_forecasts", 1)[1]
    assert routing.index(
        "persist_readiness(connection, feature.content(), feature.content_hash)"
    ) < routing.index("if selected is None or result is None")
