"""M13.106 bounded automatic decision materialization on PostgreSQL 17."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from test_football_scheduler_database import seed
from test_shadow_database import persist_market_snapshot

from elevenvector_quantitative import football_scheduler as scheduler
from elevenvector_quantitative.competition_universe import sync_registry
from elevenvector_quantitative.decision import (
    BAQ_COMPONENT_KEYS,
    BAQ_COMPONENT_SCHEMA_VERSION,
    BAQ_POLICY_VERSION,
    ReasonCode,
    reconcile_baq,
)
from elevenvector_quantitative.scheduler_budget import SchedulerCursor, start_budget

pytestmark = pytest.mark.database
ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db/migrations/0031_m13_106_decision_materialization_phase.sql"
COMMIT = "a" * 40


def migration_module():
    path = ROOT / "tools/db/migrate.py"
    spec = importlib.util.spec_from_file_location("m13106_migrate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def disposable_database(prefix: str):
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("disposable PostgreSQL required")
    options = conninfo_to_dict(url)
    assert options.get("host") in ("localhost", "127.0.0.1")
    name = prefix + uuid4().hex
    with psycopg.connect(url, autocommit=True) as admin:
        assert int(admin.execute("SHOW server_version_num").fetchone()[0]) // 10000 == 17
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        target = make_conninfo(url, dbname=name)
        try:
            yield target
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture()
def database():
    with disposable_database("m13106_") as target:
        migration_module().apply_migrations(target)
        yield target


def seed_fixture(connection, *, kickoff: datetime):
    suffix = uuid4().hex
    competition = connection.execute(
        """INSERT INTO competitions(canonical_name,association_code,competition_type,
                                     coverage_status)
           VALUES (%s,'GB','DOMESTIC_LEAGUE','ACTIVE') RETURNING id""",
        (f"M13.106 League {suffix}",),
    ).fetchone()[0]
    season = connection.execute(
        "INSERT INTO competition_seasons(competition_id,season_label) VALUES (%s,'2026-27') "
        "RETURNING id",
        (competition,),
    ).fetchone()[0]
    home = connection.execute(
        "INSERT INTO teams(canonical_name,team_class) VALUES (%s,'SENIOR_MEN') RETURNING id",
        (f"M13.106 Home {suffix}",),
    ).fetchone()[0]
    away = connection.execute(
        "INSERT INTO teams(canonical_name,team_class) VALUES (%s,'SENIOR_MEN') RETURNING id",
        (f"M13.106 Away {suffix}",),
    ).fetchone()[0]
    return connection.execute(
        """INSERT INTO fixtures(competition_season_id,home_team_id,away_team_id,kickoff_at)
           VALUES (%s,%s,%s,%s) RETURNING id""",
        (season, home, away, kickoff),
    ).fetchone()[0]


def run_decision_unit(connection, as_of):
    start_budget(connection, time.monotonic() + 30)
    connection.football_budget["phase"] = "decision"
    result = scheduler.materialize_decisions(connection, as_of)
    return result, connection.football_budget["bytes"]


def test_migration_extends_allowlist_preserves_rows_rolls_back_and_repeats():
    with disposable_database("m13106_migration_") as target:
        migrate = migration_module()
        with psycopg.connect(target, autocommit=True) as connection:
            connection.execute(migrate.MIGRATION_TABLE_SQL)
            for path in migrate.migration_files():
                if path == MIGRATION:
                    break
                connection.execute(path.read_text())
                connection.execute(
                    "INSERT INTO schema_migrations(version,checksum) VALUES (%s,%s)",
                    (path.name, migrate.checksum(path)),
                )
            origin = connection.execute(
                """INSERT INTO football_scheduler_runs
                   (id,trigger_source,code_commit,policy_version,state,phase)
                   VALUES (%s,'QSTASH_SCHEDULE_CLAIMED',%s,%s,'PARTIAL','far') RETURNING id""",
                (uuid4(), COMMIT, scheduler.POLICY_VERSION),
            ).fetchone()[0]
            connection.execute(
                """INSERT INTO football_scheduler_phase_service_debts
                   (scheduler_key,phase,defer_reason,originating_run_id,wait_cycles)
                   VALUES (%s,'far','APPLICATION_BUDGET_CONTINUATION',%s,4)""",
                (scheduler.SCHEDULER_KEY, origin),
            )
            before = connection.execute(
                "SELECT phase,defer_reason,originating_run_id,wait_cycles "
                "FROM football_scheduler_phase_service_debts"
            ).fetchall()
            with connection.transaction(force_rollback=True):
                connection.execute(MIGRATION.read_text())
                connection.execute(
                    """INSERT INTO football_scheduler_phase_service_debts
                       (scheduler_key,phase,defer_reason,originating_run_id)
                       VALUES (%s,'decision','APPLICATION_BUDGET_CONTINUATION',%s)""",
                    (scheduler.SCHEDULER_KEY, origin),
                )
                with pytest.raises(errors.CheckViolation):
                    connection.execute(
                        """INSERT INTO football_scheduler_phase_service_debts
                           (scheduler_key,phase,defer_reason,originating_run_id)
                           VALUES (%s,'unknown','APPLICATION_BUDGET_CONTINUATION',%s)""",
                        (scheduler.SCHEDULER_KEY, origin),
                    )
            assert (
                connection.execute(
                    "SELECT phase,defer_reason,originating_run_id,wait_cycles "
                    "FROM football_scheduler_phase_service_debts"
                ).fetchall()
                == before
            )
            with pytest.raises(errors.CheckViolation):
                connection.execute(
                    """INSERT INTO football_scheduler_phase_service_debts
                       (scheduler_key,phase,defer_reason,originating_run_id)
                       VALUES (%s,'decision','APPLICATION_BUDGET_CONTINUATION',%s)""",
                    (scheduler.SCHEDULER_KEY, origin),
                )
        migrate.apply_migrations(target)
        migrate.apply_migrations(target)
        with psycopg.connect(target, autocommit=True) as connection:
            assert (
                connection.execute(
                    "SELECT phase,defer_reason,originating_run_id,wait_cycles "
                    "FROM football_scheduler_phase_service_debts"
                ).fetchall()
                == before
            )
            assert connection.execute(
                "SELECT checksum FROM schema_migrations WHERE version=%s", (MIGRATION.name,)
            ).fetchone() == (hashlib.sha256(MIGRATION.read_bytes()).hexdigest(),)


def test_empty_horizon_is_bounded_noop_without_daily_run_or_provider_call(database):
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        provider_before = connection.execute("SELECT count(*) FROM provider_requests").fetchone()[0]
        result, application_bytes = run_decision_unit(connection, datetime.now(UTC))
        assert result == {
            "status": "NO_ELIGIBLE_FIXTURES",
            "eligible_fixtures": 0,
            "fixtures_attempted": 0,
            "decisions_evaluated": 0,
            "snapshots_inserted": 0,
            "snapshot_noops": 0,
            "component_aware_inserts": 0,
            "continuation_required": False,
            "provider_calls": 0,
            "max_fixtures": 16,
            "max_snapshots": 112,
        }
        assert connection.execute("SELECT count(*) FROM daily_decision_runs").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM decision_snapshots").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM provider_requests").fetchone()[0] == (
            provider_before
        )
        assert application_bytes <= scheduler.PHASE_ESTIMATES["decision"]
        print({"case": "empty_horizon", "application_bytes": application_bytes})


def test_missing_evidence_fixture_inserts_components_and_daily_repeat_is_noop(database):
    now = datetime(2026, 10, 10, 12, tzinfo=UTC)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        fixture = seed_fixture(connection, kickoff=now + timedelta(days=3))
        first, application_bytes = run_decision_unit(connection, now)
        assert first["fixtures_attempted"] == 1
        assert first["decisions_evaluated"] == first["snapshots_inserted"] == 3
        assert first["component_aware_inserts"] == 3
        rows = connection.execute(
            """SELECT state,baq_component_status,baq_policy_version,
                      baq_component_schema_version,baq_components
                 FROM decision_snapshots WHERE fixture_id=%s ORDER BY outcome""",
            (fixture,),
        ).fetchall()
        assert len(rows) == 3
        assert all(row[0] == "PASS_DATA" for row in rows)
        assert all(
            row[1:4] == ("COMPONENT_AWARE", BAQ_POLICY_VERSION, BAQ_COMPONENT_SCHEMA_VERSION)
            for row in rows
        )
        assert all(set(row[4]) == set(BAQ_COMPONENT_KEYS) for row in rows)
        daily_runs = connection.execute("SELECT count(*) FROM daily_decision_runs").fetchone()[0]
        repeat, repeat_bytes = run_decision_unit(connection, now + timedelta(hours=1))
        assert repeat["status"] == "NO_ELIGIBLE_FIXTURES"
        assert repeat["snapshots_inserted"] == 0
        assert connection.execute(
            "SELECT count(*) FROM decision_snapshots WHERE fixture_id=%s", (fixture,)
        ).fetchone() == (3,)
        assert (
            connection.execute("SELECT count(*) FROM daily_decision_runs").fetchone()[0]
            == daily_runs
        )
        assert max(application_bytes, repeat_bytes) <= scheduler.PHASE_ESTIMATES["decision"]
        print(
            {
                "case": "missing_evidence",
                "application_bytes": application_bytes,
                "repeat_bytes": repeat_bytes,
            }
        )


@pytest.mark.parametrize(
    "now",
    [
        datetime(2026, 10, 10, 23, 59, 58, tzinfo=UTC),
        datetime(2026, 1, 15, 23, 59, 58, tzinfo=UTC),
    ],
)
def test_decision_retry_uses_utc_day_and_preserves_prior_snapshots(database, now):
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        fixture = seed_fixture(connection, kickoff=now + timedelta(days=3))
        first, _ = run_decision_unit(connection, now)
        assert first["snapshots_inserted"] == 3
        original = connection.execute(
            "SELECT id,decided_at,content_hash,state,baq_components FROM decision_snapshots "
            "WHERE fixture_id=%s ORDER BY id LIMIT 3",
            (fixture,),
        ).fetchall()
        before_midnight, _ = run_decision_unit(connection, now + timedelta(seconds=1))
        assert before_midnight["status"] == "NO_ELIGIBLE_FIXTURES"
        assert before_midnight["snapshots_inserted"] == 0
        after_midnight, _ = run_decision_unit(connection, now + timedelta(seconds=2))
        assert after_midnight["fixtures_attempted"] == 1
        assert after_midnight["snapshots_inserted"] == 3
        assert (
            connection.execute(
                "SELECT id,decided_at,content_hash,state,baq_components FROM decision_snapshots "
                "WHERE id=ANY(%s) ORDER BY id LIMIT 3",
                ([row[0] for row in original],),
            ).fetchall()
            == original
        )
        assert connection.execute(
            "SELECT count(*) FROM decision_snapshots WHERE fixture_id=%s",
            (fixture,),
        ).fetchone() == (6,)
        next_day_repeat, _ = run_decision_unit(connection, now + timedelta(hours=1))
        assert next_day_repeat["status"] == "NO_ELIGIBLE_FIXTURES"
        assert next_day_repeat["snapshots_inserted"] == 0


def test_full_evidence_scheduler_path_persists_coherent_components(database, monkeypatch):
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        sync_registry(connection)
        fixture, future, _ = seed(connection, monkeypatch)
        connection.execute(
            """UPDATE competitions SET coverage_status='ACTIVE'
               WHERE id=(SELECT season.competition_id FROM fixtures fixture
                         JOIN competition_seasons season
                           ON season.id=fixture.competition_season_id
                         WHERE fixture.id=%s)""",
            (fixture,),
        )
        market_observed_at = datetime.now(UTC) - timedelta(minutes=1)
        persist_market_snapshot(
            connection,
            fixture_id=fixture,
            observed_at=market_observed_at,
        )
        prediction_at = datetime.now(UTC)
        feature_result = scheduler.materialize(
            connection, prediction_at, COMMIT, time.monotonic() + 30
        )
        assert any(
            item["fixture_id"] == str(fixture) and item["prediction_id"] for item in feature_result
        ), {"fixture": future, "result": feature_result}
        result, application_bytes = run_decision_unit(
            connection, prediction_at + timedelta(seconds=1)
        )
        assert result["snapshots_inserted"] == 3
        rows = connection.execute(
            """SELECT prediction_snapshot_id,market_intelligence_snapshot_id,
                      baq,baq_weighted_score,baq_component_status,
                      baq_policy_version,baq_component_schema_version,baq_components,
                      baq_reason_codes,baq_cap_reason_codes
                 FROM decision_snapshots WHERE fixture_id=%s ORDER BY outcome""",
            (fixture,),
        ).fetchall()
        assert len(rows) == 3
        assert all(row[0] is not None for row in rows)
        intelligence = connection.execute(
            """SELECT count(*),count(DISTINCT prediction_snapshot_id),
                      count(DISTINCT market_snapshot_id)
                 FROM market_intelligence_snapshots WHERE fixture_id=%s""",
            (fixture,),
        ).fetchone()
        assert intelligence == (3, 1, 1)
        assert all(float(row[2]) <= float(row[3]) for row in rows)
        assert all(
            row[4:7] == ("COMPONENT_AWARE", BAQ_POLICY_VERSION, BAQ_COMPONENT_SCHEMA_VERSION)
            for row in rows
        )
        assert all(set(row[7]) == set(BAQ_COMPONENT_KEYS) for row in rows)
        for row in rows:
            weighted, score, cap_reasons = reconcile_baq(
                row[7], tuple(ReasonCode(value) for value in row[8])
            )
            assert float(row[3]) == weighted
            assert float(row[2]) == score
            assert row[9] == [reason.value for reason in cap_reasons]
        assert result["provider_calls"] == 0
        assert application_bytes <= scheduler.PHASE_ESTIMATES["decision"]
        print({"case": "full_evidence", "application_bytes": application_bytes})


def test_multi_fixture_progress_survives_connection_restart(database):
    now = datetime.now(UTC).replace(microsecond=0)
    with psycopg.connect(database, autocommit=True) as connection:
        fixtures = [
            seed_fixture(connection, kickoff=now + timedelta(days=2, minutes=index))
            for index in range(17)
        ]
    results = []
    measured_bytes = []
    for _ in range(3):
        with psycopg.connect(
            database, autocommit=True, cursor_factory=SchedulerCursor
        ) as connection:
            result, application_bytes = run_decision_unit(connection, now)
            results.append(result)
            measured_bytes.append(application_bytes)
    assert [item["fixtures_attempted"] for item in results] == [16, 1, 0]
    assert [item["continuation_required"] for item in results] == [True, False, False]
    assert max(measured_bytes) <= scheduler.PHASE_ESTIMATES["decision"]
    print({"case": "sixteen_fixture_batch", "application_bytes": measured_bytes})
    with psycopg.connect(database, autocommit=True) as connection:
        assert connection.execute(
            "SELECT count(*),count(DISTINCT fixture_id) FROM decision_snapshots "
            "WHERE fixture_id=ANY(%s)",
            (fixtures,),
        ).fetchone() == (51, 17)


def test_never_serviced_decision_precedes_previous_day_refresh(database):
    now = datetime.now(UTC).replace(microsecond=0)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        earlier = seed_fixture(connection, kickoff=now + timedelta(days=2))
        run_decision_unit(connection, now - timedelta(days=1))
        later = seed_fixture(connection, kickoff=now + timedelta(days=3))
        from elevenvector_quantitative.shadow import ShadowService

        result = ShadowService(connection).materialize_product_evidence(
            as_of=now, fixture_limit=1, exclude_decided_on=now.date()
        )
        assert result["fixture_universe"] == 1
        assert connection.execute(
            "SELECT count(*) FROM decision_snapshots WHERE fixture_id=%s", (later,)
        ).fetchone() == (3,)
        assert connection.execute(
            "SELECT count(*) FROM decision_snapshots WHERE fixture_id=%s", (earlier,)
        ).fetchone() == (3,)


def test_budget_and_runtime_refuse_before_decision_transaction(database, monkeypatch):
    now = datetime.now(UTC).replace(microsecond=0)
    with psycopg.connect(database, autocommit=True) as connection:
        fixture = seed_fixture(connection, kickoff=now + timedelta(days=2))

    entered = []
    original = scheduler.materialize_decisions

    def tracked(connection, as_of):
        entered.append(True)
        return original(connection, as_of)

    monkeypatch.setattr(scheduler, "materialize_decisions", tracked)
    monkeypatch.setattr(
        scheduler, "service_retained_debt", lambda *a: {"state": "NO_WORK", "remaining_pages": 0}
    )
    monkeypatch.setattr(scheduler, "discover", lambda *a, **kw: {"state": "FRESH", "pages": 0})
    monkeypatch.setattr(scheduler, "materialize", lambda *a: [])
    monkeypatch.setattr(scheduler, "refresh_results", lambda *a, **kw: {"status": "NO_WORK"})

    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        original_preflight = scheduler.preflight

        def refuse_decision(current, estimate):
            if current.football_budget["phase"] == "decision":
                raise scheduler.SchedulerYield("APPLICATION_BUDGET_CONTINUATION")
            return original_preflight(current, estimate)

        monkeypatch.setattr(scheduler, "preflight", refuse_decision)
        result = scheduler.run_football_scheduler(connection, {"ELEVENVECTOR_CODE_COMMIT": COMMIT})
        assert result["deferred"]["decision"] == "APPLICATION_BUDGET_CONTINUATION"
        assert entered == []
        assert connection.execute(
            "SELECT count(*) FROM decision_snapshots WHERE fixture_id=%s", (fixture,)
        ).fetchone() == (0,)

    monkeypatch.setattr(scheduler, "preflight", original_preflight)
    original_runtime = scheduler.runtime_preflight
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:

        def refuse_runtime(current, required):
            if current.football_budget["phase"] == "decision":
                raise scheduler.SchedulerYield("RUNTIME_BUDGET_CONTINUATION")
            return original_runtime(current, required)

        monkeypatch.setattr(scheduler, "runtime_preflight", refuse_runtime)
        result = scheduler.run_football_scheduler(connection, {"ELEVENVECTOR_CODE_COMMIT": COMMIT})
        assert result["deferred"]["decision"] == "RUNTIME_BUDGET_CONTINUATION"
        assert entered == []
        assert connection.execute(
            "SELECT count(*) FROM decision_snapshots WHERE fixture_id=%s", (fixture,)
        ).fetchone() == (0,)
