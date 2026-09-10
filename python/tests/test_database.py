import json
import os
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors

from elevenvector_quantitative.competition_universe import REGISTRY_VERSION, sync_registry
from elevenvector_quantitative.features import (
    CutoffSafeEvidenceStore,
    FeatureEngine,
    FeatureState,
    PredictionStage,
)
from elevenvector_quantitative.goal_model import (
    ModelDiagnosticCode,
    infer_goal_model,
    input_from_feature_snapshot,
)
from elevenvector_quantitative.identity import IdentityResolutionState, ProviderEntityType

# ruff: noqa: E501
from elevenvector_quantitative.ingestion import (
    HistoricalIngestionCoordinator,
    HistoricalIngestionService,
    HistoricalProviderPayload,
    last_five_local,
    next_three_local,
)
from elevenvector_quantitative.persistence import (
    ProviderMappingWrite,
    persist_acquisition_records,
    write_provider_mapping,
)

pytestmark = pytest.mark.database
DatabaseConnection = psycopg.Connection[tuple[object, ...]]
FIXTURES = Path(__file__).parent / "fixtures"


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
        "provider_response_versions",
        "usage_ledger",
        "players",
        "provider_player_mappings",
        "fixture_results",
        "team_match_statistics",
        "fixture_lineups",
        "fixture_lineup_players",
        "player_match_statistics",
        "fixture_ingestion_states",
        "fixture_coverage_observations",
        "canonical_country_registry",
        "canonical_competition_registry",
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
    assert ("0003_m3_historical_ingestion.sql",) in migrations
    assert ("0004_m4_feature_snapshots.sql",) in migrations
    assert ("0016_m13_18_canonical_football_universe.sql",) in migrations


def test_canonical_football_registry_sync_is_idempotent(connection: DatabaseConnection) -> None:
    first = sync_registry(connection)
    second = sync_registry(connection)
    counts = connection.execute(
        """SELECT
             (SELECT count(*) FROM canonical_country_registry WHERE registry_version=%s),
             (SELECT count(*) FROM canonical_competition_registry
               WHERE registry_version=%s AND registry_status='ACTIVE'),
             (SELECT count(DISTINCT provider_competition_id)
                FROM canonical_competition_registry WHERE registry_version=%s)""",
        (REGISTRY_VERSION, REGISTRY_VERSION, REGISTRY_VERSION),
    ).fetchone()
    assert first == second
    assert counts == (69, 38, 40)


