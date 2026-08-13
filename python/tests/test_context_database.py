from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import errors
from psycopg.types.json import Jsonb

from elevenvector_quantitative.context import (
    AblationState,
    AggregateState,
    CompetitionState,
    ContextEngine,
    ContextService,
    ManagerRegimeState,
    NeutralVenueState,
    QualificationState,
    WeatherState,
)
from elevenvector_quantitative.features import PredictionStage

pytestmark = pytest.mark.database


@pytest.fixture()
def connection():
    database_url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not database_url:
        pytest.skip("ELEVENVECTOR_DATABASE_URL is required for database tests")
    with psycopg.connect(database_url) as value:
        try:
            yield value
        finally:
            value.rollback()


def seed_tie(connection) -> tuple[UUID, UUID, UUID, UUID, UUID, datetime]:
    suffix = str(uuid4())
    competition = connection.execute(
        """INSERT INTO competitions (
               canonical_name, competition_type, tier, is_official
           ) VALUES (%s, 'DOMESTIC_CUP', 1, TRUE) RETURNING id""",
        (f"M11 Cup {suffix}",),
    ).fetchone()[0]
    season = connection.execute(
        """INSERT INTO competition_seasons (competition_id, season_label)
           VALUES (%s, '2026-27') RETURNING id""",
        (competition,),
    ).fetchone()[0]
    team_a = connection.execute(
        """INSERT INTO teams (canonical_name, team_class)
           VALUES (%s, 'SENIOR_MEN') RETURNING id""",
        (f"M11 Team A {suffix}",),
    ).fetchone()[0]
    team_b = connection.execute(
        """INSERT INTO teams (canonical_name, team_class)
           VALUES (%s, 'SENIOR_MEN') RETURNING id""",
        (f"M11 Team B {suffix}",),
    ).fetchone()[0]
    cutoff = datetime.now(UTC)
    first = connection.execute(
        """INSERT INTO fixtures (
               competition_season_id, home_team_id, away_team_id, kickoff_at,
               fixture_status, stage_label
           ) VALUES (%s, %s, %s, %s, 'COMPLETED', 'SEMI_FINAL') RETURNING id""",
        (season, team_a, team_b, cutoff - timedelta(days=7)),
    ).fetchone()[0]
    second = connection.execute(
        """INSERT INTO fixtures (
               competition_season_id, home_team_id, away_team_id, kickoff_at,
               fixture_status, stage_label
           ) VALUES (%s, %s, %s, %s, 'SCHEDULED', 'SEMI_FINAL') RETURNING id""",
        (season, team_b, team_a, cutoff + timedelta(days=2)),
    ).fetchone()[0]
    connection.execute(
        """INSERT INTO fixture_results (
               fixture_id, home_score, away_score, result_finality, provider,
               provider_fixture_id, observed_at, normalizer_version, content_hash
           ) VALUES (%s, 2, 1, 'FINAL', 'm11-local-test', %s, %s,
                     'm11-local-test', %s)""",
        (
            first,
            f"result-{uuid4()}",
            cutoff - timedelta(days=6),
            f"result-hash-{uuid4()}",
        ),
    )
    service = ContextService(connection)
    service.persist_fixture_observation(
        fixture_id=first,
        observed_at=cutoff - timedelta(days=8),
        evidence_state="OBSERVED",
        source_tier="A_PRIMARY_AUTHORITY",
        source_provider="m11-local-test",
        competition_state=CompetitionState.FIRST_LEG,
        tie_id=f"tie-{suffix}",
        leg_number=1,
        away_goals_rule=False,
        neutral_venue_state=NeutralVenueState.FALSE,
        provenance={"provider_calls": 0},
    )
    service.persist_fixture_observation(
        fixture_id=second,
        observed_at=cutoff - timedelta(days=1),
        evidence_state="OBSERVED",
        source_tier="A_PRIMARY_AUTHORITY",
        source_provider="m11-local-test",
        competition_state=CompetitionState.SECOND_LEG,
        tie_id=f"tie-{suffix}",
        leg_number=2,
        away_goals_rule=False,
        neutral_venue_state=NeutralVenueState.FALSE,
        provenance={"provider_calls": 0},
    )
    return first, second, team_a, team_b, season, cutoff


