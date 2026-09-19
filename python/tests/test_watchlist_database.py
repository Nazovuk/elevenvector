"""M13.98 disposable PostgreSQL watchlist qualification."""

from __future__ import annotations

import hashlib
import importlib.util
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

pytestmark = pytest.mark.database
ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db/migrations/0029_m13_98_personal_watchlist.sql"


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


def migration_module():
    path = ROOT / "tools/db/migrate.py"
    spec = importlib.util.spec_from_file_location("m1398_migrate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def seed(connection: psycopg.Connection):
    owner = uuid4()
    connection.execute(
        "INSERT INTO product_owners(id,auth_provider,auth_subject) VALUES (%s,'github','12345')",
        (owner,),
    )
    competition = connection.execute(
        """INSERT INTO competitions(canonical_name,competition_type)
           VALUES ('Watchlist League','DOMESTIC_LEAGUE') RETURNING id"""
    ).fetchone()[0]
    season = connection.execute(
        """INSERT INTO competition_seasons(competition_id,season_label)
           VALUES (%s,'2026-27') RETURNING id""",
        (competition,),
    ).fetchone()[0]
    home = connection.execute(
        """INSERT INTO teams(canonical_name,team_class)
           VALUES ('Watch Home','SENIOR_MEN') RETURNING id"""
    ).fetchone()[0]
    away = connection.execute(
        """INSERT INTO teams(canonical_name,team_class)
           VALUES ('Watch Away','SENIOR_MEN') RETURNING id"""
    ).fetchone()[0]
    fixture = connection.execute(
        """INSERT INTO fixtures(competition_season_id,home_team_id,away_team_id,kickoff_at)
           VALUES (%s,%s,%s,'2026-09-25T19:00:00Z') RETURNING id""",
        (season, home, away),
    ).fetchone()[0]
    return owner, fixture


def test_full_chain_repeat_schema_foreign_keys_and_rollback():
    with disposable_database("m1398_schema_") as target:
        migrate = migration_module()
        migrate.apply_migrations(target)
        migrate.apply_migrations(target)
        with psycopg.connect(target, autocommit=True) as connection:
            owner, fixture = seed(connection)
            connection.execute(
                "INSERT INTO personal_watchlist(owner_id,fixture_id) VALUES (%s,%s)",
                (owner, fixture),
            )
            constraints = dict(
                connection.execute(
                    """SELECT conname, pg_get_constraintdef(oid)
                       FROM pg_constraint WHERE conrelid='personal_watchlist'::regclass"""
                ).fetchall()
            )
            definition = " ".join(constraints.values())
            assert "PRIMARY KEY (owner_id, fixture_id)" in definition
            assert definition.count("ON DELETE RESTRICT") == 2
            indexes = connection.execute(
                "SELECT indexdef FROM pg_indexes WHERE tablename='personal_watchlist'"
            ).fetchall()
            assert any("created_at DESC, fixture_id DESC" in row[0] for row in indexes)
            with pytest.raises(psycopg.errors.ForeignKeyViolation):
                connection.execute("DELETE FROM product_owners WHERE id=%s", (owner,))
            with pytest.raises(psycopg.errors.ForeignKeyViolation):
                connection.execute("DELETE FROM fixtures WHERE id=%s", (fixture,))
            with connection.transaction(force_rollback=True):
                connection.execute(
                    "DELETE FROM personal_watchlist WHERE owner_id=%s AND fixture_id=%s",
                    (owner, fixture),
                )
                assert connection.execute("SELECT count(*) FROM personal_watchlist").fetchone() == (
                    0,
                )
            assert connection.execute("SELECT count(*) FROM personal_watchlist").fetchone() == (1,)
            checksum = connection.execute(
                "SELECT checksum FROM schema_migrations WHERE version=%s", (MIGRATION.name,)
            ).fetchone()
            assert checksum == (hashlib.sha256(MIGRATION.read_bytes()).hexdigest(),)


def test_idempotency_unknown_fixture_remove_safety_and_owner_scope():
    with disposable_database("m1398_idempotency_") as target:
        migration_module().apply_migrations(target)
        with psycopg.connect(target, autocommit=True) as connection:
            owner, fixture = seed(connection)
            statement = """INSERT INTO personal_watchlist(owner_id,fixture_id) VALUES (%s,%s)
                           ON CONFLICT(owner_id,fixture_id) DO NOTHING"""
            connection.execute(statement, (owner, fixture))
            connection.execute(statement, (owner, fixture))
            assert connection.execute("SELECT count(*) FROM personal_watchlist").fetchone() == (1,)
            assert connection.execute(
                "SELECT count(*) FROM personal_watchlist WHERE owner_id=%s", (uuid4(),)
            ).fetchone() == (0,)
            with pytest.raises(psycopg.errors.ForeignKeyViolation):
                connection.execute(statement, (owner, uuid4()))
            connection.execute(
                "DELETE FROM personal_watchlist WHERE owner_id=%s AND fixture_id=%s",
                (owner, fixture),
            )
            connection.execute(
                "DELETE FROM personal_watchlist WHERE owner_id=%s AND fixture_id=%s",
                (owner, fixture),
            )
            assert connection.execute(
                "SELECT count(*) FROM fixtures WHERE id=%s", (fixture,)
            ).fetchone() == (1,)


def test_save_save_save_remove_and_remove_remove_concurrency():
    with disposable_database("m1398_concurrency_") as target:
        migration_module().apply_migrations(target)
        with psycopg.connect(target, autocommit=True) as connection:
            owner, fixture = seed(connection)

        def concurrent(statements: tuple[str, str]) -> None:
            barrier = Barrier(2)

            def execute(statement: str) -> None:
                with psycopg.connect(target, autocommit=True) as connection:
                    barrier.wait()
                    connection.execute(statement, (owner, fixture))

            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(execute, statements))

        save = """INSERT INTO personal_watchlist(owner_id,fixture_id) VALUES (%s,%s)
                  ON CONFLICT(owner_id,fixture_id) DO NOTHING"""
        remove = "DELETE FROM personal_watchlist WHERE owner_id=%s AND fixture_id=%s"
        concurrent((save, save))
        with psycopg.connect(target, autocommit=True) as connection:
            assert connection.execute("SELECT count(*) FROM personal_watchlist").fetchone() == (1,)
        concurrent((save, remove))
        with psycopg.connect(target, autocommit=True) as connection:
            count = connection.execute("SELECT count(*) FROM personal_watchlist").fetchone()[0]
            assert count in (0, 1)
            connection.execute(save, (owner, fixture))
        concurrent((remove, remove))
        with psycopg.connect(target, autocommit=True) as connection:
            assert connection.execute("SELECT count(*) FROM personal_watchlist").fetchone() == (0,)
            assert connection.execute(
                "SELECT count(*) FROM fixtures WHERE id=%s", (fixture,)
            ).fetchone() == (1,)


