from __future__ import annotations

import json
import os
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest

from elevenvector_quantitative.acquisition import (
    AcquisitionResult,
    AcquisitionStatus,
    CacheState,
    QuotaState,
    TransportResponse,
    response_hash,
)
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.competition_universe import sync_registry
from elevenvector_quantitative.fixture_provenance import (
    STALE_STATE,
    mark_unresolved,
    reconcile_exact_response,
    retry_delay,
    stale_candidates,
)
from elevenvector_quantitative.result_lifecycle import pending_dates, refresh_results

pytestmark = pytest.mark.database


@pytest.fixture()
def connection():
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("local PostgreSQL required")
    with psycopg.connect(url, autocommit=True) as c:
        with c.transaction(force_rollback=True):
            sync_registry(c)
            yield c


def seeded(c, age=15):
    pid = str(uuid4().int % 10**12 + 1)
    row = {
        "id": pid,
        "date": (datetime.now(UTC) - timedelta(days=age)).isoformat(),
        "league": {"id": "34824", "name": "Championship", "season": 2026},
        "homeTeam": {"id": "h-" + pid, "name": "Home " + pid},
        "awayTeam": {"id": "a-" + pid, "name": "Away " + pid},
        "state": {"description": "Not started"},
    }
    fid = persist_highlightly_fixture(c, row)
    c.execute(
        """UPDATE canonical_competition_registry SET competition_id=(
        SELECT s.competition_id FROM competition_seasons s JOIN fixtures f
          ON f.competition_season_id=s.id WHERE f.id=%s)
        WHERE provider_competition_id='34824'""",
        (fid,),
    )
    return row, fid


def response(payload, status=AcquisitionStatus.SUCCESS_DATA, http=200):
    return AcquisitionResult(
        "highlightly",
        "match_detail",
        status,
        payload,
        datetime.now(UTC),
        CacheState.MISS,
        "exact-fixture-test",
        http,
        QuotaState(remaining=70),
        1,
        None,
        None,
        response_hash=response_hash(payload),
    )


def reconcile(c, row, fid, payload):
    return reconcile_exact_response(
        c, fixture_id=fid, provider_fixture_id=row["id"], result=response(payload)
    )


def test_exact_cache_response_keeps_original_observation_time(connection):
    row, fid = seeded(connection)
    row["state"] = {"description": "Finished", "score": {"current": "2 - 1"}}
    observed = datetime.now(UTC) - timedelta(minutes=5)
    result = replace(
        response([row]),
        status=AcquisitionStatus.CACHE_HIT,
        observed_at=observed,
        cache_state=CacheState.HIT,
        request_units=0,
    )
    outcome = reconcile_exact_response(
        connection, fixture_id=fid, provider_fixture_id=row["id"], result=result
    )
    assert outcome["new_results"] == 1
    assert connection.execute(
        "SELECT observed_at FROM fixture_results WHERE fixture_id=%s LIMIT 1", (fid,)
    ).fetchone() == (observed,)
    assert reconcile_exact_response(
        connection, fixture_id=fid, provider_fixture_id=row["id"], result=result
    )["duplicate"]


def test_absence_is_visible_unresolved_and_not_cancelled(connection):
    row, fid = seeded(connection)
    outcome = reconcile(connection, row, fid, [])
    assert outcome["state"] == STALE_STATE and not outcome["contract_valid"]
    assert connection.execute(
        "SELECT fixture_status FROM fixtures WHERE id=%s", (fid,)
    ).fetchone() == ("SCHEDULED",)
    queue = stale_candidates(connection, datetime.now(UTC))
    assert len(queue) == 1 and not queue[0]["due"] and queue[0]["lifecycle_state"] == STALE_STATE
    assert pending_dates(connection, datetime.now(UTC)) == []
    assert (
        mark_unresolved(
            connection, fid, fingerprint="after-terminal", evidence={}, as_of=datetime.now(UTC)
        )
        is not None
    )


@pytest.mark.parametrize(
    "status,expected,result_count",
    [
        ("Cancelled", "TERMINAL_NO_RESULT", 0),
        ("Abandoned", "TERMINAL_NO_RESULT", 0),
        ("Finished", "TERMINAL_RESULT", 1),
        ("Postponed", "POSTPONED", 0),
    ],
)
def test_authoritative_status_eventually_resolves_without_duplicate(
    connection, status, expected, result_count
):
    row, fid = seeded(connection)
    reconcile(connection, row, fid, [])
    later = deepcopy(row)
    later["state"] = {"description": status, "score": {"current": "2 - 1"}}
    outcome = reconcile(connection, row, fid, [later])
    assert outcome["state"] == expected and outcome["contract_valid"]
    before = connection.execute("SELECT count(*) FROM fixture_lifecycle_observations").fetchone()
    assert reconcile(connection, row, fid, [later])["duplicate"]
    assert (
        connection.execute("SELECT count(*) FROM fixture_lifecycle_observations").fetchone()
        == before
    )
    assert connection.execute(
        "SELECT count(*) FROM fixture_results WHERE fixture_id=%s", (fid,)
    ).fetchone() == (result_count,)
    if expected.startswith("TERMINAL"):
        assert stale_candidates(connection, datetime.now(UTC)) == []


