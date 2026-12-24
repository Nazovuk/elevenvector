"""Signed administration against exact retained evidence on disposable PG17 only."""

import json
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
import test_recovery_admin as policy_tests
import test_statistics_recovery_database as replay

from elevenvector_quantitative import acquisition, football_scheduler
from elevenvector_quantitative import recovery_admin as admin
from elevenvector_quantitative import statistics_recovery as recovery
from elevenvector_quantitative.operational_features import operational_engine

pytestmark = pytest.mark.database
signing_owner = policy_tests.signing_owner
verified_test_release = policy_tests.verified_test_release
recovered_database = replay.recovered_database


@pytest.fixture
def administrative_database(recovered_database, monkeypatch):
    c, rows, schema = recovered_database
    assert c.info.host == "127.0.0.1"
    monkeypatch.setattr(admin, "DATABASE", {**admin.DATABASE, "database": c.info.dbname})
    # These are local test metadata, never spoofed on a hosted connection.
    c.execute(
        "SELECT set_config('neon.endpoint_id',%s,false) LIMIT 1", (admin.DATABASE["endpoint_id"],)
    )
    c.execute(
        "SELECT set_config('neon.branch_id',%s,false) LIMIT 1", (admin.DATABASE["branch_id"],)
    )
    c.execute("CREATE TABLE schema_migrations(version text PRIMARY KEY,checksum text NOT NULL)")
    c.execute(
        "INSERT INTO schema_migrations(version,checksum) VALUES(%s,%s)",
        ("0036_m14_6_statistics_recovery.sql", admin.MIGRATION_SHA256),
    )
    c.execute(
        "INSERT INTO football_scheduler_runs(id,trigger_source,code_commit,policy_version,"
        "state,phase,ended_at) VALUES(%s,'QSTASH_SCHEDULE_CLAIMED',%s,'disposable',"
        "'COMPLETE','statistics',clock_timestamp())",
        (uuid4(), policy_tests.TEST_SHA),
    )
    calls = []

    def forbidden(*args, **kwargs):
        calls.append("forbidden")
        pytest.fail("recovery cannot dispatch a provider or scheduler")

    monkeypatch.setattr(acquisition.AcquisitionService, "acquire", forbidden)
    monkeypatch.setattr(acquisition.UrllibTransport, "send", forbidden)
    monkeypatch.setattr(football_scheduler, "run_football_scheduler", forbidden)
    yield c, rows, schema, calls
    assert calls == []


