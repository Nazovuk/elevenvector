"""M13.83 QStash trigger-source schema and provider-free HTTP qualification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import importlib.util
import json
import os
import threading
import urllib.request
from contextlib import contextmanager
from http.server import HTTPServer
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from elevenvector_quantitative import football_http
from elevenvector_quantitative import football_scheduler as scheduler

pytestmark = pytest.mark.database
ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db/migrations/0027_m13_83_qstash_schedule_trigger_source.sql"
PREVIOUS_SOURCES = (
    "MANUAL_CANONICAL",
    "VERCEL_CRON_CLAIMED",
    "GITHUB_SCHEDULE_CLAIMED",
    "PUBLIC_GITHUB_SCHEDULE_CLAIMED",
)
QSTASH_SOURCE = "QSTASH_SCHEDULE_CLAIMED"
COMMIT = "a" * 40
CURRENT_KEY = "current-disposable-test-key"
NEXT_KEY = "next-disposable-test-key"
SUBJECT = "https://qualification.test/api/cron/football"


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


def apply_before_m13_83(connection):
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


def signature(body: bytes) -> str:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256"}).encode()).decode().rstrip("=")
    claims = {
        "iss": "Upstash",
        "sub": SUBJECT,
        "nbf": 0,
        "exp": 2_000_000_000,
        "jti": "qstash-disposable-http",
        "body": base64.urlsafe_b64encode(hashlib.sha256(body).digest()).decode(),
    }
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    signed = f"{header}.{payload}"
    value = (
        base64.urlsafe_b64encode(
            hmac.new(CURRENT_KEY.encode(), signed.encode(), hashlib.sha256).digest()
        )
        .decode()
        .rstrip("=")
    )
    return f"{signed}.{value}"


def test_exact_failure_migration_rollback_and_closed_allowlist():
    with disposable_database("m1383_constraint_") as target:
        with psycopg.connect(target, autocommit=True) as connection:
            apply_before_m13_83(connection)
            with pytest.raises(psycopg.errors.CheckViolation):
                insert_run(connection, QSTASH_SOURCE)

            with connection.transaction(force_rollback=True):
                connection.execute(MIGRATION.read_text())
                insert_run(connection, QSTASH_SOURCE)
                assert connection.execute(
                    "SELECT count(*) FROM football_scheduler_runs WHERE trigger_source=%s",
                    (QSTASH_SOURCE,),
                ).fetchone() == (1,)

            with pytest.raises(psycopg.errors.CheckViolation):
                insert_run(connection, QSTASH_SOURCE)

            before = connection.execute("SELECT count(*) FROM football_scheduler_runs").fetchone()
            connection.execute(MIGRATION.read_text())
            assert (
                connection.execute("SELECT count(*) FROM football_scheduler_runs").fetchone()
                == before
            )
            for source in (*PREVIOUS_SOURCES, QSTASH_SOURCE):
                insert_run(connection, source)
            for invalid in ("", "QSTASH_SCHEDULE", "UNKNOWN_TRIGGER"):
                with pytest.raises(psycopg.errors.CheckViolation):
                    insert_run(connection, invalid)


def test_migration_runner_records_checksum_and_repeats_idempotently():
    module_path = ROOT / "tools/db/migrate.py"
    spec = importlib.util.spec_from_file_location("m1383_migrate", module_path)
    migrate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migrate)

    with disposable_database("m1383_runner_") as target:
        migrate.apply_migrations(target)
        migrate.apply_migrations(target)
        with psycopg.connect(target, autocommit=True) as connection:
            row = connection.execute(
                "SELECT checksum FROM schema_migrations WHERE version=%s", (MIGRATION.name,)
            ).fetchone()
            assert row == (hashlib.sha256(MIGRATION.read_bytes()).hexdigest(),)
            assert connection.execute(
                "SELECT count(*) FROM schema_migrations WHERE version=%s", (MIGRATION.name,)
            ).fetchone() == (1,)


def test_signed_http_path_persists_qstash_source_provider_free(monkeypatch):
    with disposable_database("m1383_http_") as target:
        module_path = ROOT / "tools/db/migrate.py"
        spec = importlib.util.spec_from_file_location("m1383_http_migrate", module_path)
        migrate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migrate)
        migrate.apply_migrations(target)

        monkeypatch.delenv("CRON_SECRET", raising=False)
        monkeypatch.setenv("DATABASE_URL_UNPOOLED", target)
        monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", COMMIT)
        monkeypatch.setenv("QSTASH_SCHEDULER_URL", SUBJECT)
        monkeypatch.setenv("QSTASH_CURRENT_SIGNING_KEY", CURRENT_KEY)
        monkeypatch.setenv("QSTASH_NEXT_SIGNING_KEY", NEXT_KEY)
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
            lambda connection, environment, now, network, *, far: {"state": "FRESH", "pages": 0},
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

        server = HTTPServer(("127.0.0.1", 0), football_http.handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        body = b"{}"
        try:
            request = urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}/api/cron/football",
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Upstash-Signature": signature(body),
                    "Upstash-Message-Id": "msg_qstash_disposable",
                    "X-Football-Trigger": "qstash-schedule",
                    "X-Football-Expected-SHA": COMMIT,
                },
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                assert response.status == 200
                payload = json.loads(response.read())
            assert payload["state"] == "COMPLETE"
            assert payload["code_commit"] == COMMIT
            assert payload["provider_calls"] == []
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        with psycopg.connect(target, autocommit=True) as connection:
            assert (
                connection.execute(
                    """SELECT trigger_source,state,request_id
                   FROM football_scheduler_runs WHERE request_id=%s""",
                    ("msg_qstash_disposable",),
                ).fetchone()
                is None
            )
            assert connection.execute(
                """SELECT trigger_source,state,request_id
                   FROM football_scheduler_runs WHERE request_id=%s""",
                ("qstash-disposable-http",),
            ).fetchone() == (QSTASH_SOURCE, "COMPLETE", "qstash-disposable-http")
