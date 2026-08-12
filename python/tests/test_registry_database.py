from __future__ import annotations

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import errors

from elevenvector_quantitative.features import (
    DATA_CONTRACT_VERSION,
    FEATURE_CONFIGURATION_VERSION,
    FEATURE_SCHEMA_VERSION,
    DataClass,
    FeatureSnapshot,
    PredictionStage,
)
from elevenvector_quantitative.goal_model import GoalModelVariant
from elevenvector_quantitative.registry import (
    ArtifactStatus,
    CalibrationArtifact,
    CalibrationBundle,
    CalibrationDomain,
    CalibrationMethod,
    CompatibilityError,
    EvidenceState,
    ModelArtifact,
    PromotionDecision,
    PromotionEvidence,
    RegistryAvailability,
    RegistryRole,
    RegistryService,
    SubgroupStatus,
    apply_calibrators,
    build_prediction_snapshot,
    evaluate_promotion,
    infer_with_artifact,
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


def seed_feature_snapshot(
    connection: DatabaseConnection,
) -> tuple[UUID, UUID, UUID, UUID, FeatureSnapshot]:
    suffix = str(uuid4())
    competition_id = connection.execute(
        """
        INSERT INTO competitions (canonical_name, association_code, competition_type)
        VALUES (%s, 'GB', 'DOMESTIC_LEAGUE') RETURNING id
        """,
        (f"M7 Registry League {suffix}",),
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
        VALUES (%s, 'GB', 'SENIOR_MEN') RETURNING id
        """,
        (f"M7 Home {suffix}",),
    ).fetchone()[0]
    away_team_id = connection.execute(
        """
        INSERT INTO teams (canonical_name, country_code, team_class)
        VALUES (%s, 'GB', 'SENIOR_MEN') RETURNING id
        """,
        (f"M7 Away {suffix}",),
    ).fetchone()[0]
    prediction_time = datetime.now(UTC) - timedelta(minutes=5)
    fixture_id = connection.execute(
        """
        INSERT INTO fixtures (
            competition_season_id, home_team_id, away_team_id, kickoff_at, fixture_status
        ) VALUES (%s, %s, %s, %s, 'SCHEDULED') RETURNING id
        """,
        (season_id, home_team_id, away_team_id, prediction_time + timedelta(hours=2)),
    ).fetchone()[0]
    feature_hash = f"m7-feature-{suffix}"
    feature_snapshot_id = connection.execute(
        """
        INSERT INTO feature_snapshots (
            fixture_id, prediction_timestamp, prediction_stage, feature_schema_version,
            data_contract_version, feature_configuration_version, data_class,
            feature_payload, missingness_metadata, provenance_summary, feq_inputs, content_hash
        ) VALUES (
            %s, %s, 'EARLY', %s, %s, %s, 'MODEL_BASIC', '{}'::jsonb, '{}'::jsonb,
            '{"provider_calls": 0, "network_calls": 0}'::jsonb,
            '{"history": {"status": "AVAILABLE"}}'::jsonb, %s
        ) RETURNING id
        """,
        (
            fixture_id,
            prediction_time,
            FEATURE_SCHEMA_VERSION,
            DATA_CONTRACT_VERSION,
            FEATURE_CONFIGURATION_VERSION,
            feature_hash,
        ),
    ).fetchone()[0]
    connection.commit()
    snapshot = FeatureSnapshot(
        fixture_id=fixture_id,
        prediction_timestamp=prediction_time,
        prediction_stage=PredictionStage.EARLY,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        data_contract_version=DATA_CONTRACT_VERSION,
        feature_configuration_version=FEATURE_CONFIGURATION_VERSION,
        data_class=DataClass.MODEL_BASIC,
        features={},
        missingness_metadata={},
        provenance_summary={"provider_calls": 0, "network_calls": 0},
        feq_inputs={"history": {"status": "AVAILABLE"}},
        content_hash=feature_hash,
    )
    return competition_id, home_team_id, away_team_id, feature_snapshot_id, snapshot


def model_artifact(
    competition_id: UUID,
    home_team_id: UUID,
    away_team_id: UUID,
    *,
    status: ArtifactStatus,
    report_id: str,
    fingerprint: str,
) -> ModelArtifact:
    return ModelArtifact.create(
        model_variant=GoalModelVariant.DIXON_COLES,
        training_cutoff=datetime.now(UTC) - timedelta(days=1),
        training_data_fingerprint=fingerprint,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        data_contract_version=DATA_CONTRACT_VERSION,
        data_class=DataClass.MODEL_BASIC,
        prediction_stage=PredictionStage.EARLY,
        fitting_configuration={"goal_model_configuration_version": "goal-model-config-v1.0.0"},
        hyperparameters={"half_life_days": 90.0, "l2_penalty": 0.1},
        fitted_parameters={
            "competition_intercepts": {str(competition_id): 0.1},
            "home_advantages": {str(competition_id): 0.2},
            "attack": {str(home_team_id): 0.15, str(away_team_id): -0.15},
            "defence": {str(home_team_id): -0.05, str(away_team_id): 0.05},
            "rho": -0.04,
        },
        source_evaluation_report_id=report_id,
        source_evaluation_report_hash=report_id,
        code_commit="m7-database-test",
        status=status,
    )


def calibration_artifact(
    model: ModelArtifact,
    domain: CalibrationDomain,
) -> CalibrationArtifact:
    method = (
        CalibrationMethod.TEMPERATURE
        if domain is CalibrationDomain.ONE_X_TWO
        else CalibrationMethod.PLATT
    )
    parameters = (
        {"temperature": 1.1}
        if method is CalibrationMethod.TEMPERATURE
        else {"intercept": -0.1, "slope": 0.95}
    )
    return CalibrationArtifact.create(
        model_artifact=model,
        calibration_method=method,
        target_domain=domain,
        fitting_sample_fingerprint=f"m7-oof-{domain.value}-{model.artifact_hash}",
        calibration_configuration={"fit_source": "OOF_DEVELOPMENT_ONLY"},
        fitted_parameters=parameters,
        sample_count=1_200,
        evidence_state=EvidenceState.SUFFICIENT,
        status=model.status,
    )


def qualifying_evidence(model: ModelArtifact) -> PromotionEvidence:
    return PromotionEvidence(
        evaluation_report_id=model.source_evaluation_report_id,
        evaluation_report_hash=model.source_evaluation_report_hash,
        sample_sufficiency=EvidenceState.SUFFICIENT,
        final_holdout_sample_count=200,
        data_integrity_passed=True,
        proper_scoring_acceptable=True,
        calibration_acceptable=True,
        subgroup_status=SubgroupStatus.CLEAR,
        subgroup_warnings=(),
        cost_complexity_acceptable=True,
        scoring_deltas={"log_loss": -0.02, "brier": -0.01, "rps": -0.01},
        calibration_deltas={"ece": -0.01},
        cost_complexity_effect={"external_cost_gbp": 0.0},
    )


def test_m7_migration_chain_artifacts_and_calibrators_are_immutable(
    connection: DatabaseConnection,
) -> None:
    expected_tables = {
        "model_artifacts",
        "calibration_artifacts",
        "promotion_records",
        "champion_assignments",
        "prediction_snapshots",
    }
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    }
    migrations = connection.execute(
        "SELECT version FROM schema_migrations ORDER BY version"
    ).fetchall()
    triggers = {
        row[0]
        for row in connection.execute(
            """
            SELECT tgname FROM pg_trigger
            WHERE NOT tgisinternal AND tgrelid IN (
                'model_artifacts'::regclass,
                'calibration_artifacts'::regclass,
                'champion_assignments'::regclass,
                'prediction_snapshots'::regclass
            )
            """
        ).fetchall()
    }
    assert expected_tables <= tables
    assert migrations[-1] == ("0005_m7_model_registry.sql",)
    assert {
        "model_artifacts_immutable",
        "calibration_artifacts_immutable",
        "calibration_artifacts_compatibility",
        "champion_assignments_compatibility",
        "prediction_snapshots_compatibility",
    } <= triggers

    competition, home, away, _feature_id, _snapshot = seed_feature_snapshot(connection)
    service = RegistryService(connection)
    first = model_artifact(
        competition,
        home,
        away,
        status=ArtifactStatus.RESEARCH_ONLY,
        report_id="m7-research-report",
        fingerprint="m7-training-a",
    )
    stored = service.register_challenger(first)
    repeated = service.register_challenger(first)
    different = service.register_challenger(
        model_artifact(
            competition,
            home,
            away,
            status=ArtifactStatus.RESEARCH_ONLY,
            report_id="m7-research-report",
            fingerprint="m7-training-b",
        )
    )
    research_calibrator = service.register_calibration_artifact(
        calibration_artifact(first, CalibrationDomain.BTTS)
    )
    connection.commit()
    assert stored.id == repeated.id
    assert different.id != stored.id
    assert research_calibrator.compatible_model_artifact_id == first.id

    with pytest.raises(errors.RaiseException, match="immutable"):
        connection.execute(
            "UPDATE model_artifacts SET fitted_parameters = '{}'::jsonb WHERE id = %s",
            (first.id,),
        )
    connection.rollback()
    with pytest.raises(errors.RaiseException, match="immutable"):
        connection.execute(
            "DELETE FROM calibration_artifacts WHERE id = %s", (research_calibrator.id,)
        )
    connection.rollback()

    with pytest.raises(CompatibilityError, match="model specification"):
        service.register_calibration_artifact(
            replace(
                research_calibrator,
                id=uuid4(),
                artifact_hash=f"incompatible-{uuid4()}",
                compatible_model_specification_version="goal-model-v9.0.0",
            )
        )


def test_governed_promotion_history_rollback_and_snapshot_immutability(
    connection: DatabaseConnection,
) -> None:
    competition, home, away, feature_id, feature = seed_feature_snapshot(connection)
    provider_requests_before = connection.execute(
        "SELECT count(*) FROM provider_requests"
    ).fetchone()[0]
    service = RegistryService(connection)
    first = service.register_model_artifact(
        model_artifact(
            competition,
            home,
            away,
            status=ArtifactStatus.PRODUCTION_ELIGIBLE,
            report_id=f"m7-qualified-a-{uuid4()}",
            fingerprint="m7-qualified-training-a",
        )
    )
    first_btts = service.register_calibration_artifact(
        calibration_artifact(first, CalibrationDomain.BTTS)
    )
    first_bundle = CalibrationBundle(btts=first_btts)
    first_record = service.register_promotion_record(
        evaluate_promotion(
            first,
            None,
            qualifying_evidence(first),
            approved_by="m7-synthetic-governor",
        )
    )
    assert first_record.decision is PromotionDecision.APPROVED
    connection.commit()
    with pytest.raises(errors.RaiseException, match="O/U champion calibrator"):
        connection.execute(
            """
            INSERT INTO champion_assignments (
                id, data_class, prediction_stage, model_artifact_id,
                btts_calibration_artifact_id, over_2_5_calibration_artifact_id,
                promotion_record_id, event_type, reason, effective_from, assigned_by,
                registry_policy_version, event_hash
            ) VALUES (
                %s, 'MODEL_BASIC', 'EARLY', %s, %s, %s, %s, 'PROMOTION',
                'must reject domain reuse', %s, 'm7-test', 'registry-policy-v1.0.0', %s
            )
            """,
            (
                uuid4(),
                first.id,
                first_btts.id,
                first_btts.id,
                first_record.id,
                feature.prediction_timestamp - timedelta(minutes=2),
                f"wrong-domain-{uuid4()}",
            ),
        )
    connection.rollback()
    first_assignment = service.promote(
        first_record,
        data_class=DataClass.MODEL_BASIC,
        prediction_stage=PredictionStage.EARLY,
        calibrators=first_bundle,
        effective_from=feature.prediction_timestamp - timedelta(minutes=1),
    )
    connection.commit()

    raw = infer_with_artifact(
        first,
        feature,
        competition_id=competition,
        home_team_id=home,
        away_team_id=away,
    )
    calibrated = apply_calibrators(raw, first, first_bundle)
    historical = build_prediction_snapshot(
        feature_snapshot_id=feature_id,
        feature_snapshot=feature,
        model_artifact=first,
        result=raw,
        calibration=calibrated,
        calibrators=first_bundle,
        registry_role=RegistryRole.CHAMPION,
        code_commit="m7-database-test",
    )
    persisted = service.persist_prediction_snapshot(historical)
    repeated = service.persist_prediction_snapshot(historical)
    connection.commit()
    assert persisted.id == repeated.id
    assert persisted.raw_probabilities["BTTS"] != persisted.calibrated_probabilities["BTTS"]

    second = service.register_model_artifact(
        model_artifact(
            competition,
            home,
            away,
            status=ArtifactStatus.PRODUCTION_ELIGIBLE,
            report_id=f"m7-qualified-b-{uuid4()}",
            fingerprint="m7-qualified-training-b",
        )
    )
    second_record = service.register_promotion_record(
        evaluate_promotion(
            second,
            first,
            qualifying_evidence(second),
            approved_by="m7-synthetic-governor",
        )
    )
    second_assignment = service.promote(
        second_record,
        data_class=DataClass.MODEL_BASIC,
        prediction_stage=PredictionStage.EARLY,
        effective_from=feature.prediction_timestamp + timedelta(minutes=1),
    )
    connection.commit()
    unchanged = service.get_prediction_snapshot(historical.id)
    assert unchanged.model_artifact_id == first.id
    assert unchanged.content_hash == historical.content_hash
    with pytest.raises(errors.RaiseException, match="immutable"):
        connection.execute(
            "UPDATE prediction_snapshots SET registry_role = 'CHALLENGER' WHERE id = %s",
            (historical.id,),
        )
    connection.rollback()

    rollback = service.rollback_champion(
        DataClass.MODEL_BASIC,
        PredictionStage.EARLY,
        assigned_by="m7-synthetic-governor",
        reason="synthetic rollback proof",
        effective_from=feature.prediction_timestamp + timedelta(minutes=2),
    )
    connection.commit()
    active = service.active_champion(
        DataClass.MODEL_BASIC,
        PredictionStage.EARLY,
        as_of=feature.prediction_timestamp + timedelta(minutes=3),
    )
    history = service.champion_history(DataClass.MODEL_BASIC, PredictionStage.EARLY)
    assert first_assignment.model_artifact_id == first.id
    assert second_assignment.model_artifact_id == second.id
    assert rollback.model_artifact_id == first.id
    assert active.assignment.model_artifact_id == first.id
    assert len(history) == 3
    assert (
        connection.execute("SELECT count(*) FROM provider_requests").fetchone()[0]
        == provider_requests_before
    )
    with pytest.raises(errors.RaiseException, match="immutable"):
        connection.execute(
            "UPDATE promotion_records SET decision_reason = 'rewritten' WHERE id = %s",
            (first_record.id,),
        )
    connection.rollback()
    with pytest.raises(errors.RaiseException, match="immutable"):
        connection.execute("DELETE FROM champion_assignments WHERE id = %s", (rollback.id,))
    connection.rollback()


def test_insufficient_evidence_keeps_default_route_empty_and_schema_has_no_markets(
    connection: DatabaseConnection,
) -> None:
    competition, home, away, _feature_id, _feature = seed_feature_snapshot(connection)
    service = RegistryService(connection)
    research = service.register_challenger(
        model_artifact(
            competition,
            home,
            away,
            status=ArtifactStatus.RESEARCH_ONLY,
            report_id=f"m7-insufficient-{uuid4()}",
            fingerprint="m7-insufficient-real-history",
        )
    )
    evidence = replace(
        qualifying_evidence(research),
        sample_sufficiency=EvidenceState.INSUFFICIENT_EVIDENCE,
        final_holdout_sample_count=0,
    )
    rejected = service.register_promotion_record(
        evaluate_promotion(
            research,
            None,
            evidence,
            approved_by="cannot-override-insufficient-evidence",
        )
    )
    connection.commit()
    empty = service.active_champion(DataClass.MODEL_DEGRADED, PredictionStage.EARLY)
    columns = {
        row[0]
        for row in connection.execute(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'prediction_snapshots'
            """
        ).fetchall()
    }
    assert rejected.decision is PromotionDecision.REJECTED
    assert empty.availability is RegistryAvailability.NO_CHAMPION
    assert "INSUFFICIENT_EVIDENCE" in empty.reason
    assert {"odds", "market_edge", "expected_value", "decision_status"}.isdisjoint(columns)