def test_m11_migration_and_timestamp_safe_aggregate_perspective(connection) -> None:
    expected = {
        "fixture_context_observations",
        "manager_regime_observations",
        "fixture_weather_observations",
        "fixture_context_snapshots",
        "prediction_context_adjustments",
    }
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    }
    assert expected <= tables
    _, second, _, _, _, cutoff = seed_tie(connection)
    connection.execute(
        """INSERT INTO fixture_results (
               fixture_id, home_score, away_score, result_finality, provider,
               provider_fixture_id, observed_at, normalizer_version, content_hash
           ) VALUES (%s, 5, 0, 'FINAL', 'm11-local-test', %s, %s,
                     'm11-local-test', %s)""",
        (
            second,
            f"future-target-{uuid4()}",
            cutoff + timedelta(days=3),
            f"future-target-hash-{uuid4()}",
        ),
    )
    snapshot = ContextEngine(connection).build_snapshot(
        fixture_id=second,
        prediction_timestamp=cutoff,
        prediction_stage=PredictionStage.EARLY,
    )
    assert snapshot.competition_state is CompetitionState.SECOND_LEG
    assert snapshot.aggregate.state is AggregateState.AVAILABLE
    assert snapshot.aggregate.home_goals == 1
    assert snapshot.aggregate.away_goals == 2
    assert snapshot.aggregate.home_difference == -1
    assert snapshot.aggregate.away_difference == 1
    assert snapshot.aggregate.qualification_state is QualificationState.AWAY_LEADS


def test_first_leg_and_ordinary_league_do_not_fabricate_aggregate(connection) -> None:
    first, _, _, _, season, cutoff = seed_tie(connection)
    first_snapshot = ContextEngine(connection).build_snapshot(
        fixture_id=first,
        prediction_timestamp=cutoff - timedelta(days=7, hours=1),
    )
    assert first_snapshot.aggregate.state is AggregateState.FIRST_LEG
    assert first_snapshot.aggregate.home_goals is None
    suffix = str(uuid4())
    league = connection.execute(
        """INSERT INTO competitions (canonical_name, competition_type, is_official)
           VALUES (%s, 'DOMESTIC_LEAGUE', TRUE) RETURNING id""",
        (f"M11 League {suffix}",),
    ).fetchone()[0]
    league_season = connection.execute(
        """INSERT INTO competition_seasons (competition_id, season_label)
           VALUES (%s, '2026-27') RETURNING id""",
        (league,),
    ).fetchone()[0]
    teams = connection.execute(
        "SELECT home_team_id, away_team_id FROM fixtures WHERE id = %s", (first,)
    ).fetchone()
    fixture = connection.execute(
        """INSERT INTO fixtures (
               competition_season_id, home_team_id, away_team_id, kickoff_at
           ) VALUES (%s, %s, %s, %s) RETURNING id""",
        (league_season, teams[0], teams[1], cutoff + timedelta(days=3)),
    ).fetchone()[0]
    ordinary = ContextEngine(connection).build_snapshot(
        fixture_id=fixture, prediction_timestamp=cutoff
    )
    assert ordinary.competition_state is CompetitionState.REGULAR_LEAGUE
    assert ordinary.aggregate.state is AggregateState.NOT_APPLICABLE
    assert ordinary.aggregate.home_goals is None
    assert season != league_season

    unknown_competition = connection.execute(
        """INSERT INTO competitions (canonical_name, competition_type, is_official)
           VALUES (%s, 'CONTINENTAL_CLUB', TRUE) RETURNING id""",
        (f"M11 Unknown phase {suffix}",),
    ).fetchone()[0]
    unknown_season = connection.execute(
        """INSERT INTO competition_seasons (competition_id, season_label)
           VALUES (%s, '2026-27') RETURNING id""",
        (unknown_competition,),
    ).fetchone()[0]
    unknown_fixture = connection.execute(
        """INSERT INTO fixtures (
               competition_season_id, home_team_id, away_team_id, kickoff_at
           ) VALUES (%s, %s, %s, %s) RETURNING id""",
        (unknown_season, teams[0], teams[1], cutoff + timedelta(days=4)),
    ).fetchone()[0]
    unknown = ContextEngine(connection).build_snapshot(
        fixture_id=unknown_fixture, prediction_timestamp=cutoff
    )
    assert unknown.competition_state is CompetitionState.UNKNOWN


