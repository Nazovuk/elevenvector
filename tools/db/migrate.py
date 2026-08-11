#!/usr/bin/env python3
"""Apply ordered, checksummed ElevenVector PostgreSQL migrations."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import sys

import psycopg


ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "db" / "migrations"
MIGRATION_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    checksum TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""


def migration_files() -> list[Path]:
    return sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql"))


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def apply_migrations(database_url: str) -> None:
    migrations = migration_files()
    if not migrations:
        raise RuntimeError("no migration files found")

    with psycopg.connect(database_url) as connection:
        with connection.transaction():
            with connection.cursor() as cursor:
                cursor.execute(MIGRATION_TABLE_SQL)
                cursor.execute("SELECT pg_advisory_xact_lock(hashtext('elevenvector-migrations'))")
                cursor.execute("SELECT version, checksum FROM schema_migrations")
                applied = dict(cursor.fetchall())

                for path in migrations:
                    version = path.name
                    digest = checksum(path)
                    previous_digest = applied.get(version)
                    if previous_digest:
                        if previous_digest != digest:
                            raise RuntimeError(f"migration checksum changed: {version}")
                        continue

                    cursor.execute(path.read_text(encoding="utf-8"))
                    cursor.execute(
                        "INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)",
                        (version, digest),
                    )
                    print(f"applied migration: {version}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", required=True, help="PostgreSQL connection URL")
    return parser.parse_args()


def main() -> int:
    try:
        apply_migrations(parse_args().database_url)
    except (psycopg.Error, OSError, RuntimeError) as error:
        print(f"migration failed: {error}", file=sys.stderr)
        return 1
    print("migrations: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
