from __future__ import annotations

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import errors
from psycopg.types.json import Jsonb

from elevenvector_quantitative.features import PredictionStage
from elevenvector_quantitative.player import (
    AblationState,
    AvailabilityEvidence,
    AvailabilityState,
    EvidenceState,
    ExpectedXiPlayer,
    PlayerXiService,
    QualityState,
    RoleGroup,
    SourceStage,
    XiConfirmationState,
    build_expected_xi_snapshot,
)

pytestmark = pytest.mark.database


@pytest.fixture()
def connection():
    database_url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not database_url:
        pytest.skip("ELEVENVECTOR_DATABASE_URL is required for database tests")
    with psycopg.connect(database_url) as value:
        yield value


def seed_fixture(connection) -> tuple[UUID, UUID, UUID, tuple[UUID, ...]]:
    suffix = str(uuid4())
    competition = connection.execute(
        """INSERT INTO competitions (canonical_name, competition_type)
           VALUES (%s, 'DOMESTIC_LEAGUE') RETURNING id""",
        (f"M10 League {suffix}",),
    ).fetchone()[0]
    season = connection.execute(
        """INSERT INTO competition_seasons (competition_id, season_label)
           VALUES (%s, '2026-27') RETURNING id""",
        (competition,),
    ).fetchone()[0]
    home = connection.execute(
        """INSERT INTO teams (canonical_name, team_class)
           VALUES (%s, 'SENIOR_MEN') RETURNING id""",
        (f"M10 Home {suffix}",),
    ).fetchone()[0]
    away = connection.execute(
        """INSERT INTO teams (canonical_name, team_class)
           VALUES (%s, 'SENIOR_MEN') RETURNING id""",
        (f"M10 Away {suffix}",),
    ).fetchone()[0]
    fixture = connection.execute(
        """INSERT INTO fixtures (
               competition_season_id, home_team_id, away_team_id, kickoff_at
           ) VALUES (%s, %s, %s, %s) RETURNING id""",
        (season, home, away, datetime.now(UTC) + timedelta(hours=2)),
    ).fetchone()[0]
    players = tuple(
        connection.execute(
            "INSERT INTO players (canonical_name) VALUES (%s) RETURNING id",
            (f"M10 Player {index} {suffix}",),
        ).fetchone()[0]
        for index in range(14)
    )
    connection.commit()
    return fixture, home, away, players


def snapshot(
    fixture: UUID,
    team: UUID,
    player_ids: tuple[UUID, ...],
    *,
    confirmed: bool,
    at: datetime | None = None,
):
    now = at or datetime.now(UTC)
    players = tuple(
        ExpectedXiPlayer(
            player_id,
            RoleGroup.GK if index == 0 else RoleGroup.CM,
            AvailabilityState.AVAILABLE,
            1.0,
            1.0 if confirmed and index < 11 else 0.7,
            1.0 if confirmed and index < 11 else (0.0 if confirmed else 0.7),
            0.0 if confirmed and index < 11 else 0.1,
            72.0,
            0.7,
            60.0,
            0.05,
            0.04,
            0.06 if index == 0 else None,
            8,
            QualityState.MODERATE,
            SourceStage.CONFIRMED if confirmed else SourceStage.PROJECTED,
        )
        for index, player_id in enumerate(player_ids)
    )
    return build_expected_xi_snapshot(
        fixture_id=fixture,
        team_id=team,
        prediction_timestamp=now,
        prediction_stage=(PredictionStage.CONFIRMED_XI if confirmed else PredictionStage.PRE_XI),
        confirmation_state=(
            XiConfirmationState.CONFIRMED if confirmed else XiConfirmationState.PROJECTED
        ),
        players=players,
        evidence_observed_at=now - timedelta(seconds=5),
        provenance={"provider_calls": 0, "network_calls": 0},
    )


def test_m10_migration_and_append_only_xi_lifecycle(connection) -> None:
    expected = {
        "player_impact_snapshots",
        "player_availability_observations",
        "expected_xi_snapshots",
        "expected_xi_players",
        "prediction_xi_adjustments",
    }
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    }
    assert expected <= tables
    fixture, home, _, players = seed_fixture(connection)
    availability_id = PlayerXiService(connection).persist_availability(
        fixture_id=fixture,
        team_id=home,
        player_id=players[0],
        evidence=AvailabilityEvidence(
            AvailabilityState.UNKNOWN,
            None,
            EvidenceState.MISSING_NOT_YET_AVAILABLE,
            datetime.now(UTC),
        ),
        source_tier="LOCAL_DERIVATION",
        source_provider="m10-local-test",
        provenance={"provider_calls": 0},
    )
    projected = snapshot(fixture, home, players, confirmed=False)
    confirmed = snapshot(fixture, home, players, confirmed=True)
    assert projected.id != confirmed.id
    service = PlayerXiService(connection)
    service.persist_expected_xi(projected)
    service.persist_expected_xi(confirmed)
    connection.commit()
    rows = connection.execute(
        """SELECT confirmation_state, count(*)
           FROM expected_xi_snapshots WHERE fixture_id = %s AND team_id = %s
           GROUP BY confirmation_state""",
        (fixture, home),
    ).fetchall()
    assert dict(rows) == {"PROJECTED": 1, "CONFIRMED": 1}
    assert connection.execute(
        "SELECT probability_available FROM player_availability_observations WHERE id = %s",
        (availability_id,),
    ).fetchone() == (None,)
    assert (
        connection.execute(
            "SELECT count(*) FROM expected_xi_players WHERE xi_snapshot_id = %s",
            (confirmed.id,),
        ).fetchone()[0]
        == 14
    )
    with pytest.raises(errors.RaiseException, match="immutable"):
        connection.execute(
            "UPDATE expected_xi_snapshots SET quality_state = 'LOW' WHERE id = %s",
            (projected.id,),
        )
    connection.rollback()
    assert projected.confirmation_state is XiConfirmationState.PROJECTED
    assert replace(projected).id == projected.id


