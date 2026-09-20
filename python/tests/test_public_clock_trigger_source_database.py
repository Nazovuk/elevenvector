"""M13.75 public-clock trigger-source schema compatibility."""

from __future__ import annotations

import hashlib
import io
import json
import os
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from elevenvector_quantitative import football_http
from elevenvector_quantitative import football_scheduler as scheduler

pytestmark = pytest.mark.database
ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db/migrations/0026_m13_75_public_clock_trigger_source.sql"
PREVIOUS_SOURCES = (
    "MANUAL_CANONICAL",
    "VERCEL_CRON_CLAIMED",
    "GITHUB_SCHEDULE_CLAIMED",
)
PUBLIC_SOURCE = "PUBLIC_GITHUB_SCHEDULE_CLAIMED"
COMMIT = "a" * 40


@contextmanager
def disposable_database(prefix: str):
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("disposable PostgreSQL required")
    options = conninfo_to_dict(url)
    assert options.get("host") in ("localhost", "127.0.0.1")
    name = prefix + uuid4().hex
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        target = make_conninfo(url, dbname=name)
        try:
            yield target
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def apply_before_m13_75(connection):
    for path in sorted((ROOT / "db/migrations").glob("*.sql")):
        if path == MIGRATION:
            break
        connection.execute(path.read_text())


def insert_run(connection, source: str | None):
    connection.execute(
        """INSERT INTO football_scheduler_runs
           (id,trigger_source,code_commit,policy_version,state,phase)
           VALUES (%s,%s,%s,'test-policy','COMPLETE','done')""",
        (uuid4(), source, COMMIT),
    )


def test_exact_failure_migration_rollback_and_closed_allowlist():
    with disposable_database("m1375_constraint_") as target:
        with psycopg.connect(target, autocommit=True) as connection:
            apply_before_m13_75(connection)

            with pytest.raises(psycopg.errors.CheckViolation):
                insert_run(connection, PUBLIC_SOURCE)

            with connection.transaction(force_rollback=True):
                connection.execute(MIGRATION.read_text())
                insert_run(connection, PUBLIC_SOURCE)
                assert connection.execute(
                    "SELECT count(*) FROM football_scheduler_runs WHERE trigger_source=%s",
                    (PUBLIC_SOURCE,),
                ).fetchone() == (1,)

            with pytest.raises(psycopg.errors.CheckViolation):
                insert_run(connection, PUBLIC_SOURCE)

            before = connection.execute("SELECT count(*) FROM football_scheduler_runs").fetchone()
            connection.execute(MIGRATION.read_text())
            assert (
                connection.execute("SELECT count(*) FROM football_scheduler_runs").fetchone()
                == before
            )

            for source in (*PREVIOUS_SOURCES, PUBLIC_SOURCE):
                insert_run(connection, source)
            for invalid in ("", "PUBLIC_GITHUB_SCHEDULE", "UNKNOWN_TRIGGER"):
                with pytest.raises(psycopg.errors.CheckViolation):
                    insert_run(connection, invalid)
            with pytest.raises(psycopg.errors.NotNullViolation):
                insert_run(connection, None)

            definition = connection.execute(
                """SELECT pg_get_constraintdef(oid)
                   FROM pg_constraint
                   WHERE conrelid='football_scheduler_runs'::regclass
                     AND conname='football_scheduler_runs_trigger_source_check'"""
            ).fetchone()[0]
            assert all(source in definition for source in (*PREVIOUS_SOURCES, PUBLIC_SOURCE))
            assert "UNKNOWN_TRIGGER" not in definition


def test_migration_runner_records_checksum_and_repeats_idempotently():
    import importlib.util

    module_path = ROOT / "tools/db/migrate.py"
    spec = importlib.util.spec_from_file_location("m1375_migrate", module_path)
    migrate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migrate)

    with disposable_database("m1375_runner_") as target:
        migrate.apply_migrations(target)
        migrate.apply_migrations(target)
        with psycopg.connect(target, autocommit=True) as connection:
            row = connection.execute(
                "SELECT checksum FROM schema_migrations WHERE version=%s",
                (MIGRATION.name,),
            ).fetchone()
            assert row == (hashlib.sha256(MIGRATION.read_bytes()).hexdigest(),)
            assert connection.execute(
                "SELECT count(*) FROM schema_migrations WHERE version=%s",
                (MIGRATION.name,),
            ).fetchone() == (1,)


def test_public_http_path_persists_source_and_continues_provider_free(monkeypatch):
    with disposable_database("m1375_http_") as target:
        import importlib.util

        module_path = ROOT / "tools/db/migrate.py"
        spec = importlib.util.spec_from_file_location("m1375_http_migrate", module_path)
        migrate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migrate)
        migrate.apply_migrations(target)

        monkeypatch.setenv("CRON_SECRET", "test-only-secret")
        monkeypatch.setenv("DATABASE_URL_UNPOOLED", target)
        monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", COMMIT)
        monkeypatch.delenv("HIGHLIGHTLY_API_KEY", raising=False)
        monkeypatch.setattr(
            scheduler,
            "service_retained_debt",
            lambda connection, phases, owed: {
                "state": "NO_WORK",
                "rows_processed": 0,
                "remaining_pages": 0,
            },
        )
        monkeypatch.setattr(
            scheduler,
            "discover",
            lambda connection, environment, now, network, *, far: {
                "state": "FRESH",
                "pages": 0,
            },
        )
        monkeypatch.setattr(scheduler, "materialize", lambda *args: [])
        monkeypatch.setattr(
            scheduler,
            "materialize_decisions",
            lambda *args: {"status": "NO_ELIGIBLE_FIXTURES", "continuation_required": False},
        )
        monkeypatch.setattr(
            scheduler,
            "refresh_results",
            lambda *args, **kwargs: {"status": "BOUNDED_RUN_COMPLETE", "new_results": 0},
        )

        instance = object.__new__(football_http.handler)
        instance.headers = {
            "Authorization": "Bearer test-only-secret",
            "X-Football-Trigger": "github-public-schedule",
            "X-Football-Expected-SHA": COMMIT,
            "X-Football-Run-Id": "public-clock-disposable",
        }
        instance.wfile = io.BytesIO()
        instance.send_response = Mock()
        instance.send_header = Mock()
        instance.end_headers = Mock()
        instance.do_GET()

        instance.send_response.assert_called_once_with(200)
        payload = json.loads(instance.wfile.getvalue())
        assert payload["state"] == "COMPLETE"
        assert payload["code_commit"] == COMMIT
        assert payload["provider_calls"] == []
        with psycopg.connect(target, autocommit=True) as connection:
            assert connection.execute(
                """SELECT trigger_source,state,request_id
                   FROM football_scheduler_runs WHERE request_id=%s""",
                ("public-clock-disposable",),
            ).fetchone() == (PUBLIC_SOURCE, "COMPLETE", "public-clock-disposable")