def test_signed_dry_run_then_exact_execution_and_repeat(administrative_database, signing_owner):
    c, rows, _, _ = administrative_database
    authorization = signing_owner()
    original = c.execute(
        "SELECT id,state,detail FROM process_statistics_attempts ORDER BY id LIMIT 7"
    ).fetchall()
    boundary = c.execute(
        "SELECT activated_at FROM process_statistics_activation LIMIT 1"
    ).fetchone()
    # A real immutable feature snapshot exists BEFORE recovery, at an earlier cutoff.
    r, target, cutoff = rows[0], uuid4(), datetime.now(UTC)
    season = c.execute(
        "SELECT competition_season_id FROM fixtures WHERE id=%s LIMIT 1", (r["fixture_id"],)
    ).fetchone()[0]
    c.execute(
        "INSERT INTO fixtures(id,competition_season_id,home_team_id,away_team_id,kickoff_at) "
        "VALUES(%s,%s,%s,%s,%s)",
        (target, season, r["home_team_id"], r["away_team_id"], cutoff + timedelta(days=1)),
    )
    engine = operational_engine(c)
    historical = engine.build_snapshot(fixture_id=target, prediction_timestamp=cutoff)
    engine.persist(historical)

    def snapshots():
        return {
            table: c.execute(f"SELECT id,content_hash FROM {table} ORDER BY id LIMIT 10").fetchall()
            for table in (
                "feature_snapshots",
                "prediction_snapshots",
                "prospective_observations",
                "market_snapshots",
                "decision_snapshots",
            )
        }

    before = snapshots()
    c.execute(
        "CREATE FUNCTION forbid_admin_snapshot_write() RETURNS trigger AS $$ BEGIN "
        "RAISE EXCEPTION 'historical snapshot writes forbidden in recovery'; END; $$ "
        "LANGUAGE plpgsql"
    )
    for table in before:
        c.execute(
            f"CREATE TRIGGER no_admin_writes BEFORE INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION forbid_admin_snapshot_write()"
        )
    planned = admin.administer(c)
    assert planned["mode"] == "DRY_RUN" and planned["expected_statistics_rows"] == 540
    assert planned["inserted_rows"] == 0 and replay.counts(c) == (0, 0, 0)
    assert (
        c.execute("SELECT count(fixture_id) FROM fixture_ingestion_states LIMIT 1").fetchone()[0]
        == 0
    )
    assert snapshots() == before
    # Real scheduler global lock does not block this fixture-transaction mechanism.
    with psycopg.connect(os.environ["ELEVENVECTOR_DATABASE_URL"], autocommit=True) as scheduler:
        scheduler.execute(
            "SELECT pg_advisory_lock(hashtext('elevenvector-football-scheduler')) LIMIT 1"
        )
        result = admin.administer(c, authorization, execute=True)
    assert result["inserted_rows"] == 540 and replay.counts(c) == (540, 7, 540)
    assert (
        c.execute(
            "SELECT count(statistic_id) FROM process_statistics_observations LIMIT 1"
        ).fetchone()[0]
        == 540
    )
    assert (
        c.execute(
            "SELECT id,state,detail FROM process_statistics_attempts ORDER BY id LIMIT 7"
        ).fetchall()
        == original
    )
    assert (
        c.execute("SELECT activated_at FROM process_statistics_activation LIMIT 1").fetchone()
        == boundary
    )
    assert (
        c.execute(
            "SELECT count(fixture_id) FROM process_statistics_work WHERE state='TERMINAL' "
            "AND attempts=1 AND reason='INVALID_SCHEMA' LIMIT 1"
        ).fetchone()[0]
        == 7
    )
    assert snapshots() == before
    assert (
        engine.build_snapshot(fixture_id=target, prediction_timestamp=cutoff).content_hash
        == historical.content_hash
    )
    assert admin.administer(c, authorization, execute=True)["inserted_rows"] == 0
    assert admin.administer(c, authorization)["expected_statistics_rows"] == 0
    assert replay.counts(c) == (540, 7, 540)
    assert snapshots() == before
    assert c.execute("SELECT count(id) FROM provider_requests LIMIT 1").fetchone()[0] == 0


@pytest.mark.parametrize(
    "failure", ["database", "migration", "sha", "terminal", "retained", "attempt_id"]
)
@pytest.mark.parametrize("execute", [False, True])
def test_all_seven_preflight_before_any_writes(
    administrative_database, signing_owner, monkeypatch, failure, execute
):
    c, rows, _, _ = administrative_database
    grant = signing_owner()
    last = admin.execution_manifest()["fixtures"][-1]
    if failure == "database":
        c.execute("SELECT set_config('neon.branch_id','wrong',false) LIMIT 1")
    if failure == "migration":
        c.execute("UPDATE schema_migrations SET checksum='wrong'")
    if failure == "sha":
        c.execute("UPDATE football_scheduler_runs SET code_commit='wrong'")
    if failure == "terminal":
        c.execute(
            "UPDATE process_statistics_work SET reason='wrong' WHERE fixture_id=%s",
            (last["fixture_id"],),
        )
    if failure == "retained":
        old_hash = recovery.response_hash
        monkeypatch.setattr(
            recovery,
            "response_hash",
            lambda body: "wrong" if old_hash(body) == last["response_hash"] else old_hash(body),
        )
    if failure == "attempt_id":
        c.execute(
            "ALTER TABLE process_statistics_attempts DISABLE TRIGGER "
            "process_statistics_attempts_final_immutable"
        )
        c.execute(
            "UPDATE process_statistics_attempts SET id=%s WHERE fixture_id=%s",
            (uuid4(), last["fixture_id"]),
        )
    with pytest.raises(ValueError):
        admin.administer(c, grant if execute else None, execute=execute)
    assert replay.counts(c) == (0, 0, 0)


