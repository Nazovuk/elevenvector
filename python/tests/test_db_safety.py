from __future__ import annotations

import pytest

from elevenvector_quantitative.db_safety import (
    DatabaseSafetyError,
    is_local_database,
    require_safe_migration,
    require_safe_reset,
)


def test_reset_is_local_only_and_production_is_unsupported() -> None:
    local = "postgresql://postgres@127.0.0.1:54329/elevenvector"
    hosted = "postgresql://role:secret@example.neon.tech/elevenvector?sslmode=require"
    assert is_local_database(local)
    require_safe_reset(local, "test")
    with pytest.raises(DatabaseSafetyError, match="production database reset is unsupported"):
        require_safe_reset(hosted, "production")
    with pytest.raises(DatabaseSafetyError, match="restricted to an explicit local"):
        require_safe_reset(hosted, "test")


def test_production_migration_requires_explicit_flag_and_hosted_target() -> None:
    hosted = "postgresql://role:secret@example.neon.tech/elevenvector?sslmode=require"
    with pytest.raises(DatabaseSafetyError, match="requires --allow-production-migration"):
        require_safe_migration(hosted, "production", allow_production_migration=False)
    require_safe_migration(hosted, "production", allow_production_migration=True)
    with pytest.raises(DatabaseSafetyError, match="cannot target a local"):
        require_safe_migration(
            "postgresql://postgres@localhost/elevenvector",
            "production",
            allow_production_migration=True,
        )
