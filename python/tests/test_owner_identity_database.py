"""M13.96 disposable PostgreSQL owner-identity qualification."""

from __future__ import annotations

import hashlib
import importlib.util
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

pytestmark = pytest.mark.database
ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db/migrations/0028_m13_96_durable_owner_identity.sql"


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
    module_path = ROOT / "tools/db/migrate.py"
    spec = importlib.util.spec_from_file_location("m1396_migrate", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_full_chain_repeat_constraints_and_owner_isolation():
    with disposable_database("m1396_owner_") as target:
        migrate = migration_module()
        migrate.apply_migrations(target)
        migrate.apply_migrations(target)
        first = uuid4()
        with psycopg.connect(target, autocommit=True) as connection:
            connection.execute(
                """INSERT INTO product_owners(id,auth_provider,auth_subject)
                   VALUES (%s,'github','12345')""",
                (first,),
            )
            assert connection.execute(
                """SELECT id FROM product_owners
                   WHERE auth_provider='github' AND auth_subject='12345' AND is_active
                   LIMIT 1"""
            ).fetchone() == (first,)
            with pytest.raises(psycopg.errors.UniqueViolation):
                connection.execute(
                    """INSERT INTO product_owners(id,auth_provider,auth_subject)
                       VALUES (%s,'github','12345')""",
                    (uuid4(),),
                )
            with pytest.raises(psycopg.errors.UniqueViolation):
                connection.execute(
                    """INSERT INTO product_owners(id,auth_provider,auth_subject)
                       VALUES (%s,'github','67890')""",
                    (uuid4(),),
                )
            for provider, subject in (("google", "12345"), ("github", "owner"), ("github", "0")):
                with pytest.raises(psycopg.errors.CheckViolation):
                    connection.execute(
                        """INSERT INTO product_owners(id,auth_provider,auth_subject)
                           VALUES (%s,%s,%s)""",
                        (uuid4(), provider, subject),
                    )
            connection.execute("UPDATE product_owners SET is_active=FALSE WHERE id=%s", (first,))
            assert (
                connection.execute(
                    """SELECT id FROM product_owners
                       WHERE auth_provider='github' AND auth_subject='12345' AND is_active
                       LIMIT 1"""
                ).fetchone()
                is None
            )
            checksum = connection.execute(
                "SELECT checksum FROM schema_migrations WHERE version=%s", (MIGRATION.name,)
            ).fetchone()
            assert checksum == (hashlib.sha256(MIGRATION.read_bytes()).hexdigest(),)


def test_future_personal_state_restricts_owner_deletion_and_transaction_rolls_back():
    with disposable_database("m1396_fk_") as target:
        migration_module().apply_migrations(target)
        owner = uuid4()
        fixture = uuid4()
        with psycopg.connect(target, autocommit=True) as connection:
            connection.execute(
                """INSERT INTO product_owners(id,auth_provider,auth_subject)
                   VALUES (%s,'github','12345')""",
                (owner,),
            )
            connection.execute(
                """CREATE TABLE test_future_watchlist(
                       owner_id UUID NOT NULL REFERENCES product_owners(id) ON DELETE RESTRICT,
                       fixture_id UUID NOT NULL,
                       UNIQUE(owner_id,fixture_id))"""
            )
            connection.execute(
                "INSERT INTO test_future_watchlist(owner_id,fixture_id) VALUES (%s,%s)",
                (owner, fixture),
            )
            with pytest.raises(psycopg.errors.ForeignKeyViolation):
                connection.execute("DELETE FROM product_owners WHERE id=%s", (owner,))
            with connection.transaction(force_rollback=True):
                connection.execute(
                    "UPDATE product_owners SET auth_subject='99999' WHERE id=%s", (owner,)
                )
                assert connection.execute(
                    "SELECT auth_subject FROM product_owners WHERE id=%s", (owner,)
                ).fetchone() == ("99999",)
            assert connection.execute(
                "SELECT auth_subject FROM product_owners WHERE id=%s", (owner,)
            ).fetchone() == ("12345",)
