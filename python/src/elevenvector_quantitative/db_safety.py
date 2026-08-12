"""Fail-closed database environment safeguards for hosted ElevenVector data."""

from __future__ import annotations

import argparse
from enum import StrEnum
from urllib.parse import urlsplit


class DatabaseEnvironment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    PRODUCTION = "production"


class DatabaseSafetyError(ValueError):
    pass


LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "postgres"})


def database_host(database_url: str) -> str:
    parsed = urlsplit(database_url)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
        raise DatabaseSafetyError("a valid PostgreSQL database URL is required")
    return parsed.hostname.casefold()


def is_local_database(database_url: str) -> bool:
    return database_host(database_url) in LOCAL_HOSTS


def require_safe_reset(database_url: str, environment: DatabaseEnvironment | str) -> None:
    selected = DatabaseEnvironment(environment)
    if selected is DatabaseEnvironment.PRODUCTION:
        raise DatabaseSafetyError("production database reset is unsupported")
    if not is_local_database(database_url):
        raise DatabaseSafetyError(
            "database reset is restricted to an explicit local PostgreSQL host"
        )


def require_safe_migration(
    database_url: str,
    environment: DatabaseEnvironment | str,
    *,
    allow_production_migration: bool,
) -> None:
    selected = DatabaseEnvironment(environment)
    local = is_local_database(database_url)
    if selected in {DatabaseEnvironment.LOCAL, DatabaseEnvironment.TEST} and not local:
        raise DatabaseSafetyError("local/test migration cannot target a hosted database")
    if selected is DatabaseEnvironment.PRODUCTION and local:
        raise DatabaseSafetyError("production migration cannot target a local database")
    if selected is DatabaseEnvironment.PRODUCTION and not allow_production_migration:
        raise DatabaseSafetyError("production migration requires --allow-production-migration")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operation", choices=("reset", "migrate"), required=True)
    parser.add_argument("--environment", choices=tuple(DatabaseEnvironment), required=True)
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--allow-production-migration", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.operation == "reset":
            require_safe_reset(args.database_url, args.environment)
        else:
            require_safe_migration(
                args.database_url,
                args.environment,
                allow_production_migration=args.allow_production_migration,
            )
    except DatabaseSafetyError as error:
        parser.error(str(error))
    print(f"database {args.operation} safety: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