def test_adjacent_pressure_uses_official_cross_competition_schedule_only(connection) -> None:
    _, target, _, current_home, _, cutoff = seed_tie(connection)
    suffix = str(uuid4())
    opponent = connection.execute(
        """INSERT INTO teams (canonical_name, team_class)
           VALUES (%s, 'SENIOR_MEN') RETURNING id""",
        (f"M11 Pressure Opponent {suffix}",),
    ).fetchone()[0]

    def competition(name: str, *, official: bool) -> UUID:
        competition_id = connection.execute(
            """INSERT INTO competitions (
                   canonical_name, competition_type, tier, is_official
               ) VALUES (%s, 'DOMESTIC_LEAGUE', 1, %s) RETURNING id""",
            (name, official),
        ).fetchone()[0]
        return connection.execute(
            """INSERT INTO competition_seasons (competition_id, season_label)
               VALUES (%s, '2026-27') RETURNING id""",
            (competition_id,),
        ).fetchone()[0]

    official_season = competition(f"M11 Official {suffix}", official=True)
    friendly_season = competition(f"M11 Friendly {suffix}", official=False)
    previous = connection.execute(
        """INSERT INTO fixtures (
               competition_season_id, home_team_id, away_team_id, kickoff_at,
               fixture_status, created_at
           ) VALUES (%s, %s, %s, %s, 'COMPLETED', %s) RETURNING id""",
        (
            official_season,
            current_home,
            opponent,
            cutoff - timedelta(days=2),
            cutoff - timedelta(days=10),
        ),
    ).fetchone()[0]
    connection.execute(
        """INSERT INTO fixture_results (
               fixture_id, home_score, away_score, result_finality, provider,
               provider_fixture_id, observed_at, normalizer_version, content_hash
           ) VALUES (%s, 1, 0, 'FINAL', 'm11-local-test', %s, %s,
                     'm11-local-test', %s)""",
        (
            previous,
            f"pressure-result-{uuid4()}",
            cutoff - timedelta(days=1),
            f"pressure-result-hash-{uuid4()}",
        ),
    )
    connection.execute(
        """INSERT INTO fixtures (
               competition_season_id, home_team_id, away_team_id, kickoff_at,
               fixture_status, created_at
           ) VALUES (%s, %s, %s, %s, 'SCHEDULED', %s)""",
        (
            official_season,
            current_home,
            opponent,
            cutoff + timedelta(days=4),
            cutoff - timedelta(days=10),
        ),
    )
    connection.execute(
        """INSERT INTO fixtures (
               competition_season_id, home_team_id, away_team_id, kickoff_at,
               fixture_status, created_at
           ) VALUES (%s, %s, %s, %s, 'SCHEDULED', %s)""",
        (
            friendly_season,
            current_home,
            opponent,
            cutoff + timedelta(days=2, hours=12),
            cutoff - timedelta(days=10),
        ),
    )
    snapshot = ContextEngine(connection).build_snapshot(
        fixture_id=target, prediction_timestamp=cutoff
    )
    assert snapshot.home_pressure.days_since_previous_official == pytest.approx(4)
    assert snapshot.home_pressure.days_until_next_official == pytest.approx(2)
    assert snapshot.home_pressure.next_competition_tier == 1
    assert snapshot.home_pressure.official_fixture_count_14d == 3
    assert not snapshot.home_pressure.rotation_inferred


def test_manager_and_weather_future_observations_cannot_leak(connection) -> None:
    _, second, _, home, _, cutoff = seed_tie(connection)
    service = ContextService(connection)
    service.persist_manager_regime(
        team_id=home,
        manager_key="historical-manager",
        effective_from=cutoff - timedelta(days=300),
        observed_at=cutoff - timedelta(days=300),
        evidence_state="OBSERVED",
        source_tier="A_PRIMARY_AUTHORITY",
        source_provider="m11-local-test",
    )
    service.persist_manager_regime(
        team_id=home,
        manager_key="future-manager",
        effective_from=cutoff + timedelta(days=1),
        observed_at=cutoff + timedelta(days=1),
        evidence_state="OBSERVED",
        source_tier="A_PRIMARY_AUTHORITY",
        source_provider="m11-local-test",
    )
    service.persist_weather(
        fixture_id=second,
        observed_at=cutoff + timedelta(hours=1),
        forecast_for=cutoff + timedelta(days=2),
        evidence_state="OBSERVED",
        source_tier="B_STRUCTURED_PROVIDER",
        source_provider="m11-local-test",
        temperature_c=12,
    )
    snapshot = ContextEngine(connection).build_snapshot(
        fixture_id=second, prediction_timestamp=cutoff
    )
    assert snapshot.home_manager.manager_key == "historical-manager"
    assert snapshot.home_manager.state is ManagerRegimeState.ESTABLISHED
    assert snapshot.weather.state is WeatherState.WEATHER_BACKTEST_INELIGIBLE
    assert snapshot.weather.temperature_c is None