def test_partial_crash_restart_stays_inside_same_operation(
    administrative_database, signing_owner, monkeypatch
):
    from elevenvector_quantitative.ingestion import HistoricalIngestionService

    c, _, _, _ = administrative_database
    grant = signing_owner()
    original = HistoricalIngestionService._persist_statistics
    calls = []

    def crash(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("disposable crash in second fixture")
        return result

    monkeypatch.setattr(HistoricalIngestionService, "_persist_statistics", crash)
    with pytest.raises(RuntimeError, match="disposable crash"):
        admin.administer(c, grant, execute=True)
    assert replay.counts(c) == (
        80,
        1,
        80,
    )  # First manifest fixture committed; second fully rolled back.
    monkeypatch.setattr(HistoricalIngestionService, "_persist_statistics", original)
    assert admin.administer(c, grant, execute=True)["inserted_rows"] == 460
    assert replay.counts(c) == (540, 7, 540)
    assert admin.administer(c, grant, execute=True)["inserted_rows"] == 0


def test_missing_authorization_and_dry_run_database_enforcement(
    administrative_database, signing_owner, monkeypatch
):
    c, _, _, _ = administrative_database
    with pytest.raises(admin.AuthorizationError):
        admin.administer(c, None, execute=True)
    old = recovery._observations

    def illegal_write(connection, fixture_id):
        assert connection.execute("SHOW transaction_read_only").fetchone() == ("on",)
        connection.execute("INSERT INTO schema_migrations VALUES('forbidden','forbidden')")
        return old(connection, fixture_id)

    monkeypatch.setattr(recovery, "_observations", illegal_write)
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        admin.administer(c, signing_owner())
    assert replay.counts(c) == (0, 0, 0)


def test_hosted_channel_requires_signed_grant_and_exact_database(
    administrative_database, signing_owner
):
    c, _, _, _ = administrative_database
    authorization = signing_owner()
    # Local SQL with simulated libpq TLS metadata tests the hosted branch, no remote socket.
    connection = SimpleNamespace(
        info=SimpleNamespace(
            host=admin.DATABASE["endpoint_id"] + ".eu.aws.neon.tech",
            get_parameters=lambda: {"sslmode": "verify-full"},
        ),
        pgconn=SimpleNamespace(ssl_in_use=True),
        execute=c.execute,
    )
    unit = admin.execution_manifest()["fixtures"][0]
    assert admin.authorize_unit(connection, unit["fixture_id"], authorization) == unit
    with pytest.raises(admin.AuthorizationError):
        admin.authorize_unit(connection, unit["fixture_id"], None)
    assert replay.counts(c) == (0, 0, 0)


def test_private_cli_dry_run_and_execute_on_disposable_database(
    administrative_database, signing_owner, monkeypatch, tmp_path, capsys
):
    from contextlib import contextmanager

    c, _, _, _ = administrative_database
    authorization = signing_owner()
    document, signature = tmp_path / "grant", tmp_path / "grant.sig"
    document.write_bytes(authorization.document)
    signature.write_bytes(authorization.signature)

    @contextmanager
    def local_connect(dsn, **kwargs):
        assert dsn == "disposable-connection-only"
        assert kwargs == {"autocommit": True, "sslmode": "verify-full"}
        yield c

    monkeypatch.setenv("ELEVENVECTOR_RECOVERY_DATABASE_URL", "disposable-connection-only")
    monkeypatch.setattr(admin.psycopg, "connect", local_connect)
    argv = ["--authorization", str(document), "--signature", str(signature)]
    assert admin.main([]) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "DRY_RUN"
    assert replay.counts(c) == (0, 0, 0)
    assert admin.main([*argv, "--execute"]) == 0
    assert json.loads(capsys.readouterr().out)["inserted_rows"] == 540
    assert replay.counts(c) == (540, 7, 540)


def test_dry_run_cannot_report_success_after_runtime_limit(
    administrative_database, signing_owner, monkeypatch
):
    c, _, _, _ = administrative_database
    original = recovery._observations

    def elapsed(connection, fixture_id):
        observations = original(connection, fixture_id)
        monkeypatch.setattr(recovery, "MAX_RUNTIME", 0)
        return observations

    monkeypatch.setattr(recovery, "_observations", elapsed)
    with pytest.raises(ValueError, match="RECOVERY_RUNTIME_BUDGET"):
        admin.administer(c, signing_owner())
    assert replay.counts(c) == (0, 0, 0)


def test_inspection_cannot_write(administrative_database):
    c, rows, _, _ = administrative_database
    from elevenvector_quantitative.db_safety import DatabaseSafetyError

    inspection = admin.ReadOnlyInspection()
    with pytest.raises(DatabaseSafetyError, match="cannot execute"):
        recovery.recover_fixture(c, rows[0]["fixture_id"], authorization=inspection)
    with pytest.raises(admin.AuthorizationError, match="READ_ONLY_REQUIRED"):
        admin.authorize_unit(c, rows[0]["fixture_id"], inspection)
    assert replay.counts(c) == (0, 0, 0)
