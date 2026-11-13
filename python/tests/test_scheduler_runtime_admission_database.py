"""M13.77 phase-level runtime admission on disposable PostgreSQL 17."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb

from elevenvector_quantitative import football_scheduler as scheduler
from elevenvector_quantitative.acquisition import TransportResponse
from elevenvector_quantitative.scheduler_budget import SchedulerCursor

pytestmark = pytest.mark.database
ROOT = Path(__file__).resolve().parents[2]
COMMIT = "a" * 40


class Clock:
    def __init__(self, value=0.0):
        self.value = value

    def __call__(self):
        return self.value


class JumpClock(Clock):
    def __init__(self, after_start):
        super().__init__(0.0)
        self.after_start = after_start
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return 0.0 if self.calls == 1 else self.after_start


class Transport:
    def __init__(self):
        self.urls = []

    def send(self, request):
        self.urls.append(request.url)
        return TransportResponse(200, {}, b'{"data":[],"pagination":{"totalCount":0}}')


@pytest.fixture()
def database():
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("disposable PostgreSQL required")
    options = conninfo_to_dict(url)
    assert options.get("host") in ("localhost", "127.0.0.1")
    name = "m1377_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        target = make_conninfo(url, dbname=name)
        try:
            with psycopg.connect(target, autocommit=True) as connection:
                for path in sorted((ROOT / "db/migrations").glob("*.sql")):
                    connection.execute(path.read_text())
            yield target
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def seed_continuation(connection, phases):
    run_id = uuid4()
    connection.execute(
        """INSERT INTO football_scheduler_runs
           (id,trigger_source,code_commit,policy_version,state,phase,detail)
           VALUES (%s,'PUBLIC_GITHUB_SCHEDULE_CLAIMED',%s,%s,'PARTIAL','debt',%s)""",
        (
            run_id,
            COMMIT,
            scheduler.POLICY_VERSION,
            Jsonb({"continuation": {"phases": phases}}),
        ),
    )
    return run_id


def seed_service_debt(connection, run_id, phase):
    connection.execute(
        """INSERT INTO football_scheduler_phase_service_debts
           (scheduler_key,phase,defer_reason,originating_run_id)
           VALUES (%s,%s,'RUNTIME_BUDGET_CONTINUATION',%s)""",
        (scheduler.SCHEDULER_KEY, phase, run_id),
    )


def run(connection, clock, transport):
    return scheduler.run_football_scheduler(
        connection,
        {"ELEVENVECTOR_CODE_COMMIT": COMMIT, "HIGHLIGHTLY_API_KEY": "test"},
        clock=clock,
        transport=transport,
    )


def test_m1376_debt_then_far_runtime_defer_and_cross_run_recovery(database, monkeypatch):
    clock = Clock()
    cursor = 0

    def debt_chunk(_connection):
        nonlocal cursor
        rows = 12 if cursor < 36 else 10
        cursor += rows
        clock.value += 9.828_333_5
        return {
            "state": "CHUNK_COMMITTED",
            "date": "2026-09-11",
            "offset": 0,
            "rows_processed": rows,
            "next_row_index": cursor,
            "provider_rows": 100,
            "canonicalized": 2,
            "excluded": rows - 2,
            "unresolved": 0,
            "remaining_pages": 6,
        }

    phases_entered = []

    def discovery(_connection, _environment, _now, transport, *, far=False):
        phases_entered.append("far" if far else "near")
        transport.send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
        return {"state": "PAGE_COMMITTED", "pages": 1}

    monkeypatch.setattr(scheduler, "ingest_next_discovery_debt", debt_chunk)
    monkeypatch.setattr(scheduler, "discover", discovery)
    monkeypatch.setattr(scheduler, "usage", lambda *a: 0)
    with psycopg.connect(database, autocommit=True) as connection:
        seed_continuation(connection, ["debt", "far"])

    blocked_transport = Transport()
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        first = run(connection, clock, blocked_transport)

    assert first["state"] == "PARTIAL"
    assert first["result"] == "PARTIAL_FORWARD_PROGRESS"
    assert first["phases"]["debt"]["chunks_committed"] == 4
    assert first["phases"]["debt"]["next_row_index"] == 46
    assert first["phases"]["debt"]["stop_reason"] == "RUNTIME_BUDGET_CONTINUATION"
    assert first["deferred"]["far"] == "RUNTIME_BUDGET_CONTINUATION"
    assert first["fairness"]["owed_after"][0]["phase"] == "far"
    assert {row["phase"] for row in first["fairness"]["owed_after"]} == {"far", "near", "decision"}
    assert phases_entered == ["far", "near"]
    assert blocked_transport.urls == []
    assert first["provider_calls"] == []
    assert first["application_bytes"] <= 750_000

    clock.value = 0.0
    monkeypatch.setattr(
        scheduler,
        "ingest_next_discovery_debt",
        lambda *_: {"state": "NO_WORK", "remaining_pages": 0},
    )

    def resumed_discovery(_connection, _environment, _now, transport, *, far=False):
        phases_entered.append("far" if far else "near")
        if far:
            transport.send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
            return {"state": "PAGE_COMMITTED", "pages": 1}
        return {"state": "FRESH", "pages": 0}

    monkeypatch.setattr(scheduler, "discover", resumed_discovery)
    monkeypatch.setattr(scheduler, "materialize", lambda *a: [])
    monkeypatch.setattr(
        scheduler,
        "materialize_decisions",
        lambda *a: {"status": "NO_ELIGIBLE_FIXTURES", "continuation_required": False},
    )
    monkeypatch.setattr(scheduler, "refresh_results", lambda *a, **kw: {"status": "NO_WORK"})
    admitted_transport = Transport()
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        second = run(connection, clock, admitted_transport)

    assert second["fairness"]["starting_phase"] == "far"
    assert admitted_transport.urls == ["https://soccer.highlightly.net/matches"]
    assert all(row["phase"] != "far" for row in second["fairness"]["owed_after"])


def test_each_network_phase_rechecks_runtime_and_no_work_creates_no_debt(database, monkeypatch):
    clock = Clock()
    transport = Transport()
    entered = []

    def discovery(_connection, _environment, _now, guarded, *, far=False):
        phase = "far" if far else "near"
        entered.append(phase)
        guarded.send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
        if not far:
            clock.value = 31.0
        return {"state": "PAGE_COMMITTED", "pages": 1}

    def lifecycle(_connection, _environment, *, transport, **_kwargs):
        entered.append("lifecycle")
        transport.send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
        return {"status": "BOUNDED_RUN_COMPLETE"}

    monkeypatch.setattr(scheduler, "discover", discovery)
    monkeypatch.setattr(scheduler, "refresh_results", lifecycle)
    monkeypatch.setattr(scheduler, "usage", lambda *a: 0)
    with psycopg.connect(database, autocommit=True) as connection:
        seed_continuation(connection, ["near", "lifecycle", "far"])
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        result = run(connection, clock, transport)

    assert entered == ["near", "lifecycle", "far"]
    assert len(transport.urls) == 1
    assert result["deferred"] == {
        "lifecycle": "RUNTIME_BUDGET_CONTINUATION",
        "far": "RUNTIME_BUDGET_CONTINUATION",
    }
    assert {row["phase"] for row in result["fairness"]["owed_after"]} == {
        "lifecycle",
        "far",
    }
    assert result["state"] == "PARTIAL"

    clock.value = 40.0
    monkeypatch.setattr(scheduler, "refresh_results", lambda *a, **kw: {"status": "NO_WORK"})
    with psycopg.connect(database, autocommit=True) as connection:
        connection.execute("DELETE FROM football_scheduler_phase_service_debts")
        seed_continuation(connection, ["lifecycle"])
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        no_work = run(connection, clock, Transport())

    assert no_work["fairness"]["owed_after"] == []
    assert no_work.get("deferred", {}) == {}


def test_lifecycle_runtime_defer_is_not_service_and_recovers_next_run(database, monkeypatch):
    clock = JumpClock(39.313_334)
    entered = []

    def lifecycle(_connection, _environment, *, transport, **_kwargs):
        entered.append("lifecycle")
        transport.send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
        return {"status": "BOUNDED_RUN_COMPLETE"}

    monkeypatch.setattr(scheduler, "refresh_results", lifecycle)
    monkeypatch.setattr(scheduler, "usage", lambda *a: 0)
    monkeypatch.setattr(scheduler, "discover", lambda *a, **k: {"state": "FRESH", "pages": 0})
    with psycopg.connect(database, autocommit=True) as connection:
        origin = seed_continuation(connection, ["lifecycle"])
        seed_service_debt(connection, origin, "lifecycle")

    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        refused = run(connection, clock, Transport())

    assert entered == []
    assert refused["fairness"]["service_satisfied"] == []
    assert refused["deferred"]["lifecycle"] == "RUNTIME_BUDGET_CONTINUATION"
    assert refused["fairness"]["owed_after"][0]["phase"] == "lifecycle"

    clock = Clock(0.0)
    transport = Transport()
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        admitted = run(connection, clock, transport)

    assert entered == ["lifecycle"]
    assert transport.urls == ["https://soccer.highlightly.net/matches"]
    assert admitted["fairness"]["starting_phase"] == "lifecycle"
    assert admitted["fairness"]["owed_after"] == []