def test_context_snapshot_is_deterministic_append_only_and_pressure_is_objective(
    connection,
) -> None:
    _, second, _, _, _, cutoff = seed_tie(connection)
    engine = ContextEngine(connection)
    first = engine.build_snapshot(fixture_id=second, prediction_timestamp=cutoff)
    second_build = engine.build_snapshot(fixture_id=second, prediction_timestamp=cutoff)
    assert first.id == second_build.id
    assert first.content_hash == second_build.content_hash
    assert not first.home_pressure.rotation_inferred
    assert not first.away_pressure.rotation_inferred
    engine.persist(first)
    assert connection.execute(
        "SELECT count(*) FROM fixture_context_snapshots WHERE id = %s", (first.id,)
    ).fetchone() == (1,)
    ContextService(connection).persist_fixture_observation(
        fixture_id=second,
        observed_at=cutoff + timedelta(hours=1),
        evidence_state="OBSERVED",
        source_tier="A_PRIMARY_AUTHORITY",
        source_provider="m11-local-test",
        competition_state=CompetitionState.SECOND_LEG,
        tie_id=f"updated-{uuid4()}",
        leg_number=2,
        away_goals_rule=False,
        neutral_venue_state=NeutralVenueState.TRUE,
    )
    updated = engine.build_snapshot(
        fixture_id=second, prediction_timestamp=cutoff + timedelta(hours=1)
    )
    assert updated.id != first.id
    assert updated.neutral_venue_state is NeutralVenueState.TRUE
    with pytest.raises(errors.RaiseException, match="immutable"):
        connection.execute(
            "UPDATE fixture_context_snapshots SET context_quality = '{}' WHERE id = %s",
            (first.id,),
        )
    connection.rollback()


def test_new_context_prediction_link_preserves_baseline_prediction(connection) -> None:
    _, fixture, _, _, _, cutoff = seed_tie(connection)
    context = ContextEngine(connection).build_snapshot(
        fixture_id=fixture, prediction_timestamp=cutoff
    )
    ContextEngine(connection).persist(context)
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
             'features-v1.2.0-m11', 'data-v1.0.0', 'MODEL_BASIC', 'EARLY',
             '{}'::jsonb, '{}'::jsonb, '{}'::jsonb, %s, %s, 'm11-test', %s,
             'RESEARCH_ONLY')""",
        (
            artifact,
            cutoff - timedelta(days=1),
            f"training-{uuid4()}",
            f"report-{uuid4()}",
            f"report-hash-{uuid4()}",
            f"artifact-hash-{uuid4()}",
        ),
    )

    def prediction(home_probability: float) -> UUID:
        feature_id, prediction_id = uuid4(), uuid4()
        connection.execute(
            """INSERT INTO feature_snapshots (
                 id, fixture_id, prediction_timestamp, prediction_stage,
                 feature_schema_version, data_contract_version,
                 feature_configuration_version, data_class, feature_payload,
                 missingness_metadata, provenance_summary, feq_inputs, content_hash
               ) VALUES (
                 %s, %s, %s, 'EARLY', 'features-v1.2.0-m11', 'data-v1.0.0',
                 'feature-config-v1.0.0', 'MODEL_BASIC', '{}'::jsonb, '{}'::jsonb,
                 '{"provider_calls":0}'::jsonb, '{}'::jsonb, %s)""",
            (feature_id, fixture, cutoff, f"feature-{uuid4()}"),
        )
        connection.execute(
            """INSERT INTO prediction_snapshots (
                 id, prediction_snapshot_schema_version, fixture_id, feature_snapshot_id,
                 prediction_timestamp, prediction_stage, registry_role, model_artifact_id,
                 model_specification_version, raw_probabilities, raw_lambdas,
                 model_diagnostics, calibration_state, data_class, feq_snapshot,
                 content_hash, code_commit
               ) VALUES (
                 %s, 'prediction-v1', %s, %s, %s, 'EARLY', 'RESEARCH', %s,
                 'goal-model-v1', %s, '{"home":1.2,"away":1.0}'::jsonb,
                 '{}'::jsonb, 'UNAVAILABLE', 'MODEL_BASIC', '{}'::jsonb, %s,
                 'm11-test')""",
            (
                prediction_id,
                fixture,
                feature_id,
                cutoff,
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
        return prediction_id

    baseline = prediction(0.45)
    adjusted = prediction(0.46)
    link = ContextService(connection).persist_prediction_link(
        prediction_snapshot_id=adjusted,
        baseline_prediction_snapshot_id=baseline,
        context_snapshot_id=context.id,
        baseline_lambdas={"home": 1.2, "away": 1.0},
        adjusted_lambdas={"home": 1.2, "away": 1.0},
        log_intensity_adjustments={"neutral_venue": 0.0},
        ablation_state=AblationState.INSUFFICIENT_EVIDENCE,
    )
    assert connection.execute(
        "SELECT baseline_prediction_snapshot_id FROM prediction_context_adjustments WHERE id = %s",
        (link,),
    ).fetchone() == (baseline,)
    probabilities = connection.execute(
        "SELECT raw_probabilities FROM prediction_snapshots WHERE id = %s", (baseline,)
    ).fetchone()[0]
    assert float(probabilities["ONE_X_TWO"]["home"]) == 0.45
