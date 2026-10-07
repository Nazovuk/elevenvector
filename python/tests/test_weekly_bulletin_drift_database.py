from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import psycopg
import pytest
from test_weekly_bulletin_database import NOW, BulletinTransport, match, retain, run

from elevenvector_quantitative.acquisition import (
    AcquisitionResult,
    AcquisitionStatus,
    CacheState,
    QuotaState,
    TransportResponse,
)
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.discovery_pages import discovery_page_fingerprint, register_page_debt
from elevenvector_quantitative.persistence import PostgresAcquisitionStore
from elevenvector_quantitative.product_refresh import ingest_next_discovery_debt
from elevenvector_quantitative.scheduler_budget import SchedulerCursor
from elevenvector_quantitative.universe_population import current_registry_version
from elevenvector_quantitative.weekly_bulletin import football_week, provider_dates

pytest_plugins = ["test_discovery_rollover_database"]
pytestmark = pytest.mark.database


class EmptyProbes:
    def __init__(self):
        self.calls = []

    def send(self, request):
        q = parse_qs(urlsplit(request.url).query)
        day, offset = q["date"][0], int(q["offset"][0])
        self.calls.append((day, offset))
        return TransportResponse(
            200,
            {},
            json.dumps(
                {"data": [], "pagination": {"offset": offset, "limit": 100, "totalCount": 0}}
            ).encode(),
        )


def position(c):
    return c.execute(
        "SELECT provider_date,next_offset,partitions_completed,status "
        "FROM weekly_fixture_bulletins LIMIT 1"
    ).fetchone(), c.execute(
        "SELECT coalesce(sum(next_row_index),0) FROM fixture_discovery_ingestion_debts LIMIT 1"
    ).fetchone()[0]


@pytest.mark.parametrize(
    "totals,counts",
    [
        ([166, 172], [100, 72]),
        ([166, 166], [100, 100]),
        ([220, 180], [100, 80]),
        ([250, 250], [100, 50]),
    ],
)
def test_no_progress_repeat_on_totalcount_drift_and_restart(database, totals, counts):
    prefix = uuid4().hex
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        for page, (total, count) in enumerate(zip(totals, counts, strict=True)):
            retain(
                c,
                {
                    "data": [match(prefix, str(NOW.date()), page * 100 + i) for i in range(count)],
                    "pagination": {"offset": page * 100, "limit": 100, "totalCount": total},
                },
                NOW.date(),
                page * 100,
            )
        for day in provider_dates(*football_week(NOW))[1:]:
            retain(c, {"data": [], "pagination": {"offset": 0, "limit": 100, "totalCount": 0}}, day)
    transport = EmptyProbes()
    previous = None
    for _ in range(20):
        # Each execution uses a fresh connection: no in-memory drift/cursor authority.
        with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
            result = run(c, transport)
            current = position(c)
            assert current != previous, "NO_PROGRESS_REPEAT_ON_TOTALCOUNT_DRIFT"
            previous = current
            if result and result["status"] == "COMPLETE":
                break
    assert result and result["status"] == "COMPLETE"
    assert transport.calls == [(str(NOW.date()), 200)]


