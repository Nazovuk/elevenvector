import os
from dataclasses import replace
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors

from elevenvector_quantitative.identity import IdentityResolutionState, ProviderEntityType
from elevenvector_quantitative.persistence import (
    ProviderMappingWrite,
    persist_acquisition_records,
    write_provider_mapping,
)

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


def test_m2_acquisition_cache_and_ledger_are_durable_and_secret_safe(
    connection: DatabaseConnection,
) -> None:
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    }
    assert "provider_response_cache" in tables
    assert ("0002_m2_acquisition_cache.sql",) in connection.execute(
        "SELECT version FROM schema_migrations"
    ).fetchall()
    request_id, usage_id = persist_acquisition_records(
        connection,
        provider="the_odds_api",
        operation="william_hill_event_odds",
        endpoint="/sports/soccer_japan_j_league/events/event-17/odds",
        fingerprint=f"m2-request-{uuid4()}",
        request_metadata={
            "query": {"markets": "btts"},
            "fingerprint_version": "acquisition-fingerprint-v1.0.0",
        },
        status="SUCCESS_DATA",
        http_status=200,
        quota_metadata={"used": 1, "remaining": 499, "visibility": "KNOWN"},
        response_hash="safe-response-hash",
        cache_status="MISS",
        reason="database-test",
        units=1,
        pricing_version="cost-policy-v1.0.0",
    )
    connection.commit()
    stored = connection.execute(
        """
        SELECT endpoint, operation, request_metadata, usage_operation_id, response_hash
        FROM provider_requests WHERE id = %s
        """,
        (request_id,),
    ).fetchone()
    usage = connection.execute(
        "SELECT actual_units, actual_cost FROM usage_ledger WHERE operation_id = %s", (usage_id,)
    ).fetchone()
    assert stored[0] == "/sports/soccer_japan_j_league/events/event-17/odds"
    assert stored[1] == "william_hill_event_odds"
    assert stored[2]["query"]["markets"] == "btts"
    assert stored[3] == usage_id
    assert stored[4] == "safe-response-hash"
    assert usage == (1, 0)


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


def test_provider_request_attempts_have_operations_and_link_usage_without_cost(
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
            provider, endpoint, operation, request_fingerprint, result_state, usage_operation_id
        ) VALUES (
            'fixture-source',
            '/future-endpoint',
            'fixture_metadata_discovery',
            %s,
            'PENDING',
            %s
        )
        """,
        (fingerprint, operation_id),
    )
    connection.commit()

    repeated_attempt = connection.execute(
        """
        INSERT INTO provider_requests (
            provider, endpoint, operation, request_fingerprint, result_state
        )
        VALUES ('fixture-source', '/future-endpoint', 'fixture_metadata_discovery', %s, 'PENDING')
        RETURNING operation, request_fingerprint
        """,
        (fingerprint,),
    ).fetchone()
    connection.commit()

    assert repeated_attempt == ("fixture_metadata_discovery", fingerprint)
