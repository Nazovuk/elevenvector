from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import psycopg
import pytest

from elevenvector_quantitative import football_scheduler as scheduler
from elevenvector_quantitative.acquisition import TransportResponse
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.competition_universe import sync_registry
from elevenvector_quantitative.scheduler_budget import SchedulerCursor, SchedulerYield, start_budget
from elevenvector_quantitative.weekly_bulletin import acquire_weekly_bulletin

pytestmark = pytest.mark.database
NOW = datetime(2026, 11, 2, tzinfo=UTC)


@pytest.fixture
def connection():
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("disposable PostgreSQL required")
    assert urlsplit(url).hostname in {"127.0.0.1", "localhost"}
    with psycopg.connect(url, autocommit=True, cursor_factory=SchedulerCursor) as c:
        with c.transaction(force_rollback=True):
            sync_registry(c)
            yield c


def match(prefix, day, number, *, governed=False):
    return {
        "id": f"{prefix}-{day}-{number}",
        "date": f"{day}T12:00:00Z",
        "league": {
            "id": "34824" if governed else "outside",
            "name": "Championship" if governed else "Outside",
            "season": 2026,
        },
        "homeTeam": {"id": prefix + "home", "name": prefix + "home"},
        "awayTeam": {"id": prefix + "away", "name": prefix + "away"},
        "state": {"description": "Not started"},
    }


class BulletinTransport:
    def __init__(self, count, day="2026-11-02", governed=1):
        self.count = count
        self.day = day
        self.governed = governed
        self.prefix = uuid4().hex
        self.calls = []

    def send(self, request):
        query = parse_qs(urlsplit(request.url).query)
        day = query["date"][0]
        offset = int(query["offset"][0])
        self.calls.append((day, offset))
        total = self.count if day == self.day else 0
        rows = [
            match(self.prefix, day, i, governed=i < self.governed)
            for i in range(offset, min(offset + 100, total))
        ]
        payload = {
            "data": rows,
            "pagination": {"limit": 100, "offset": offset, "totalCount": total},
        }
        return TransportResponse(
            200, {"x-ratelimit-requests-remaining": "90"}, json.dumps(payload).encode()
        )


def run(connection, transport, now=NOW):
    start_budget(connection, float("inf"))
    connection.football_budget["phase"] = "near"
    # The real shared guard retains endpoint/call caps; tests avoid the wall clock
    # by using an infinite deadline, while SQL bytes remain strictly accounted.
    guard = scheduler.GovernedTransport(transport, connection, float("inf"))
    result = None
    try:
        result = acquire_weekly_bulletin(
            connection,
            {"HIGHLIGHTLY_API_KEY": "test-only"},
            as_of=now,
            transport=guard,
            used_today=0,
        )
    except SchedulerYield:
        pass
    assert len(guard.calls) <= 4
    assert connection.football_budget["bytes"] <= 750_000
    connection.football_budget = None
    return result


@pytest.mark.parametrize(("count", "nonempty_pages"), [(87, 1), (350, 4), (1000, 10)])
def test_complete_week_all_pages_and_no_hourly_refetch(connection, count, nonempty_pages):
    transport = BulletinTransport(count)
    for _ in range(40):
        result = run(connection, transport)
        if result and result["status"] == "COMPLETE":
            break
    else:
        pytest.fail("weekly inventory did not finish")
    assert len([p for p in transport.calls if p[0] == transport.day]) == nonempty_pages + int(
        count % 100 == 0
    )
    # Six empty provider dates still require six physical calls, not six jobs.
    assert len(transport.calls) == nonempty_pages + 6 + int(count % 100 == 0)
    row = connection.execute(
        "SELECT count(*),bool_and(chunk_a_complete AND chunk_b_complete),"
        "max(partitions_completed) FROM weekly_fixture_bulletins LIMIT 1"
    ).fetchone()
    assert row == (1, True, 7)
    assert (
        connection.execute(
            "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes "
            "WHERE provider_fixture_id LIKE %s LIMIT 1",
            (transport.prefix + "%",),
        ).fetchone()[0]
        == count
    )
    before = list(transport.calls)
    for _ in range(2):
        assert run(connection, transport)["status"] == "COMPLETE"
    assert transport.calls == before
    # Rollover starts another weekly identity automatically.
    run(connection, transport, NOW + timedelta(days=7))
    assert (
        connection.execute("SELECT count(*) FROM weekly_fixture_bulletins LIMIT 1").fetchone()[0]
        == 2
    )


