from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest

from elevenvector_quantitative.acquisition import TransportResponse
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.competition_universe import sync_registry
from elevenvector_quantitative.result_lifecycle import (
    ingest_result_page,
    pending_dates,
    refresh_results,
)

pytestmark = pytest.mark.database


@pytest.fixture()
def connection():
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("local PostgreSQL required")
    with psycopg.connect(url) as connection:
        connection.execute("SELECT 1")
        sync_registry(connection)
        yield connection
        connection.rollback()


def match(connection, *, age=2, state="Not started"):
    suffix = uuid4().hex
    value = {
        "id": f"m1342-{suffix}",
        "date": (datetime.now(UTC) - timedelta(days=age)).isoformat(),
        "state": {"description": state},
        "league": {"id": "34824", "name": "Championship", "season": 2026},
        "homeTeam": {"id": f"h-{suffix}", "name": f"Home {suffix}"},
        "awayTeam": {"id": f"a-{suffix}", "name": f"Away {suffix}"},
    }
    fixture_id = persist_highlightly_fixture(connection, value)
    connection.execute(
        """UPDATE canonical_competition_registry SET competition_id=(
           SELECT competition_id FROM competition_seasons s JOIN fixtures f
           ON f.competition_season_id=s.id WHERE f.id=%s)
           WHERE provider_competition_id='34824'""",
        (fixture_id,),
    )
    return value, fixture_id


class Transport:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status
        self.calls = 0

    def send(self, request):
        assert "/matches?" in request.url and "date=" in request.url
        assert "TeamId" not in request.url
        self.calls += 1
        return TransportResponse(self.status, {}, json.dumps(self.payload).encode())


def test_global_result_ingestion_idempotency_and_terminal_suppression(connection):
    m, fixture_id = match(connection)
    now = datetime.now(UTC)
    day = datetime.fromisoformat(m["date"]).date()
    assert any(r["date"] == day for r in pending_dates(connection, now))
    # No prospective observation is needed, unlike the old outcomes collector.
    m["state"] = {"description": "Finished", "score": {"current": "2 - 1"}}
    payload = {"data": [m], "pagination": {"totalCount": 1}}
    transport = Transport(payload)
    result = refresh_results(
        connection,
        {"HIGHLIGHTLY_API_KEY": "test"},
        as_of=now,
        query_date=day,
        max_requests=1,
        transport=transport,
    )
    assert result["new_results"] == 1 and transport.calls == 1
    assert not any(r["date"] == day for r in pending_dates(connection, now))
    first = connection.execute(
        "SELECT id,observed_at,content_hash FROM fixture_results WHERE fixture_id=%s", (fixture_id,)
    ).fetchall()
    assert len(first) == 1 and first[0][1] >= now
    assert ingest_result_page(connection, payload, now + timedelta(hours=1))["new_results"] == 0
    second = connection.execute(
        "SELECT id,observed_at,content_hash FROM fixture_results WHERE fixture_id=%s", (fixture_id,)
    ).fetchall()
    assert second == first
    assert (
        refresh_results(
            connection,
            {"HIGHLIGHTLY_API_KEY": "test"},
            as_of=now,
            query_date=day,
            transport=transport,
        )["pages"]
        == []
    )
    assert transport.calls == 1


def test_date_page_resumes_and_terminal_dates_never_enter_queue(connection):
    m, _ = match(connection)
    _, cancelled = match(connection, age=3, state="Cancelled")
    _, abandoned = match(connection, age=4, state="Abandoned")
    day = datetime.fromisoformat(m["date"]).date()
    now = datetime.now(UTC)
    transport = Transport({"data": [m], "pagination": {"totalCount": 150}})
    result = refresh_results(
        connection,
        {"HIGHLIGHTLY_API_KEY": "test"},
        as_of=now,
        query_date=day,
        max_requests=1,
        transport=transport,
    )
    assert result["pages"][0]["state"] == "PARTIAL"
    cp = connection.execute(
        "SELECT next_offset,state FROM fixture_result_refresh_checkpoints WHERE query_date=%s",
        (day,),
    ).fetchone()
    assert cp == (100, "PARTIAL")
    pending = pending_dates(connection, now)
    assert len(pending) == 1 and pending[0]["date"] == day
    assert cancelled != abandoned


def test_missing_score_and_identity_conflict_roll_back_without_false_finality(connection):
    m, fixture_id = match(connection)
    m["state"] = {"description": "Finished"}
    assert ingest_result_page(connection, {"data": [m]}, datetime.now(UTC))["unresolved"] == 1
    assert (
        connection.execute(
            "SELECT fixture_status FROM fixtures WHERE id=%s", (fixture_id,)
        ).fetchone()[0]
        == "SCHEDULED"
    )
    m["state"]["score"] = {"current": "1 - 0"}
    m["homeTeam"]["id"] = "different-team"
    assert ingest_result_page(connection, {"data": [m]}, datetime.now(UTC))["unresolved"] == 1
    assert (
        connection.execute(
            "SELECT count(*) FROM fixture_results WHERE fixture_id=%s", (fixture_id,)
        ).fetchone()[0]
        == 0
    )


def test_provider_error_stops_after_one_attempt(connection):
    m, _ = match(connection)
    day = datetime.fromisoformat(m["date"]).date()
    transport = Transport({}, status=429)
    result = refresh_results(
        connection,
        {"HIGHLIGHTLY_API_KEY": "test"},
        as_of=datetime.now(UTC),
        query_date=day,
        transport=transport,
    )
    assert transport.calls == 1
    assert result["pages"][0]["status"] == "RATE_LIMITED"
    assert result["new_results"] == 0
