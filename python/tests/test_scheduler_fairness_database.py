"""Persistent cross-run scheduler fairness on disposable PostgreSQL 17."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb

from elevenvector_quantitative import football_scheduler as scheduler
from elevenvector_quantitative.scheduler_budget import SchedulerCursor, SchedulerYield

pytestmark = pytest.mark.database
ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db/migrations/0025_m13_64_scheduler_phase_fairness.sql"
COMMIT = "a" * 40


def create_database(prefix: str):
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("disposable PostgreSQL required")
    options = conninfo_to_dict(url)
    assert options.get("host") in ("localhost", "127.0.0.1")
    return url, prefix + uuid4().hex


@pytest.fixture()
def database():
    url, name = create_database("m1364_")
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


def previous_run(connection, phases):
    run_id = uuid4()
    connection.execute(
        """INSERT INTO football_scheduler_runs
           (id,trigger_source,code_commit,policy_version,state,phase,detail)
           VALUES (%s,'GITHUB_SCHEDULE_CLAIMED',%s,%s,'PARTIAL','far',%s)""",
        (
            run_id,
            COMMIT,
            scheduler.POLICY_VERSION,
            Jsonb({"continuation": {"phases": phases}}),
        ),
    )
    return run_id


def seed_service_debt(connection, run_id, phase, order):
    connection.execute(
        """INSERT INTO football_scheduler_phase_service_debts
           (scheduler_key,phase,defer_reason,originating_run_id,deferred_at)
           VALUES (%s,%s,'APPLICATION_BUDGET_CONTINUATION',%s,%s)""",
        (
            scheduler.SCHEDULER_KEY,
            phase,
            run_id,
            datetime(2026, 9, 11, tzinfo=UTC) + timedelta(seconds=order),
        ),
    )


def install_noop_phases(monkeypatch, calls, *, spend_before_far=False, debt_remaining=True):
    def debt(connection):
        calls.append("debt")
        return {
            "state": "CHUNK_COMMITTED" if debt_remaining else "NO_WORK",
            "rows_processed": int(debt_remaining),
            "remaining_pages": int(debt_remaining),
        }

    def discover(connection, *args, **kwargs):
        phase = "far" if kwargs.get("far") else "near"
        calls.append(phase)
        if debt_remaining:
            return {"state": "PAGE_COMMITTED", "pages": 1, "debt_registered": True}
        return {"state": "FRESH", "pages": 0}

    def features(connection, *args):
        calls.append("features")
        return []

    def decisions(connection, *args):
        calls.append("decision")
        return {"status": "NO_ELIGIBLE_FIXTURES", "continuation_required": False}

    def lifecycle(connection, *args, **kwargs):
        calls.append("lifecycle")
        if spend_before_far:
            connection.football_budget["bytes"] = 600_000
        return {"status": "BOUNDED_RUN_COMPLETE", "new_results": 0}

    monkeypatch.setattr(scheduler, "ingest_next_discovery_debt", debt)
    monkeypatch.setattr(scheduler, "discover", discover)
    monkeypatch.setattr(scheduler, "materialize", features)
    monkeypatch.setattr(scheduler, "materialize_decisions", decisions)
    monkeypatch.setattr(
        scheduler,
        "acquire_scheduled_shadow_markets",
        lambda *_args, **_kwargs: {
            "status": "NO_DUE_MARKET",
            "continuation_required": False,
            "snapshots_persisted": 0,
        },
    )
    monkeypatch.setattr(scheduler, "refresh_results", lifecycle)


def run(connection):
    return scheduler.run_football_scheduler(
        connection,
        {"ELEVENVECTOR_CODE_COMMIT": COMMIT, "HIGHLIGHTLY_API_KEY": "unused"},
    )


def test_m1364_migration_rolls_back_and_constraints_are_deterministic():
    url, name = create_database("m1364_migration_")
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        target = make_conninfo(url, dbname=name)
        try:
            with psycopg.connect(target, autocommit=True) as connection:
                for path in sorted((ROOT / "db/migrations").glob("*.sql")):
                    if path == MIGRATION:
                        break
                    connection.execute(path.read_text())
                before = connection.execute(
                    "SELECT count(*) FROM football_scheduler_runs"
                ).fetchone()
                with connection.transaction(force_rollback=True):
                    connection.execute(MIGRATION.read_text())
                    assert connection.execute(
                        "SELECT to_regclass('football_scheduler_phase_service_debts')"
                    ).fetchone()[0]
                assert connection.execute(
                    "SELECT to_regclass('football_scheduler_phase_service_debts')"
                ).fetchone() == (None,)
                assert (
                    connection.execute("SELECT count(*) FROM football_scheduler_runs").fetchone()
                    == before
                )
                connection.execute(MIGRATION.read_text())
                run_id = previous_run(connection, ["far"])
                seed_service_debt(connection, run_id, "far", 0)
                with pytest.raises(psycopg.errors.UniqueViolation):
                    seed_service_debt(connection, run_id, "far", 1)
                assert connection.execute(
                    "SELECT phase,wait_cycles FROM football_scheduler_phase_service_debts"
                ).fetchall() == [("far", 0)]
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def test_budget_deferred_far_is_persisted_and_admitted_first_after_restart(database, monkeypatch):
    first_calls = []
    install_noop_phases(monkeypatch, first_calls, spend_before_far=True)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        first = run(connection)
        assert first["deferred"]["far"] == "APPLICATION_BUDGET_CONTINUATION"
        assert first["fairness"]["owed_after"][0]["phase"] == "far"
        assert first["application_bytes"] <= 750_000

    second_calls = []
    install_noop_phases(monkeypatch, second_calls, spend_before_far=False)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        second = run(connection)
        assert second["fairness"]["starting_phase"] == "far"
        assert second_calls[0] == "far"
        assert second["fairness"]["admissions"] == [
            {
                "phase": "far",
                "application_bytes": 180_000,
                "runtime_seconds": scheduler.NETWORK_PHASE_RUNTIME_HEADROOM_SECONDS,
                "status": "ADMITTED_FIRST_BY_SERVICE_DEBT",
            }
        ]
        assert second["fairness"]["service_satisfied"][0]["phase"] == "far"
        assert all(row["phase"] != "far" for row in second["fairness"]["owed_after"])
        assert second["application_bytes"] <= 750_000


def test_multiple_owed_phases_rotate_without_lifecycle_or_far_starvation(database, monkeypatch):
    with psycopg.connect(database, autocommit=True) as connection:
        origin = previous_run(
            connection, ["debt", "near", "features", "decision", "lifecycle", "far"]
        )
        seed_service_debt(connection, origin, "lifecycle", 0)
        seed_service_debt(connection, origin, "far", 1)

    first_calls = []
    install_noop_phases(monkeypatch, first_calls, spend_before_far=True)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        first = run(connection)
        assert first_calls[0] == "lifecycle"
        assert first["fairness"]["service_satisfied"][0]["phase"] == "lifecycle"
        assert first["fairness"]["owed_after"][0]["phase"] == "far"

    second_calls = []
    install_noop_phases(monkeypatch, second_calls, spend_before_far=False)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        second = run(connection)
        assert second_calls[0] == "far"
        assert {row["phase"] for row in second["fairness"]["service_satisfied"]} >= {"far"}
        assert all(
            row["phase"] not in {"lifecycle", "far"} for row in second["fairness"]["owed_after"]
        )
        assert first["application_bytes"] <= 750_000
        assert second["application_bytes"] <= 750_000


def test_debt_clears_only_after_admitted_phase_opportunity(database, monkeypatch):
    with psycopg.connect(database, autocommit=True) as connection:
        origin = previous_run(connection, ["far"])
        seed_service_debt(connection, origin, "far", 0)

    calls = []
    install_noop_phases(monkeypatch, calls, debt_remaining=False)
    normal_preflight = scheduler.preflight

    def refuse_far(connection, estimate):
        if connection.football_budget["phase"] == "far":
            raise SchedulerYield("APPLICATION_BUDGET_CONTINUATION")
        return normal_preflight(connection, estimate)

    monkeypatch.setattr(scheduler, "preflight", refuse_far)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        refused = run(connection)
        assert "far" not in calls
        assert refused["fairness"]["service_satisfied"] == []
        assert refused["fairness"]["owed_after"][0]["phase"] == "far"
        assert refused["fairness"]["owed_after"][0]["wait_cycles"] == 1

    monkeypatch.setattr(scheduler, "preflight", normal_preflight)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        admitted = run(connection)
        assert admitted["fairness"]["starting_phase"] == "far"
        assert admitted["fairness"]["owed_after"] == []


def test_runtime_admission_reserve_preserves_debt_before_phase_entry(database, monkeypatch):
    with psycopg.connect(database, autocommit=True) as connection:
        origin = previous_run(connection, ["far"])
        seed_service_debt(connection, origin, "far", 0)

    calls = []
    install_noop_phases(monkeypatch, calls, debt_remaining=False)

    def refuse_runtime(connection, required_seconds):
        assert required_seconds in {
            scheduler.NETWORK_PHASE_RUNTIME_HEADROOM_SECONDS,
            scheduler.DECISION_PHASE_RUNTIME_SECONDS,
        }
        raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")

    monkeypatch.setattr(scheduler, "runtime_preflight", refuse_runtime)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        refused = run(connection)
        assert "far" not in calls
        assert refused["fairness"]["admissions"] == []
        assert refused["fairness"]["service_satisfied"] == []
        assert refused["fairness"]["owed_after"][0]["phase"] == "far"
        assert refused["fairness"]["owed_after"][0]["reason"] == "RUNTIME_BUDGET_CONTINUATION"


def test_noop_phases_create_no_phantom_service_debt(database, monkeypatch):
    calls = []
    install_noop_phases(monkeypatch, calls, debt_remaining=False)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        result = run(connection)
        assert result["fairness"]["owed_before"] == []
        assert result["fairness"]["owed_after"] == []
        assert result["fairness"]["deferred"] == []
        assert result["application_bytes"] <= 750_000


def test_six_phase_fifo_bound_and_concurrent_claim_exclusion(database, monkeypatch):
    with psycopg.connect(database, autocommit=True) as connection:
        origin = previous_run(connection, list(scheduler.CANONICAL_PHASES))
        for order, phase in enumerate(scheduler.CANONICAL_PHASES):
            seed_service_debt(connection, origin, phase, order)
        debts = scheduler.fairness_debts(connection)
        assert scheduler.prioritize_owed_phases([], debts) == list(scheduler.CANONICAL_PHASES)
        assert len(debts) == scheduler.MAX_ELIGIBLE_PHASE_WAIT_CYCLES == 8

    calls = []
    install_noop_phases(monkeypatch, calls, debt_remaining=False)
    with psycopg.connect(database, autocommit=True) as locked:
        locked.execute("SELECT pg_advisory_lock(hashtext(%s))", (scheduler.LOCK,))
        try:
            with psycopg.connect(
                database, autocommit=True, cursor_factory=SchedulerCursor
            ) as contender:
                assert run(contender)["state"] == "SKIPPED_RUN_IN_PROGRESS"
                assert contender.execute(
                    "SELECT count(*) FROM football_scheduler_phase_service_debts"
                ).fetchone() == (8,)
        finally:
            locked.execute("SELECT pg_advisory_unlock(hashtext(%s))", (scheduler.LOCK,))


def test_continuous_near_arrival_and_expensive_lifecycle_cannot_starve_far(database, monkeypatch):
    calls_by_run = []
    near_dates = []
    cycle = 0

    def debt(connection):
        calls_by_run[-1].append("debt")
        return {"state": "CHUNK_COMMITTED", "rows_processed": 3, "remaining_pages": 4}

    def discover(connection, *args, **kwargs):
        phase = "far" if kwargs.get("far") else "near"
        calls_by_run[-1].append(phase)
        if phase == "near":
            near_dates.append(datetime(2026, 9, 11, tzinfo=UTC).date() + timedelta(days=cycle))
            return {
                "state": "PAGE_COMMITTED",
                "pages": 1,
                "fixtures": 100,
                "debt_registered": True,
            }
        return {"state": "PAGE_COMMITTED", "pages": 1, "fixtures": 100}

    def features(connection, *args):
        calls_by_run[-1].append("features")
        return [{"state": "B3_SHADOW_CAPTURED"}]

    def decisions(connection, *args):
        calls_by_run[-1].append("decision")
        return {"status": "NO_ELIGIBLE_FIXTURES", "continuation_required": False}

    def lifecycle(connection, *args, **kwargs):
        calls_by_run[-1].append("lifecycle")
        connection.football_budget["bytes"] = 600_000
        return {"status": "BOUNDED_RUN_COMPLETE", "new_results": 1}

    monkeypatch.setattr(scheduler, "ingest_next_discovery_debt", debt)
    monkeypatch.setattr(scheduler, "discover", discover)
    monkeypatch.setattr(scheduler, "materialize", features)
    monkeypatch.setattr(scheduler, "materialize_decisions", decisions)
    monkeypatch.setattr(scheduler, "refresh_results", lifecycle)

    far_cycles = []
    for cycle in range(4):
        calls_by_run.append([])
        with psycopg.connect(
            database, autocommit=True, cursor_factory=SchedulerCursor
        ) as connection:
            result = run(connection)
            assert result["application_bytes"] <= 750_000
            if "far" in calls_by_run[-1]:
                far_cycles.append(cycle)
    assert near_dates == sorted(near_dates)
    assert far_cycles
    assert max(b - a for a, b in zip(far_cycles, far_cycles[1:])) <= 2
    assert any(run_calls[0] == "far" for run_calls in calls_by_run[1:])


def test_multichunk_service_stabilizes_continuous_bounded_arrival(database, monkeypatch):
    pages = [0]
    opportunities = {phase: [] for phase in ("near", "features", "decision", "lifecycle", "far")}
    backlog = [100]
    cycle = 0

    def spend(connection, amount):
        connection.football_budget["bytes"] += amount

    def debt(connection):
        if not pages:
            return {"state": "NO_WORK", "rows_processed": 0, "remaining_pages": 0}
        spend(connection, 65_000)
        start = pages[0]
        rows = min(12, 100 - start)
        pages[0] += rows
        terminal = pages[0] == 100
        end = pages[0]
        if terminal:
            pages.pop(0)
        return {
            "state": "PAGE_TERMINAL" if terminal else "CHUNK_COMMITTED",
            "date": "2026-09-13",
            "offset": 0,
            "rows_processed": rows,
            "next_row_index": end,
            "provider_rows": 100,
            "canonicalized": min(3, rows),
            "excluded": max(0, rows - 3),
            "unresolved": 0,
            "remaining_pages": len(pages),
        }

    def discover(connection, *args, **kwargs):
        phase = "far" if kwargs.get("far") else "near"
        opportunities[phase].append(cycle)
        spend(connection, 100_000 if phase == "far" else 30_000)
        if phase == "far":
            pages.append(0)
            return {"state": "PAGE_COMMITTED", "pages": 1, "debt_registered": True}
        return {"state": "FRESH", "pages": 0}

    def features(connection, *args):
        opportunities["features"].append(cycle)
        spend(connection, 100_000)
        return [{"state": "B3_SHADOW_CAPTURED"}]

    def decisions(connection, *args):
        opportunities["decision"].append(cycle)
        spend(connection, 100_000)
        return {"status": "NO_ELIGIBLE_FIXTURES", "continuation_required": False}

    def lifecycle(connection, *args, **kwargs):
        opportunities["lifecycle"].append(cycle)
        spend(connection, 100_000)
        return {"status": "BOUNDED_RUN_COMPLETE", "new_results": 1}

    monkeypatch.setattr(scheduler, "ingest_next_discovery_debt", debt)
    monkeypatch.setattr(scheduler, "discover", discover)
    monkeypatch.setattr(scheduler, "materialize", features)
    monkeypatch.setattr(scheduler, "materialize_decisions", decisions)
    monkeypatch.setattr(scheduler, "refresh_results", lifecycle)

    for cycle in range(1, 13):
        with psycopg.connect(
            database, autocommit=True, cursor_factory=SchedulerCursor
        ) as connection:
            result = run(connection)
            assert result["state"] != "FAILED", result
            assert result["application_bytes"] <= 750_000
            assert result["provider_calls"] == []
            backlog.append(sum(100 - cursor for cursor in pages))

    assert max(backlog) <= 200
    assert backlog[-1] <= backlog[0]
    for values in opportunities.values():
        assert values
        assert max(b - a for a, b in zip(values, values[1:])) <= 6
    with psycopg.connect(database, autocommit=True) as connection:
        assert (
            max((row["wait_cycles"] for row in scheduler.fairness_debts(connection)), default=0)
            <= scheduler.MAX_ELIGIBLE_PHASE_WAIT_CYCLES
        )
    print({"backlog": backlog, "opportunities": opportunities})


def test_oldest_decision_debt_is_not_blocked_by_impossible_statistics_reserve(
    database, monkeypatch
):
    """Production Nov13: 300k + 420k cannot fit the 718k usable run budget."""
    calls = []
    install_noop_phases(monkeypatch, calls, debt_remaining=False)
    monkeypatch.setattr(
        scheduler,
        "acquire_process_statistics",
        lambda *a, **k: {"status": "NO_DUE_STATISTICS", "continuation_required": False},
    )
    with psycopg.connect(database, autocommit=True) as connection:
        previous = previous_run(connection, ["decision", "statistics", "features"])
        seed_service_debt(connection, previous, "decision", 0)
        seed_service_debt(connection, previous, "statistics", 1)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        result = run(connection)
    assert "decision" in calls
    assert "decision" not in result.get("deferred", {})
    assert result["application_bytes"] <= 750_000


def test_expired_statistics_phase_records_unvisited_feature_obligation(database, monkeypatch):
    """A top-level checkpoint yield must not leave later phases invisible to fairness."""
    from types import SimpleNamespace

    from test_scheduler_runtime_admission_database import Clock, Transport

    clock = Clock()
    calls = []
    install_noop_phases(monkeypatch, calls, debt_remaining=False)

    def statistics(connection, *args, **kwargs):
        kwargs["transport"].send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
        clock.value = 44
        raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")

    monkeypatch.setattr(scheduler, "acquire_process_statistics", statistics)
    with psycopg.connect(database, autocommit=True) as connection:
        previous_run(connection, ["statistics", "features", "decision"])
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        result = scheduler.run_football_scheduler(
            connection, {"ELEVENVECTOR_CODE_COMMIT": COMMIT}, clock=clock, transport=Transport()
        )
    owed = {row["phase"] for row in result["fairness"]["owed_after"]}
    assert {"features", "decision"} <= owed
    assert result["application_bytes"] <= 750_000

    # Restart with the persisted debts: the expensive bounded statistics attempt
    # moves behind unvisited work, so feature and decision service cannot vanish.
    for _ in range(2):
        clock.value = 0
        with psycopg.connect(
            database, autocommit=True, cursor_factory=SchedulerCursor
        ) as connection:
            resumed = scheduler.run_football_scheduler(
                connection, {"ELEVENVECTOR_CODE_COMMIT": COMMIT}, clock=clock, transport=Transport()
            )
        assert resumed["state"] != "FAILED", resumed
        assert resumed["application_bytes"] <= 750_000
        assert len(resumed["provider_calls"]) <= 4
    assert {"features", "decision"} <= set(calls)