def test_m3_historical_ingestion_is_idempotent_and_corrections_keep_lineage(
    connection: DatabaseConnection,
) -> None:
    _season_id, home_team_id, away_team_id, fixture_id = seed_fixture(connection)
    provider = "highlightly"
    fixture_provider_id = f"fixture-{uuid4()}"
    for entity_type, provider_id, canonical_id in (
        (ProviderEntityType.FIXTURE, fixture_provider_id, fixture_id),
        (ProviderEntityType.TEAM, "home-provider", home_team_id),
        (ProviderEntityType.TEAM, "away-provider", away_team_id),
    ):
        write_provider_mapping(
            connection,
            ProviderMappingWrite(
                provider=provider,
                entity_type=entity_type,
                provider_entity_id=provider_id,
                state=IdentityResolutionState.VERIFIED,
                mapping_version="provider-mapping-v1.0.0",
                canonical_entity_id=canonical_id,
                confidence=1.0,
            ),
        )
    connection.execute(
        """
        INSERT INTO provider_player_mappings (provider, provider_player_id, mapping_state, mapping_version)
        VALUES (%s, 'h1', 'UNRESOLVED', 'provider-player-mapping-v1.0.0')
        """,
        (provider,),
    )
    connection.commit()
    payload = json.loads((FIXTURES / "highlightly_historical_completed.json").read_text())
    payload["match"]["id"] = fixture_provider_id
    observed_at = datetime(2026, 8, 12, tzinfo=UTC)
    service = HistoricalIngestionService(connection)
    coordinator = HistoricalIngestionCoordinator(service)
    acquisition_calls: list[object] = []

    assert service.ingest_completed_result(
        fixture_id=fixture_id,
        provider=provider,
        match=payload["match"],
        observed_at=observed_at,
    )
    connection.commit()
    assert connection.execute(
        "SELECT domain, state FROM fixture_ingestion_states WHERE fixture_id = %s",
        (fixture_id,),
    ).fetchall() == [("RESULT", "COMPLETE")]

    def acquire(_domains: object) -> HistoricalProviderPayload:
        acquisition_calls.append(_domains)
        return HistoricalProviderPayload(
            match=payload["match"],
            statistics=payload["statistics"],
            lineups=payload["lineups"],
            box_score=payload["boxScore"],
        )

    assert coordinator.acquire_and_ingest_if_needed(
        fixture_id=fixture_id,
        provider=provider,
        observed_at=observed_at,
        acquire=acquire,
    )
    connection.commit()
    assert not coordinator.acquire_and_ingest_if_needed(
        fixture_id=fixture_id,
        provider=provider,
        observed_at=observed_at,
        acquire=acquire,
    )
    connection.commit()

    assert len(acquisition_calls) == 1
    assert connection.execute("SELECT count(*) FROM fixture_results").fetchone()[0] == 1
    assert connection.execute("SELECT count(*) FROM team_match_statistics").fetchone()[0] == 12
    assert connection.execute("SELECT count(*) FROM fixture_lineups").fetchone()[0] == 2
    assert connection.execute("SELECT count(*) FROM player_match_statistics").fetchone()[0] == 2
    assert connection.execute("SELECT count(*) FROM fixture_ingestion_states").fetchone()[0] == 4
    assert connection.execute(
        "SELECT player_id IS NULL FROM player_match_statistics WHERE provider_player_id = 'h1'"
    ).fetchone() == (True,)

    payload["match"]["awayScore"] = "2"
    service.ingest_completed_fixture(
        fixture_id=fixture_id,
        provider=provider,
        match=payload["match"],
        statistics_payload=payload["statistics"],
        lineups_payload=payload["lineups"],
        box_score_payload=payload["boxScore"],
        observed_at=datetime(2026, 8, 13, tzinfo=UTC),
    )
    connection.commit()
    current = connection.execute(
        "SELECT home_score, away_score FROM fixture_current_results WHERE fixture_id = %s",
        (fixture_id,),
    ).fetchone()
    assert connection.execute("SELECT count(*) FROM fixture_results").fetchone()[0] == 2
    assert current == (2, 2)


def test_cached_statistics_renormalization_is_append_only_idempotent_and_latest(
    connection: DatabaseConnection,
) -> None:
    _season_id, home_team_id, away_team_id, fixture_id = seed_fixture(connection)
    provider_fixture_id = f"fixture-{uuid4()}"
    home_provider_id = f"home-{uuid4()}"
    away_provider_id = f"away-{uuid4()}"
    for entity_type, provider_id, canonical_id in (
        (ProviderEntityType.FIXTURE, provider_fixture_id, fixture_id),
        (ProviderEntityType.TEAM, home_provider_id, home_team_id),
        (ProviderEntityType.TEAM, away_provider_id, away_team_id),
    ):
        write_provider_mapping(
            connection,
            ProviderMappingWrite(
                provider="highlightly",
                entity_type=entity_type,
                provider_entity_id=provider_id,
                state=IdentityResolutionState.VERIFIED,
                mapping_version="provider-mapping-v1.0.0",
                canonical_entity_id=canonical_id,
                confidence=1.0,
            ),
        )
    connection.execute("UPDATE fixtures SET fixture_status='COMPLETED' WHERE id=%s", (fixture_id,))
    for team_id, provider_team_id in (
        (home_team_id, home_provider_id),
        (away_team_id, away_provider_id),
    ):
        for label in ("Tackles", "Successful Tackles"):
            connection.execute(
                """INSERT INTO team_match_statistics (
                       fixture_id,team_id,canonical_stat_key,provider_stat_name,numeric_value,
                       provider,provider_fixture_id,observed_at,methodology_version,content_hash
                   ) VALUES (%s,%s,'tackles',%s,12,'highlightly',%s,
                             '2026-08-12T00:00:00Z','highlightly-normalizer-v1.0.0',%s)""",
                (
                    fixture_id,
                    team_id,
                    label,
                    provider_fixture_id,
                    f"old-{provider_team_id}-{label}",
                ),
            )
    connection.commit()
    payload = [
        {
            "team": {"id": provider_team_id},
            "statistics": [
                {"displayName": "Total passes", "value": 400},
                {"displayName": "Successful passes", "value": 320},
                {"displayName": "Failed passes", "value": 80},
                {"displayName": "Tackles", "value": 18},
                {"displayName": "Successful Tackles", "value": 11},
            ],
        }
        for provider_team_id in (home_provider_id, away_provider_id)
    ]
    service = HistoricalIngestionService(connection)

    assert (
        service.ingest_completed_statistics(
            fixture_id=fixture_id,
            provider="highlightly",
            provider_fixture_id=provider_fixture_id,
            statistics_payload=payload,
            observed_at=datetime(2026, 8, 14, tzinfo=UTC),
        )
        == 10
    )
    assert (
        service.ingest_completed_statistics(
            fixture_id=fixture_id,
            provider="highlightly",
            provider_fixture_id=provider_fixture_id,
            statistics_payload=payload,
            observed_at=datetime(2026, 8, 14, tzinfo=UTC),
        )
        == 0
    )
    connection.commit()

    assert (
        connection.execute(
            "SELECT count(*) FROM team_match_statistics WHERE fixture_id=%s", (fixture_id,)
        ).fetchone()[0]
        == 14
    )
    resolved = CutoffSafeEvidenceStore(connection).statistic_values(
        (fixture_id,), datetime(2026, 8, 15, tzinfo=UTC)
    )
    assert resolved[(fixture_id, home_team_id, "passes_total")][0] == 400
    assert resolved[(fixture_id, home_team_id, "passes_successful")][0] == 320
    assert resolved[(fixture_id, home_team_id, "passes_failed")][0] == 80
    assert resolved[(fixture_id, home_team_id, "tackles_total")][0] == 18
    assert resolved[(fixture_id, home_team_id, "tackles_successful")][0] == 11
    assert (fixture_id, home_team_id, "tackles") not in resolved
    assert (
        connection.execute(
            """SELECT count(*) FROM historical_evidence_availability
           WHERE fixture_id=%s AND availability_basis='INGESTED_CORRECTION_FALLBACK'""",
            (fixture_id,),
        ).fetchone()[0]
        == 4
    )


