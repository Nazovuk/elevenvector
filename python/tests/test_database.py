import os
from dataclasses import replace
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors

from elevenvector_quantitative.identity import IdentityResolutionState, ProviderEntityType
from elevenvector_quantitative.persistence import ProviderMappingWrite, write_provider_mapping

pytestmark = pytest.mark.database
DatabaseConnection = psycopg.Connection[tuple[object, ...]]


@pytest.fixture()
def connection() -> DatabaseConnection:
    database_url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not database_url:
        pytest.skip("ELEVENVECTOR_DATABASE_URL is required for database tests")
    with psycopg.connect(database_url) as database_connection:
        yield database_connection


def seed_fixture(connection: DatabaseConnection) -> tuple[object, object, object, object]:
    competition_id = connection.execute(
        """
        INSERT INTO competitions (canonical_name, association_code, competition_type)
        VALUES ('Sample League', 'GB', 'DOMESTIC_LEAGUE') RETURNING id
        """
    ).fetchone()[0]
    season_id = connection.execute(
        """
        INSERT INTO competition_seasons (competition_id, season_label)
        VALUES (%s, '2026-27') RETURNING id
        """,
        (competition_id,),
    ).fetchone()[0]
    home_team_id = connection.execute(
        """
        INSERT INTO teams (canonical_name, country_code, team_class)
        VALUES ('Harbor FC', 'GB', 'SENIOR_MEN') RETURNING id
        """
    ).fetchone()[0]
    away_team_id = connection.execute(
        """
        INSERT INTO teams (canonical_name, country_code, team_class)
        VALUES ('Valley FC', 'GB', 'SENIOR_MEN') RETURNING id
        """
    ).fetchone()[0]
    fixture_id = connection.execute(
        """
        INSERT INTO fixtures (competition_season_id, home_team_id, away_team_id, kickoff_at)
        VALUES (%s, %s, %s, '2026-08-11T15:00:00Z') RETURNING id
        """,
        (season_id, home_team_id, away_team_id),
    ).fetchone()[0]
    connection.commit()
    return season_id, home_team_id, away_team_id, fixture_id


def test_migrations_created_m1_tables(connection: DatabaseConnection) -> None:
    expected_tables = {
        "competitions",
        "competition_seasons",
        "teams",
        "team_aliases",
        "fixtures",
        "provider_entity_mappings",
        "provider_requests",
        "usage_ledger",
    }

    tables = {
        row[0]
        for row in connection.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    }
    migrations = connection.execute("SELECT version FROM schema_migrations").fetchall()

    assert expected_tables <= tables
    assert ("0001_m1_identity_persistence.sql",) in migrations


def test_identity_constraints_and_mapping_write_are_conflict_safe(
    connection: DatabaseConnection,
) -> None:
    season_id, home_team_id, away_team_id, _fixture_id = seed_fixture(connection)
    mapping = ProviderMappingWrite(
        provider="fixture-source",
        entity_type=ProviderEntityType.TEAM,
        provider_entity_id=f"team-{uuid4()}",
        state=IdentityResolutionState.VERIFIED,
        mapping_version="provider-mapping-v1.0.0",
        canonical_entity_id=home_team_id,
        confidence=1.0,
    )

    created = write_provider_mapping(connection, mapping)
    connection.commit()
    idempotent = write_provider_mapping(connection, mapping)
    connection.commit()
    conflicting = write_provider_mapping(
        connection,
        replace(mapping, canonical_entity_id=away_team_id),
    )
    connection.commit()

    assert created.state is IdentityResolutionState.VERIFIED
    assert idempotent.reason == "existing active mapping is idempotent"
    assert conflicting.state is IdentityResolutionState.CONFLICTED

    with pytest.raises(errors.ForeignKeyViolation):
        write_provider_mapping(
            connection,
            ProviderMappingWrite(
                provider="fixture-source",
                entity_type=ProviderEntityType.TEAM,
                provider_entity_id=f"unknown-team-{uuid4()}",
                state=IdentityResolutionState.VERIFIED,
                mapping_version="provider-mapping-v1.0.0",
                canonical_entity_id=uuid4(),
            ),
        )
    connection.rollback()

    with pytest.raises(errors.CheckViolation):
        connection.execute(
            "INSERT INTO teams (canonical_name, team_class) VALUES ('Invalid', 'NOT_A_TEAM_CLASS')"
        )
    connection.rollback()

    with pytest.raises(errors.CheckViolation):
        connection.execute(
            """
            INSERT INTO fixtures (competition_season_id, home_team_id, away_team_id, kickoff_at)
            VALUES (%s, %s, %s, '2026-08-12T15:00:00Z')
            """,
            (season_id, home_team_id, home_team_id),
        )
    connection.rollback()

    with pytest.raises(errors.CheckViolation):
        connection.execute(
            """
            INSERT INTO provider_entity_mappings (
                provider, entity_type, provider_entity_id, mapping_state, mapping_version
            ) VALUES ('fixture-source', 'TEAM', 'bad-state', 'INVALID', 'provider-mapping-v1.0.0')
            """
        )
    connection.rollback()


def test_request_deduplication_and_usage_without_cost(
    connection: DatabaseConnection,
) -> None:
    operation_id = connection.execute(
        """
        INSERT INTO usage_ledger (provider, reason, cache_status, approval_mode)
        VALUES ('fixture-source', 'migration-test', 'NOT_APPLICABLE', 'FREE_ONLY')
        RETURNING operation_id
        """
    ).fetchone()[0]
    fingerprint = f"request-{uuid4()}"
    connection.execute(
        """
        INSERT INTO provider_requests (
            provider, endpoint, request_fingerprint, result_state, usage_operation_id
        ) VALUES ('fixture-source', '/future-endpoint', %s, 'PENDING', %s)
        """,
        (fingerprint, operation_id),
    )
    connection.commit()

    with pytest.raises(errors.UniqueViolation):
        connection.execute(
            """
            INSERT INTO provider_requests (provider, endpoint, request_fingerprint, result_state)
            VALUES ('fixture-source', '/future-endpoint', %s, 'PENDING')
            """,
            (fingerprint,),
        )
    connection.rollback()