def test_current_week_shaped_retained_recovery_requires_only_four_terminal_probes(database):
    now = datetime(2026, 10, 7, tzinfo=UTC)
    shapes = {
        "2026-10-04": [(361, 100), (361, 100), (361, 100), (361, 61)],
        "2026-10-05": [(90, 90)],
        "2026-10-06": [(166, 100), (172, 72)],
        "2026-10-07": [(164, 100), (164, 64)],
        "2026-10-08": [(101, 100), (101, 1)],
        "2026-10-09": [(311, 100), (315, 100), (320, 100), (320, 20)],
        "2026-10-10": [(836, 100)] + [(833, 100)] * 7 + [(833, 33)],
        "2026-10-11": [(567, 100)] + [(582, 100)] * 4 + [(585, 85)],
    }
    prefix = uuid4().hex
    originals = []
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        version = current_registry_version(c)
        for day, pages in shapes.items():
            date = datetime.fromisoformat(day).date()
            for page, (total, count) in enumerate(pages):
                rows = [match(prefix, day, page * 100 + i, governed=i == 0) for i in range(count)]
                retain(
                    c,
                    {
                        "data": rows,
                        "pagination": {"offset": page * 100, "limit": 100, "totalCount": total},
                    },
                    date,
                    page * 100,
                )
                fp = discovery_page_fingerprint(date, page * 100)
                entry = PostgresAcquisitionStore(c).get_cache(fp)
                originals.append((fp, entry.response_hash, entry.payload))
                if day == "2026-10-06" and page == 0:
                    existing_id = persist_highlightly_fixture(c, rows[0])
                    existing_provider_id = rows[0]["id"]
                if day == "2026-10-11" and page in (4, 5):
                    register_page_debt(
                        c,
                        AcquisitionResult(
                            "highlightly",
                            "matches",
                            AcquisitionStatus.CACHE_HIT,
                            entry.payload,
                            entry.observed_at,
                            CacheState.HIT,
                            fp,
                            None,
                            QuotaState(),
                            0,
                            None,
                            None,
                            response_hash=entry.response_hash,
                        ),
                        day=date,
                        offset=page * 100,
                        registry_version=version,
                    )
        # Existing Oct 11 reconciliation resumes at row 12/100 and row 0/85.
        progress = ingest_next_discovery_debt(c)
        assert progress["offset"] == 400 and progress["next_row_index"] == 12
    transport = EmptyProbes()
    previous = None
    for _ in range(65):
        with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
            result = run(c, transport, now)
            current = position(c)
            assert current != previous, "NO_PROGRESS_REPEAT_ON_TOTALCOUNT_DRIFT"
            previous = current
            if result and result["status"] == "COMPLETE":
                break
    assert result and result["status"] == "COMPLETE"
    assert transport.calls == [
        ("2026-10-06", 200),
        ("2026-10-09", 400),
        ("2026-10-10", 900),
        ("2026-10-11", 600),
    ]
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        assert c.execute(
            "SELECT chunk_a_complete,chunk_b_complete,total_count_drift "
            "FROM weekly_fixture_bulletins LIMIT 1"
        ).fetchone() == (True, True, True)
        assert (
            c.execute(
                "SELECT fixture_id FROM provider_entity_mappings WHERE provider='highlightly' "
                "AND entity_type='FIXTURE' AND provider_entity_id=%s LIMIT 1",
                (existing_provider_id,),
            ).fetchone()[0]
            == existing_id
        )
        for fp, digest, payload in originals:
            assert PostgresAcquisitionStore(c).get_cache_version(fp, digest).payload == payload
        assert (
            c.execute(
                "SELECT count(*) FROM fixture_discovery_ingestion_debts "
                "WHERE state='PENDING' OR unresolved_rows>0 LIMIT 1"
            ).fetchone()[0]
            == 0
        )
        before = list(transport.calls)
        assert run(c, transport, now + timedelta(hours=1))["status"] == "COMPLETE"
        assert transport.calls == before


def test_current_partial_terminal_page_is_authoritative_despite_prior_drift(database):
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        retain(
            c,
            {
                "data": [match("old", str(NOW.date()), i) for i in range(100)],
                "pagination": {"offset": 0, "limit": 100, "totalCount": 166},
            },
            NOW.date(),
        )
        transport = BulletinTransport(172, governed=0)
        for _ in range(15):
            result = run(c, transport)
            if result and result["status"] == "COMPLETE":
                break
        assert result and result["status"] == "COMPLETE"
        assert (str(NOW.date()), 100) in transport.calls
        assert (str(NOW.date()), 200) not in transport.calls


def test_ambiguous_cached_empty_page_requires_one_fresh_probe(database):
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        for offset, total, count in ((0, 166, 100), (100, 172, 72), (200, 1000, 0)):
            retain(
                c,
                {
                    "data": [match("cache", str(NOW.date()), offset + i) for i in range(count)],
                    "pagination": {"offset": offset, "limit": 100, "totalCount": total},
                },
                NOW.date(),
                offset,
            )
        transport = EmptyProbes()
        for _ in range(15):
            result = run(c, transport)
            if result and result["status"] == "COMPLETE":
                break
        assert result and result["status"] == "COMPLETE"
        assert transport.calls.count((str(NOW.date()), 200)) == 1
        assert c.execute(
            "SELECT acquired_live FROM weekly_fixture_bulletin_pages "
            "WHERE provider_date=%s AND page_offset=200 LIMIT 1",
            (NOW.date(),),
        ).fetchone() == (True,)