def test_m3_local_history_and_schedule_include_official_cross_competition_only(
    connection: DatabaseConnection,
) -> None:
    season_id, home_team_id, _away_team_id, _fixture_id = seed_fixture(connection)
    opponent_ids = [
        connection.execute(
            "INSERT INTO teams (canonical_name, team_class) VALUES (%s, 'SENIOR_MEN') RETURNING id",
            (f"Opponent {index}",),
        ).fetchone()[0]
        for index in range(8)
    ]
    for index, opponent_id in enumerate(opponent_ids[:6]):
        fixture_id = connection.execute(
            """
            INSERT INTO fixtures (competition_season_id, home_team_id, away_team_id, kickoff_at, fixture_status)
            VALUES (%s, %s, %s, %s, 'COMPLETED') RETURNING id
            """,
            (season_id, home_team_id, opponent_id, f"2026-08-{index + 1:02d}T15:00:00Z"),
        ).fetchone()[0]
        connection.execute(
            """
            INSERT INTO fixture_results (
                fixture_id, home_score, away_score, result_finality, provider, provider_fixture_id,
                observed_at, normalizer_version, content_hash
            ) VALUES (%s, 1, 0, 'FINAL', 'fixture-source', %s, '2026-08-12T00:00:00Z', 'test-v1', %s)
            """,
            (fixture_id, f"history-{index}", f"history-hash-{index}"),
        )
    for index, opponent_id in enumerate(opponent_ids[6:]):
        connection.execute(
            """
            INSERT INTO fixtures (competition_season_id, home_team_id, away_team_id, kickoff_at, fixture_status)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                season_id,
                home_team_id,
                opponent_id,
                f"2026-09-{index + 1:02d}T15:00:00Z",
                "SCHEDULED" if index == 0 else "CANCELLED",
            ),
        )
    cup_competition_id = connection.execute(
        """
        INSERT INTO competitions (canonical_name, competition_type)
        VALUES ('Sample Cup', 'DOMESTIC_CUP') RETURNING id
        """
    ).fetchone()[0]
    cup_season_id = connection.execute(
        """
        INSERT INTO competition_seasons (competition_id, season_label)
        VALUES (%s, '2026-27') RETURNING id
        """,
        (cup_competition_id,),
    ).fetchone()[0]
    cup_fixture_id = connection.execute(
        """
        INSERT INTO fixtures (competition_season_id, home_team_id, away_team_id, kickoff_at, fixture_status)
        VALUES (%s, %s, %s, '2026-08-20T15:00:00Z', 'COMPLETED') RETURNING id
        """,
        (cup_season_id, home_team_id, opponent_ids[0]),
    ).fetchone()[0]
    connection.execute(
        """
        INSERT INTO fixture_results (
            fixture_id, home_score, away_score, result_finality, provider, provider_fixture_id,
            observed_at, normalizer_version, content_hash
        ) VALUES (%s, 2, 1, 'FINAL', 'fixture-source', 'cup-fixture', '2026-08-21T00:00:00Z', 'test-v1', 'cup-hash')
        """,
        (cup_fixture_id,),
    )
    friendly_competition_id = connection.execute(
        """
        INSERT INTO competitions (canonical_name, competition_type, is_official)
        VALUES ('Summer Friendly', 'OTHER', FALSE) RETURNING id
        """
    ).fetchone()[0]
    friendly_season_id = connection.execute(
        """
        INSERT INTO competition_seasons (competition_id, season_label)
        VALUES (%s, '2026') RETURNING id
        """,
        (friendly_competition_id,),
    ).fetchone()[0]
    friendly_fixture_id = connection.execute(
        """
        INSERT INTO fixtures (competition_season_id, home_team_id, away_team_id, kickoff_at, fixture_status)
        VALUES (%s, %s, %s, '2026-08-22T15:00:00Z', 'COMPLETED') RETURNING id
        """,
        (friendly_season_id, home_team_id, opponent_ids[1]),
    ).fetchone()[0]
    connection.execute(
        """
        INSERT INTO fixture_results (
            fixture_id, home_score, away_score, result_finality, provider, provider_fixture_id,
            observed_at, normalizer_version, content_hash
        ) VALUES (%s, 4, 0, 'FINAL', 'fixture-source', 'friendly-fixture', '2026-08-23T00:00:00Z', 'test-v1', 'friendly-hash')
        """,
        (friendly_fixture_id,),
    )
    connection.commit()

    history = last_five_local(
        connection, team_id=home_team_id, as_of=datetime(2026, 9, 1, tzinfo=UTC)
    )
    next_three = next_three_local(
        connection, team_id=home_team_id, as_of=datetime(2026, 8, 20, tzinfo=UTC)
    )
    assert len(history) == 5
    assert history[0].competition_name == "Sample Cup"
    assert history[0].goals_for == 2
    assert len(next_three) == 1

    connection.execute(
        """
        INSERT INTO fixture_results (
            fixture_id, home_score, away_score, result_finality, provider, provider_fixture_id,
            observed_at, normalizer_version, content_hash
        ) VALUES (%s, 0, 0, 'FINAL', 'other-source', 'cup-fixture-other', '2026-08-21T01:00:00Z', 'test-v1', 'cup-conflict-hash')
        """,
        (cup_fixture_id,),
    )
    connection.commit()
    conflict_safe_history = last_five_local(
        connection, team_id=home_team_id, as_of=datetime(2026, 9, 1, tzinfo=UTC)
    )
    assert all(fixture.competition_name != "Sample Cup" for fixture in conflict_safe_history)


def test_m4_feature_snapshots_are_cutoff_safe_local_and_immutable(
    connection: DatabaseConnection,
) -> None:
    season_id, home_team_id, away_team_id, target_fixture_id = seed_fixture(connection)
    connection.execute(
        "UPDATE fixtures SET kickoff_at = '2026-08-20T15:00:00Z' WHERE id = %s",
        (target_fixture_id,),
    )
    opponents = [
        connection.execute(
            "INSERT INTO teams (canonical_name, team_class) VALUES (%s, 'SENIOR_MEN') RETURNING id",
            (f"M4 Opponent {index}",),
        ).fetchone()[0]
        for index in range(6)
    ]
    history_ids: list[object] = []
    history_result_ids: list[object] = []
    for index in range(3):
        for team_id, opponent_id, home_score, away_score in (
            (home_team_id, opponents[index], 2, 1),
            (away_team_id, opponents[index + 3], 1, 2),
        ):
            fixture_id = connection.execute(
                """
                INSERT INTO fixtures (competition_season_id, home_team_id, away_team_id, kickoff_at, fixture_status)
                VALUES (%s, %s, %s, %s, 'COMPLETED') RETURNING id
                """,
                (season_id, team_id, opponent_id, f"2026-08-{index + 1:02d}T15:00:00Z"),
            ).fetchone()[0]
            history_ids.append(fixture_id)
            result_id = connection.execute(
                """
                INSERT INTO fixture_results (
                    fixture_id, home_score, away_score, result_finality, provider, provider_fixture_id,
                    observed_at, normalizer_version, content_hash
                ) VALUES (%s, %s, %s, 'FINAL', 'fixture-source', %s, %s, 'test-v1', %s)
                RETURNING id
                """,
                (
                    fixture_id,
                    home_score,
                    away_score,
                    f"m4-{fixture_id}",
                    f"2026-08-{index + 2:02d}T00:00:00Z",
                    f"m4-hash-{fixture_id}",
                ),
            ).fetchone()[0]
            history_result_ids.append(result_id)
            for stat_key, value in (
                ("expected_goals", 1.5),
                ("expected_assists", 0.7),
                ("shots_on_target", 5),
                ("shots_off_target", 4),
                ("blocked_shots", 2),
                ("big_chances_created", 2),
                ("possession", 55),
                ("key_passes", 8),
                ("passes_into_final_third", 20),
                ("tackles", 12),
                ("interceptions", 9),
            ):
                connection.execute(
                    """
                    INSERT INTO team_match_statistics (
                        fixture_id, team_id, canonical_stat_key, provider_stat_name, numeric_value,
                        provider, provider_fixture_id, observed_at, methodology_version, content_hash
                    ) VALUES (%s, %s, %s, %s, %s, 'fixture-source', %s, %s, 'method-v1', %s)
                    """,
                    (
                        fixture_id,
                        team_id,
                        stat_key,
                        stat_key,
                        value,
                        f"m4-{fixture_id}",
                        f"2026-08-{index + 2:02d}T00:00:00Z",
                        f"m4-stat-{fixture_id}-{stat_key}",
                    ),
                )
    # A later correction exists but was not available at the first reconstruction cutoff.
    connection.execute(
        """
        INSERT INTO fixture_results (
            fixture_id, home_score, away_score, result_finality, provider, provider_fixture_id,
            observed_at, normalizer_version, content_hash, supersedes_result_id
        ) VALUES (%s, 5, 1, 'FINAL', 'fixture-source', 'm4-correction', '2026-08-15T00:00:00Z',
                  'test-v1', 'm4-correction-hash', %s)
        """,
        (history_ids[0], history_result_ids[0]),
    )
    connection.execute(
        """
        INSERT INTO fixture_results (
            fixture_id, home_score, away_score, result_finality, provider, provider_fixture_id,
            observed_at, normalizer_version, content_hash
        ) VALUES (%s, 9, 0, 'FINAL', 'fixture-source', 'target-result', '2026-08-21T00:00:00Z',
                  'test-v1', 'target-result-hash')
        """,
        (target_fixture_id,),
    )
    connection.commit()

    engine = FeatureEngine(connection)
    cutoff = datetime(2026, 8, 10, tzinfo=UTC)
    first = engine.build_snapshot(
        fixture_id=target_fixture_id,
        prediction_timestamp=cutoff,
        prediction_stage=PredictionStage.EARLY,
    )
    duplicate = engine.build_snapshot(
        fixture_id=target_fixture_id,
        prediction_timestamp=cutoff,
        prediction_stage=PredictionStage.EARLY,
    )
    persisted = engine.persist(first)
    duplicate_persisted = engine.persist(duplicate)
    connection.commit()
    assert first.content_hash == duplicate.content_hash
    assert persisted.created_at is not None
    assert duplicate_persisted.created_at == persisted.created_at
    assert first.data_class.value == "MODEL_RICH"
    assert first.features["home"]["advanced.xg_for"].value is not None
    assert first.features["home"]["process.possession_share"].value == pytest.approx(0.55)
    assert first.features["home"]["schedule.rest_asymmetry"].value is not None
    assert first.provenance_summary["provider_calls"] == 0
    assert first.provenance_summary["network_calls"] == 0
    assert first.features["home"]["form.xg_residual_for_short"].state is not FeatureState.OBSERVED
    assert connection.execute("SELECT count(*) FROM feature_snapshots").fetchone()[0] == 1
    model_input = input_from_feature_snapshot(first)
    assert model_input.eligibility.code is ModelDiagnosticCode.OK
    assert model_input.input is not None
    raw_prediction = infer_goal_model(model_input.input)
    assert raw_prediction.eligibility.code is ModelDiagnosticCode.OK
    assert raw_prediction.result is not None
    assert raw_prediction.result.data_class is first.data_class

    after_correction = engine.build_snapshot(
        fixture_id=target_fixture_id,
        prediction_timestamp=datetime(2026, 8, 16, tzinfo=UTC),
    )
    assert after_correction.content_hash != first.content_hash
    with pytest.raises(ValueError, match="after target kickoff"):
        engine.build_snapshot(
            fixture_id=target_fixture_id,
            prediction_timestamp=datetime(2026, 8, 22, tzinfo=UTC),
        )
    with pytest.raises(errors.RaiseException):
        connection.execute("UPDATE feature_snapshots SET data_class = 'MODEL_BASIC'")
    connection.rollback()


def test_m13_3_historical_availability_is_separate_from_ingestion_and_cutoff_safe(
    connection: DatabaseConnection,
) -> None:
    season_id, home_team_id, away_team_id, target_fixture_id = seed_fixture(connection)
    connection.execute(
        "UPDATE fixtures SET kickoff_at = '2026-08-20T15:00:00Z' WHERE id = %s",
        (target_fixture_id,),
    )
    opponent_id = connection.execute(
        "INSERT INTO teams (canonical_name, team_class) VALUES (%s, 'SENIOR_MEN') RETURNING id",
        (f"M13.3 opponent {uuid4()}",),
    ).fetchone()[0]
    prior_fixture_id = connection.execute(
        """
        INSERT INTO fixtures (competition_season_id, home_team_id, away_team_id, kickoff_at, fixture_status)
        VALUES (%s, %s, %s, '2026-08-10T15:00:00Z', 'COMPLETED') RETURNING id
        """,
        (season_id, home_team_id, opponent_id),
    ).fetchone()[0]
    result_id = connection.execute(
        """
        INSERT INTO fixture_results (
            fixture_id, home_score, away_score, result_finality, provider, provider_fixture_id,
            observed_at, normalizer_version, content_hash
        ) VALUES (%s, 2, 1, 'FINAL', 'm13-3', 'prior', '2026-08-30T00:00:00Z', 'test-v1', %s)
        RETURNING id
        """,
        (prior_fixture_id, f"m13-3-result-{uuid4()}"),
    ).fetchone()[0]
    connection.execute(
        """
        INSERT INTO historical_evidence_availability (
            source_domain, source_record_id, fixture_id, ingested_at, event_effective_at,
            model_available_at, availability_basis, temporal_policy_version, derivation_detail
        ) VALUES ('RESULT', %s, %s, '2026-08-30T00:00:00Z', '2026-08-10T23:00:00Z',
                  '2026-08-10T23:00:00Z', 'DERIVED_COMPLETED_FIXTURE_SETTLEMENT',
                  'historical-availability-v1.0.0', '{}'::jsonb)
        """,
        (result_id, prior_fixture_id),
    )
    target_result = connection.execute(
        """
        INSERT INTO fixture_results (
            fixture_id, home_score, away_score, result_finality, provider, provider_fixture_id,
            observed_at, normalizer_version, content_hash
        ) VALUES (%s, 9, 0, 'FINAL', 'm13-3', 'target', '2026-08-30T00:00:00Z', 'test-v1', %s)
        RETURNING id
        """,
        (target_fixture_id, f"m13-3-target-{uuid4()}"),
    ).fetchone()[0]
    connection.execute(
        """
        INSERT INTO historical_evidence_availability (
            source_domain, source_record_id, fixture_id, ingested_at, event_effective_at,
            model_available_at, availability_basis, temporal_policy_version, derivation_detail
        ) VALUES ('RESULT', %s, %s, '2026-08-30T00:00:00Z', '2026-08-20T23:00:00Z',
                  '2026-08-20T23:00:00Z', 'DERIVED_COMPLETED_FIXTURE_SETTLEMENT',
                  'historical-availability-v1.0.0', '{}'::jsonb)
        """,
        (target_result, target_fixture_id),
    )
    connection.commit()

    evidence = FeatureEngine(connection).evidence
    before_prior = evidence.completed_matches(datetime(2026, 8, 10, 22, tzinfo=UTC))
    at_target_cutoff = evidence.completed_matches(datetime(2026, 8, 20, 14, 59, tzinfo=UTC))
    assert prior_fixture_id not in {match.fixture_id for match in before_prior}
    prior = next(match for match in at_target_cutoff if match.fixture_id == prior_fixture_id)
    assert prior.observed_at == datetime(2026, 8, 30, tzinfo=UTC)
    assert prior.model_available_at == datetime(2026, 8, 10, 23, tzinfo=UTC)
    assert target_fixture_id not in {match.fixture_id for match in at_target_cutoff}
    assert connection.execute(
        "SELECT observed_at FROM fixture_results WHERE id = %s", (result_id,)
    ).fetchone()[0] == datetime(2026, 8, 30, tzinfo=UTC)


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
