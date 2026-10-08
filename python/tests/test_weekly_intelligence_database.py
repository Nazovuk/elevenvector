"""Closed-inventory intelligence qualification; all provider evidence is local."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta

import pytest
from test_football_scheduler_database import market_connection as database_connection
from test_football_scheduler_database import match, seed
from test_scheduler_decision_materialization_database import seed_fixture
from test_shadow_database import persist_market_snapshot

from elevenvector_quantitative import football_scheduler as scheduler
from elevenvector_quantitative.acquisition import TransportResponse
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.registry import CompatibilityError
from elevenvector_quantitative.scheduler_budget import start_budget
from elevenvector_quantitative.universe_population import current_registry_version
from elevenvector_quantitative.weekly_bulletin import football_week

pytestmark = pytest.mark.database

market_connection = database_connection


def test_first_feature_work_precedes_already_serviced_retries(market_connection, monkeypatch):
    c = market_connection
    target, _, _ = seed(c, monkeypatch)
    now = datetime.now(UTC)
    scheduler.materialize(c, now, "a" * 40, time.monotonic() + 30)
    c.execute(
        "UPDATE football_materialization_attempts SET retry_after=%s WHERE fixture_id=%s",
        (now, target),
    )
    later = seed_fixture(c, kickoff=now + timedelta(hours=13))
    # The new competition must be governed by the registry for feature selection.
    c.execute(
        "UPDATE canonical_competition_registry SET competition_id=("
        "SELECT s.competition_id FROM fixtures f JOIN competition_seasons s "
        "ON s.id=f.competition_season_id WHERE f.id=%s) WHERE provider_competition_id='34824'",
        (later,),
    )
    assert scheduler.due_fixtures(c, now)[0][0] == later


@pytest.mark.parametrize("immutable_scope", [True, False])
def test_scope_stops_retry_but_quality_keeps_existing_retry(
    market_connection, monkeypatch, immutable_scope
):
    c = market_connection
    target, future, _ = seed(c, monkeypatch)

    def incompatible(*args, **kwargs):
        raise CompatibilityError(
            "model artifact has no parameters for both fixture teams"
            if immutable_scope
            else "data class is incompatible with model artifact"
        )

    monkeypatch.setattr(scheduler, "infer_with_artifact", incompatible)
    now = datetime.now(UTC)
    scheduler.materialize(c, now, "a" * 40, time.monotonic() + 30)
    retry, state = c.execute(
        "SELECT retry_after,state FROM football_materialization_attempts WHERE fixture_id=%s",
        (target,),
    ).fetchone()
    assert state == "ARTIFACT_OR_FEATURE_INCOMPATIBLE"
    assert retry == (
        datetime.fromisoformat(future["date"]) if immutable_scope else now + timedelta(hours=6)
    )


def test_feature_capacity_four_first_services_within_unchanged_budget(
    market_connection, monkeypatch
):
    c = market_connection
    target, future, _ = seed(c, monkeypatch, history_count=12)
    prefix = future["homeTeam"]["id"].removesuffix("h")
    for index in range(21, 28):
        persist_highlightly_fixture(
            c,
            match(
                prefix,
                datetime.fromisoformat(future["date"]) + timedelta(minutes=index),
                number=index,
            ),
        )
    start_budget(c, time.monotonic() + 45)
    started = time.monotonic()
    result = scheduler.materialize(c, datetime.now(UTC), "a" * 40, time.monotonic() + 43)
    elapsed = time.monotonic() - started
    assert len(result) >= 4
    assert all(row["prediction_id"] for row in result)
    assert any(row["fixture_id"] == str(target) for row in result)
    assert c.football_budget["bytes"] <= 750_000
    assert elapsed < 43
    print(
        {
            "case": "feature_capacity",
            "fixtures": len(result),
            "application_bytes": c.football_budget["bytes"],
            "seconds": elapsed,
        }
    )


def test_closed_310_inventory_progresses_after_window_opens(market_connection, monkeypatch):
    c = market_connection
    target, _, _ = seed(c, monkeypatch, history_count=12)
    now = datetime.now(UTC).replace(microsecond=0)
    kickoff = now + timedelta(hours=47, minutes=55)
    c.execute("UPDATE fixtures SET kickoff_at=%s WHERE id=%s", (kickoff, target))
    for index in range(309):
        seed_fixture(c, kickoff=now + timedelta(hours=60, minutes=index))
    start, end = football_week(now)
    c.execute(
        "INSERT INTO weekly_fixture_bulletins(week_start,week_end,registry_version,"
        "provider_date,chunk,chunk_a_complete,chunk_b_complete,status,partitions_completed) "
        "VALUES (%s,%s,%s,%s,'B',true,true,'COMPLETE',8)",
        (start.date(), end.date(), current_registry_version(c), start.date()),
    )
    home, away = c.execute(
        "SELECT h.canonical_name,a.canonical_name FROM fixtures f JOIN teams h "
        "ON h.id=f.home_team_id JOIN teams a ON a.id=f.away_team_id WHERE f.id=%s",
        (target,),
    ).fetchone()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            if cls.instant is None:
                return datetime.now(tz)
            return cls.instant.astimezone(tz) if tz else cls.instant.replace(tzinfo=None)

    class LocalProvider:
        calls = []

        def send(self, request):
            assert "/matches" not in request.url  # Completed discovery is never reopened.
            self.calls.append(request.url)
            if "/events" in request.url:
                payload = {
                    "data": [
                        {
                            "id": "closed-week-event",
                            "league": {"name": "England - Championship"},
                            "homeTeam": {"name": home},
                            "awayTeam": {"name": away},
                            "date": kickoff.isoformat(),
                        }
                    ]
                }
            else:
                payload = {
                    "data": [
                        {
                            "id": "closed-week-event",
                            "bookmaker": {"key": "williamhill", "name": "William Hill"},
                            "market": "ML",
                            "updatedAt": now.isoformat(),
                            "outcomes": [
                                {"name": home, "price": 2.1},
                                {"name": "Draw", "price": 3.2},
                                {"name": away, "price": 3.7},
                            ],
                        }
                    ]
                }
            return TransportResponse(200, {}, json.dumps(payload).encode())

    Clock.instant = now - timedelta(hours=2)
    monkeypatch.setattr(scheduler, "datetime", Clock)
    monkeypatch.setattr(scheduler, "refresh_results", lambda *a, **kw: {"status": "NO_WORK"})
    transport = LocalProvider()
    env = {
        "ELEVENVECTOR_CODE_COMMIT": "a" * 40,
        "HIGHLIGHTLY_API_KEY": "disposable-test",
        "ODDS_API_IO_KEY": "disposable-test",
    }
    before = scheduler.run_football_scheduler(c, env, transport=transport)
    assert before["state"] != "FAILED", before
    assert c.execute("SELECT count(*) FROM prediction_snapshots").fetchone() == (0,)
    assert transport.calls == []
    Clock.instant = None
    runs = [scheduler.run_football_scheduler(c, env, transport=transport) for _ in range(24)]
    assert all(run["state"] != "FAILED" for run in runs), runs
    assert all(len(run["provider_calls"]) <= 4 for run in runs)
    assert all(run["application_bytes"] <= 750_000 for run in runs)
    for table in (
        "feature_snapshots",
        "prediction_snapshots",
        "prospective_observations",
        "market_snapshots",
        "market_intelligence_snapshots",
        "decision_snapshots",
    ):
        assert c.execute(f"SELECT count(*) FROM {table} WHERE fixture_id=%s", (target,)).fetchone()[
            0
        ], {"table": table, "phases": [run["phases"] for run in runs]}
    assert c.execute("SELECT count(DISTINCT fixture_id) FROM decision_snapshots").fetchone() == (
        310,
    )
    assert len(transport.calls) == 2
    assert c.execute("SELECT status FROM weekly_fixture_bulletins").fetchone() == ("COMPLETE",)
    print(
        {
            "case": "closed_310_inventory",
            "runs": len(runs),
            "local_provider_calls": len(transport.calls),
            "max_application_bytes": max(run["application_bytes"] for run in runs),
        }
    )


def test_sixteen_full_evidence_decisions_fit_atomic_batch(market_connection, monkeypatch):
    c = market_connection
    target, future, _ = seed(c, monkeypatch, history_count=12)
    prefix = future["homeTeam"]["id"].removesuffix("h")
    fixtures = [target]
    for index in range(21, 36):
        fixtures.append(
            persist_highlightly_fixture(
                c,
                match(
                    prefix,
                    datetime.fromisoformat(future["date"]) + timedelta(minutes=index),
                    number=index,
                ),
            )
        )
    for _ in range(2):
        start_budget(c, time.monotonic() + 45)
        assert (
            len(scheduler.materialize(c, datetime.now(UTC), "a" * 40, time.monotonic() + 43)) == 8
        )
    for fixture in fixtures:
        persist_market_snapshot(
            c, fixture_id=fixture, observed_at=datetime.now(UTC) - timedelta(minutes=1)
        )
    start_budget(c, time.monotonic() + 45)
    started = time.monotonic()
    result = scheduler.materialize_decisions(c, datetime.now(UTC))
    elapsed = time.monotonic() - started
    assert result["fixtures_attempted"] == 16
    assert result["snapshots_inserted"] == 48
    assert c.execute("SELECT count(*) FROM market_intelligence_snapshots").fetchone() == (48,)
    assert c.football_budget["bytes"] <= scheduler.PHASE_ESTIMATES["decision"]
    assert elapsed < scheduler.DECISION_PHASE_RUNTIME_SECONDS
    print(
        {
            "case": "sixteen_full_decisions",
            "application_bytes": c.football_budget["bytes"],
            "seconds": elapsed,
        }
    )