def test_saved_intent_survives_lifecycle_and_result_changes():
    with disposable_database("m1398_lifecycle_") as target:
        migration_module().apply_migrations(target)
        with psycopg.connect(target, autocommit=True) as connection:
            owner, fixture = seed(connection)
            connection.execute(
                "INSERT INTO personal_watchlist(owner_id,fixture_id) VALUES (%s,%s)",
                (owner, fixture),
            )
            before = connection.execute(
                """SELECT fixture.fixture_status, result.result_finality
                     FROM personal_watchlist watch
                     JOIN fixtures fixture ON fixture.id=watch.fixture_id
                     LEFT JOIN fixture_current_results result ON result.fixture_id=fixture.id
                    WHERE watch.owner_id=%s AND watch.fixture_id=%s""",
                (owner, fixture),
            ).fetchone()
            assert before == ("SCHEDULED", None)
            connection.execute(
                "UPDATE fixtures SET fixture_status='COMPLETED' WHERE id=%s", (fixture,)
            )
            connection.execute(
                """INSERT INTO fixture_results(
                     fixture_id,home_score,away_score,result_finality,provider,provider_fixture_id,
                     observed_at,normalizer_version,content_hash)
                   VALUES (%s,3,2,'FINAL','disposable','m1398-current',CURRENT_TIMESTAMP,
                           'm1398-v1','m1398-current-result')""",
                (fixture,),
            )
            after = connection.execute(
                """SELECT fixture.fixture_status, result.result_finality,
                          result.home_score, result.away_score
                     FROM personal_watchlist watch
                     JOIN fixtures fixture ON fixture.id=watch.fixture_id
                     LEFT JOIN fixture_current_results result ON result.fixture_id=fixture.id
                    WHERE watch.owner_id=%s AND watch.fixture_id=%s""",
                (owner, fixture),
            ).fetchone()
            assert after == ("COMPLETED", "FINAL", 3, 2)
            assert connection.execute(
                "SELECT count(*) FROM personal_watchlist WHERE owner_id=%s AND fixture_id=%s",
                (owner, fixture),
            ).fetchone() == (1,)