def test_confirmed_xi_creates_new_prediction_and_preserves_earlier_probability(connection) -> None:
    fixture, home, away, players = seed_fixture(connection)
    service = PlayerXiService(connection)
    kickoff = connection.execute(
        "SELECT kickoff_at FROM fixtures WHERE id = %s", (fixture,)
    ).fetchone()[0]
    confirmed_at = kickoff - timedelta(minutes=45)
    home_xi = snapshot(fixture, home, players, confirmed=True, at=confirmed_at)
    away_xi = snapshot(fixture, away, players, confirmed=True, at=confirmed_at)
    service.persist_expected_xi(home_xi)
    service.persist_expected_xi(away_xi)
    artifact = uuid4()
    connection.execute(
        """INSERT INTO model_artifacts (
             id, artifact_schema_version, model_specification_version, model_variant,
             training_cutoff, training_data_fingerprint, feature_schema_version,
             data_contract_version, data_class, prediction_stage, fitting_configuration,
             hyperparameters, fitted_parameters, source_evaluation_report_id,
             source_evaluation_report_hash, code_commit, artifact_hash, status
           ) VALUES (
             %s, 'model-artifact-v1', 'goal-model-v1', 'DIXON_COLES', %s, %s,
             'features-v1.1.0-m10', 'data-v1.0.0', 'MODEL_BASIC', 'CONFIRMED_XI',
             '{}'::jsonb, '{}'::jsonb, '{}'::jsonb, %s, %s, 'm10-test', %s,
             'RESEARCH_ONLY')""",
        (
            artifact,
            kickoff - timedelta(days=1),
            f"training-{uuid4()}",
            f"report-{uuid4()}",
            f"report-hash-{uuid4()}",
            f"artifact-{uuid4()}",
        ),
    )

    def persist_prediction(stage: str, at: datetime, home_probability: float) -> UUID:
        feature = uuid4()
        prediction = uuid4()
        connection.execute(
            """INSERT INTO feature_snapshots (
                 id, fixture_id, prediction_timestamp, prediction_stage,
                 feature_schema_version, data_contract_version,
                 feature_configuration_version, data_class, feature_payload,
                 missingness_metadata, provenance_summary, feq_inputs, content_hash
               ) VALUES (
                 %s, %s, %s, %s, 'features-v1.1.0-m10', 'data-v1.0.0',
                 'feature-config-v1.0.0', 'MODEL_BASIC', '{}'::jsonb, '{}'::jsonb,
                 '{"provider_calls":0}'::jsonb, '{}'::jsonb, %s)""",
            (feature, fixture, at, stage, f"feature-{uuid4()}"),
        )
        connection.execute(
            """INSERT INTO prediction_snapshots (
                 id, prediction_snapshot_schema_version, fixture_id, feature_snapshot_id,
                 prediction_timestamp, prediction_stage, registry_role, model_artifact_id,
                 model_specification_version, raw_probabilities, raw_lambdas,
                 model_diagnostics, calibration_state, data_class, feq_snapshot,
                 content_hash, code_commit
               ) VALUES (
                 %s, 'prediction-v1', %s, %s, %s, %s, 'RESEARCH', %s,
                 'goal-model-v1', %s, '{"home":1.2,"away":1.0}'::jsonb,
                 '{}'::jsonb, 'UNAVAILABLE', 'MODEL_BASIC', '{}'::jsonb, %s, 'm10-test')""",
            (
                prediction,
                fixture,
                feature,
                at,
                stage,
                artifact,
                Jsonb(
                    {
                        "ONE_X_TWO": {
                            "home": home_probability,
                            "draw": 0.25,
                            "away": 0.75 - home_probability,
                        }
                    }
                ),
                f"prediction-{uuid4()}",
            ),
        )
        return prediction

    earlier = persist_prediction("PRE_XI", confirmed_at - timedelta(hours=1), 0.40)
    confirmed = persist_prediction("CONFIRMED_XI", confirmed_at, 0.45)
    service.persist_prediction_link(
        prediction_snapshot_id=confirmed,
        baseline_prediction_snapshot_id=earlier,
        home_xi_snapshot_id=home_xi.id,
        away_xi_snapshot_id=away_xi.id,
        baseline_lambdas={"home": 1.2, "away": 1.0},
        adjusted_lambdas={"home": 1.3, "away": 0.95},
        log_intensity_adjustments={"home": 0.08, "away": -0.05},
        ablation_state=AblationState.INSUFFICIENT_EVIDENCE,
    )
    connection.commit()
    rows = connection.execute(
        """SELECT id, prediction_stage, raw_probabilities
           FROM prediction_snapshots WHERE id IN (%s, %s) ORDER BY prediction_timestamp""",
        (earlier, confirmed),
    ).fetchall()
    assert [row[1] for row in rows] == ["PRE_XI", "CONFIRMED_XI"]
    assert rows[0][2]["ONE_X_TWO"]["home"] == 0.40
    assert rows[1][2]["ONE_X_TWO"]["home"] == 0.45
    assert connection.execute(
        "SELECT baseline_prediction_snapshot_id FROM prediction_xi_adjustments"
    ).fetchone() == (earlier,)
    with pytest.raises(errors.RaiseException, match="immutable"):
        connection.execute(
            "UPDATE prediction_snapshots SET code_commit = 'overwrite' WHERE id = %s",
            (earlier,),
        )
    connection.rollback()