def test_reschedule_preserves_uuid_and_original_identity(connection):
    row, fid = seeded(connection)
    fixture_count = connection.execute("SELECT count(*) FROM fixtures").fetchone()
    later = deepcopy(row)
    later["date"] = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    outcome = reconcile(connection, row, fid, [later])
    assert outcome["state"] == "RESCHEDULED"
    assert connection.execute("SELECT count(*) FROM fixtures").fetchone() == fixture_count
    assert connection.execute(
        "SELECT fixture_id FROM fixture_schedule_observations WHERE fixture_id=%s", (fid,)
    ).fetchone() == (fid,)
    assert connection.execute(
        "SELECT original_kickoff_at FROM fixtures WHERE id=%s", (fid,)
    ).fetchone()[0] == datetime.fromisoformat(row["date"])


@pytest.mark.parametrize("change", ["team", "season", "provider", "penalties"])
def test_conflict_rolls_back_and_never_fuzzy_merges(connection, change):
    row, fid = seeded(connection)
    later = deepcopy(row)
    later["date"] = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    later["state"] = {"description": "Finished", "score": {"current": "1 - 0"}}
    if change == "team":
        later["homeTeam"]["id"] = "different"
    if change == "season":
        later["league"]["season"] = 2025
    if change == "provider":
        later["id"] = "other"
    if change == "penalties":
        later["state"]["description"] = "Finished after penalties"
    before = connection.execute(
        "SELECT md5(to_jsonb(f)::text) FROM fixtures f WHERE id=%s", (fid,)
    ).fetchone()
    assert not reconcile(connection, row, fid, [later])["contract_valid"]
    assert (
        connection.execute(
            "SELECT md5(to_jsonb(f)::text) FROM fixtures f WHERE id=%s", (fid,)
        ).fetchone()
        == before
    )
    assert connection.execute(
        "SELECT count(*) FROM fixture_results WHERE fixture_id=%s", (fid,)
    ).fetchone() == (0,)


def test_unavailable_lookup_does_not_retire_and_history_is_immutable(connection):
    row, fid = seeded(connection)
    result = response({"error": "not found"}, AcquisitionStatus.NOT_FOUND, 404)
    outcome = reconcile_exact_response(
        connection, fixture_id=fid, provider_fixture_id=row["id"], result=result
    )
    assert outcome["state"] == STALE_STATE and not outcome["contract_valid"]
    candidate = stale_candidates(connection, datetime.now(UTC) + timedelta(days=30))[0]
    assert not candidate["due"] and candidate["basis"] == "LOOKUP_ERROR"
    with pytest.raises(psycopg.Error), connection.transaction():
        connection.execute("DELETE FROM fixture_lifecycle_observations WHERE fixture_id=%s", (fid,))
    assert (
        connection.execute(
            "SELECT count(*) FROM fixture_lifecycle_observations WHERE fixture_id=%s", (fid,)
        ).fetchone()[0]
        >= 2
    )


class Transport:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def send(self, request):
        assert "/matches/" in request.url and "?" not in request.url
        self.calls.append(request.url)
        return TransportResponse(200, {}, json.dumps(self.payload).encode())


def test_age_backoff_shared_cap_and_no_date_rescan(connection):
    row, fid = seeded(connection)
    # Seeded discovery receipt has a cooldown; make due by querying after that interval.
    now = datetime.now(UTC)
    transport = Transport([])
    # Missing initial provenance (legacy fixture) is due for one exact lookup.
    row2, fid2 = seeded(connection)
    # The fixture's original event is immutable; use a future due event for deterministic test.
    from elevenvector_quantitative.fixture_provenance import record_observation

    for target in (fid, fid2):
        record_observation(
            connection,
            target,
            state=STALE_STATE,
            basis="TEST_DUE",
            fingerprint=str(target),
            digest="due",
            evidence={},
            next_retry_at=now - timedelta(seconds=1),
        )
    result = refresh_results(
        connection, {"HIGHLIGHTLY_API_KEY": "test"}, as_of=now, transport=transport
    )
    assert len(transport.calls) == 1 and result["provider_units"] == 1 and result["pages"] == []
    result = refresh_results(
        connection,
        {"HIGHLIGHTLY_API_KEY": "test"},
        as_of=now + timedelta(hours=1),
        transport=transport,
    )
    assert len(transport.calls) == 1 and result["provider_units"] == 0


@pytest.mark.parametrize("hours,delay", [(12, 6), (48, 24), (120, 72), (360, 168)])
def test_retry_age_tiers(hours, delay):
    now = datetime.now(UTC)
    assert retry_delay(now - timedelta(hours=hours), now) == timedelta(hours=delay)