def test_early_fixture_canonical_before_forecast_and_uuid_postponement(connection):
    transport = BulletinTransport(1, day="2026-11-08")
    for _ in range(8):
        result = run(connection, transport)
        if result and result["status"] == "COMPLETE":
            break
    row = match(transport.prefix, transport.day, 0, governed=True)
    fid = connection.execute(
        "SELECT fixture_id FROM provider_entity_mappings WHERE provider='highlightly' "
        "AND entity_type='FIXTURE' AND provider_entity_id=%s LIMIT 1",
        (row["id"],),
    ).fetchone()[0]
    kickoff = connection.execute(
        "SELECT kickoff_at FROM fixtures WHERE id=%s LIMIT 1", (fid,)
    ).fetchone()[0]
    assert kickoff - NOW > timedelta(hours=48)
    assert persist_highlightly_fixture(connection, row) == fid
    row["date"] = "2026-11-09T12:00:00Z"
    row["state"]["description"] = "Postponed"
    assert persist_highlightly_fixture(connection, row) == fid
    assert (
        connection.execute(
            "SELECT count(*) FROM fixture_schedule_observations WHERE fixture_id=%s LIMIT 1", (fid,)
        ).fetchone()[0]
        == 1
    )


def test_retained_page_resume_and_no_backlog_acquisition(connection):
    transport = BulletinTransport(87, governed=87)
    for _ in range(30):
        result = run(connection, transport)
        if result and result["status"] == "COMPLETE":
            break
    assert result and result["status"] == "COMPLETE"
    assert transport.calls.count((transport.day, 0)) == 1
    assert (
        connection.execute(
            "SELECT count(DISTINCT fixture_id) FROM provider_entity_mappings "
            "WHERE provider='highlightly' AND entity_type='FIXTURE' AND provider_entity_id LIKE %s "
            "LIMIT 1",
            (transport.prefix + "%",),
        ).fetchone()[0]
        == 87
    )


@pytest.mark.parametrize("changed", [510, 490])
def test_changed_total_advances_without_restarting_partition(connection, changed):
    transport = BulletinTransport(500)
    run(connection, transport)
    transport.count = changed
    for _ in range(25):
        result = run(connection, transport)
        if result and result["status"] == "COMPLETE":
            break
    assert result and result["status"] == "COMPLETE"
    assert connection.execute(
        "SELECT status,total_count_drift FROM weekly_fixture_bulletins LIMIT 1"
    ).fetchone() == ("COMPLETE", True)
    assert transport.calls.count((transport.day, 0)) == 1


def test_scheduler_legacy_far_slot_cannot_rediscover(connection):
    transport = BulletinTransport(1)
    assert scheduler.discover(connection, {}, NOW, transport, far=True)["provider_calls"] == 0
    assert not transport.calls


def retain(connection, payload, day, offset=0):
    from elevenvector_quantitative.acquisition import AcquisitionStatus, CacheEntry, response_hash
    from elevenvector_quantitative.discovery_pages import discovery_page_fingerprint
    from elevenvector_quantitative.persistence import PostgresAcquisitionStore

    PostgresAcquisitionStore(connection).put_cache(
        CacheEntry(
            discovery_page_fingerprint(day, offset),
            "highlightly",
            "matches",
            payload,
            response_hash(payload),
            NOW - timedelta(days=1),
            None,
            NOW - timedelta(hours=1),
            AcquisitionStatus.SUCCESS_DATA if payload["data"] else AcquisitionStatus.SUCCESS_EMPTY,
            retention_state="PERMITTED",
        )
    )


def test_complete_from_expired_retained_evidence_without_network(connection):
    from elevenvector_quantitative.weekly_bulletin import football_week, provider_dates

    transport = BulletinTransport(350)
    for day in provider_dates(*football_week(NOW)):
        total = transport.count if str(day) == transport.day else 0
        for offset in range(0, max(1, total), 100):
            payload = {
                "data": [
                    match(transport.prefix, str(day), i, governed=i == 0)
                    for i in range(offset, min(offset + 100, total))
                ],
                "pagination": {"offset": offset, "limit": 100, "totalCount": total},
            }
            retain(connection, payload, day, offset)
    for _ in range(20):
        result = run(connection, transport)
        if result and result["status"] == "COMPLETE":
            break
    assert result and result["status"] == "COMPLETE"
    assert transport.calls == []
    assert (
        connection.execute("SELECT count(*) FROM fixture_discovery_checkpoints LIMIT 1").fetchone()[
            0
        ]
        == 0
    )
    with pytest.raises(psycopg.errors.RaiseException), connection.transaction():
        connection.execute("DELETE FROM weekly_fixture_bulletin_pages")


def test_london_week_boundary_and_background_resume_share_ownership(connection):
    from elevenvector_quantitative.product_refresh import ingest_next_discovery_debt

    now = datetime(2026, 10, 5, tzinfo=UTC)
    day = (now - timedelta(days=1)).date()
    prefix = uuid4().hex
    rows = [match(prefix, str(day), i, governed=True) for i in range(2)]
    rows[0]["date"] = "2026-10-04T22:59:59Z"  # Outside the London week.
    rows[1]["date"] = "2026-10-04T23:00:00Z"  # Monday 00:00 BST, included.
    retain(
        connection, {"data": rows, "pagination": {"offset": 0, "limit": 100, "totalCount": 2}}, day
    )
    transport = BulletinTransport(0)
    run(connection, transport, now)
    # Background reconciliation cannot manufacture daily jobs for owned pages.
    ingest_next_discovery_debt(connection)
    outcomes = connection.execute(
        "SELECT provider_fixture_id,outcome,reason FROM fixture_discovery_ingestion_row_outcomes "
        "WHERE provider_fixture_id LIKE %s ORDER BY provider_fixture_id LIMIT 3",
        (prefix + "%",),
    ).fetchall()
    assert outcomes[0][1:] == ("EXCLUDED", "OUTSIDE_LONDON_WEEK")
    assert outcomes[1][1] == "CANONICALIZED"
    assert (
        connection.execute("SELECT count(*) FROM fixture_discovery_checkpoints LIMIT 1").fetchone()[
            0
        ]
        == 0
    )


def test_daily_reserve_refuses_cold_acquisition_without_advancing(connection):
    transport = BulletinTransport(1)
    guard = scheduler.GovernedTransport(transport, connection, float("inf"))
    result = acquire_weekly_bulletin(
        connection,
        {"HIGHLIGHTLY_API_KEY": "test-only"},
        as_of=NOW,
        transport=guard,
        used_today=80,
    )
    assert result["status"].startswith("BLOCKED_WEEKLY_PROVIDER_")
    assert transport.calls == []
    assert connection.execute(
        "SELECT status,next_offset,partitions_completed FROM weekly_fixture_bulletins LIMIT 1"
    ).fetchone() == ("PARTIAL", 0, 0)


def test_repeated_ids_across_pages_are_deduplicated_and_complete(connection):
    for offset in (0, 100):
        retain(
            connection,
            {
                "data": [match("repeated", "2026-11-02", i, governed=i == 0) for i in range(100)],
                "pagination": {"offset": offset, "limit": 100, "totalCount": 200},
            },
            NOW.date(),
            offset,
        )
    transport = BulletinTransport(0)
    for _ in range(15):
        result = run(connection, transport)
        if result and result["status"] == "COMPLETE":
            break
    assert result and result["status"] == "COMPLETE"
    assert ("2026-11-02", 200) in transport.calls
    assert (
        connection.execute(
            "SELECT count(*) FROM provider_entity_mappings WHERE provider='highlightly' "
            "AND entity_type='FIXTURE' AND provider_entity_id='repeated-2026-11-02-0' LIMIT 1"
        ).fetchone()[0]
        == 1
    )
    assert connection.execute(
        "SELECT outcome,reason FROM fixture_discovery_ingestion_row_outcomes "
        "WHERE provider_fixture_id='repeated-2026-11-02-0' ORDER BY reason LIMIT 3"
    ).fetchall() == [
        ("EXCLUDED", "DUPLICATE_WEEKLY_PROVIDER_ID"),
        ("CANONICALIZED", "EXACT_PROVIDER_IDENTITY"),
    ]
