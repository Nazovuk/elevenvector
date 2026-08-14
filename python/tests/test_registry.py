from __future__ import annotations

import socket
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid5

import pytest

from elevenvector_quantitative.features import (
    DATA_CONTRACT_VERSION,
    FEATURE_CONFIGURATION_VERSION,
    FEATURE_SCHEMA_VERSION,
    DataClass,
    FeatureSnapshot,
    PredictionStage,
)
from elevenvector_quantitative.goal_model import GoalModelVariant
from elevenvector_quantitative.market import MarketService
from elevenvector_quantitative.registry import (
    INSUFFICIENT_HISTORY_STATE,
    ArtifactStatus,
    CalibrationArtifact,
    CalibrationBundle,
    CalibrationDomain,
    CalibrationMethod,
    CalibrationState,
    CompatibilityError,
    EvidenceState,
    ModelArtifact,
    ProductionRegistryStatus,
    PromotionDecision,
    PromotionEvidence,
    RegistryAvailability,
    RegistryError,
    RegistryRole,
    SubgroupStatus,
    apply_calibrators,
    build_prediction_snapshot,
    evaluate_promotion,
    infer_with_artifact,
    model_artifact_from_m6,
    model_artifact_supports_feature_snapshot,
)
from elevenvector_quantitative.research import FittedGoalParameters

NAMESPACE = UUID("c130ed56-3c2a-4fae-947e-19f18537c617")
COMPETITION_ID = uuid5(NAMESPACE, "competition")
HOME_TEAM_ID = uuid5(NAMESPACE, "home")
AWAY_TEAM_ID = uuid5(NAMESPACE, "away")
FIXTURE_ID = uuid5(NAMESPACE, "fixture")
FEATURE_SNAPSHOT_ID = uuid5(NAMESPACE, "feature-snapshot")
NOW = datetime(2026, 8, 12, 12, tzinfo=UTC)


def model_artifact(
    *,
    status: ArtifactStatus = ArtifactStatus.RESEARCH_ONLY,
    fingerprint: str = "training-fingerprint",
    report_id: str = "report-hash",
    data_class: DataClass = DataClass.MODEL_BASIC,
) -> ModelArtifact:
    return ModelArtifact.create(
        model_variant=GoalModelVariant.DIXON_COLES,
        training_cutoff=NOW - timedelta(days=1),
        training_data_fingerprint=fingerprint,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        data_contract_version=DATA_CONTRACT_VERSION,
        data_class=data_class,
        prediction_stage=PredictionStage.EARLY,
        fitting_configuration={"goal_model_configuration_version": "goal-model-config-v1.0.0"},
        hyperparameters={"half_life_days": 90.0, "l2_penalty": 0.1},
        fitted_parameters={
            "competition_intercepts": {str(COMPETITION_ID): 0.15},
            "home_advantages": {str(COMPETITION_ID): 0.2},
            "attack": {str(HOME_TEAM_ID): 0.25, str(AWAY_TEAM_ID): -0.25},
            "defence": {str(HOME_TEAM_ID): -0.05, str(AWAY_TEAM_ID): 0.05},
            "rho": -0.05,
        },
        source_evaluation_report_id=report_id,
        source_evaluation_report_hash=report_id,
        code_commit="4d1cbd00d799854f52a2a151146e43cec94ab0d2",
        status=status,
        created_at=NOW,
    )


def feature_snapshot(
    *,
    data_class: DataClass = DataClass.MODEL_BASIC,
    feature_version: str = FEATURE_SCHEMA_VERSION,
    data_version: str = DATA_CONTRACT_VERSION,
) -> FeatureSnapshot:
    return FeatureSnapshot(
        fixture_id=FIXTURE_ID,
        prediction_timestamp=NOW,
        prediction_stage=PredictionStage.EARLY,
        feature_schema_version=feature_version,
        data_contract_version=data_version,
        feature_configuration_version=FEATURE_CONFIGURATION_VERSION,
        data_class=data_class,
        features={},
        missingness_metadata={},
        provenance_summary={"provider_calls": 0, "network_calls": 0},
        feq_inputs={"history": {"status": "AVAILABLE"}},
        content_hash="feature-content-hash",
    )


def calibrator(
    artifact: ModelArtifact,
    domain: CalibrationDomain,
    *,
    status: ArtifactStatus | None = None,
    evidence: EvidenceState = EvidenceState.SUFFICIENT,
) -> CalibrationArtifact:
    method = (
        CalibrationMethod.TEMPERATURE
        if domain is CalibrationDomain.ONE_X_TWO
        else CalibrationMethod.PLATT
    )
    parameters = (
        {"temperature": 1.2}
        if method is CalibrationMethod.TEMPERATURE
        else {"intercept": -0.1, "slope": 0.9}
    )
    return CalibrationArtifact.create(
        model_artifact=artifact,
        calibration_method=method,
        target_domain=domain,
        fitting_sample_fingerprint=f"oof-{domain.value}",
        calibration_configuration={"fit_source": "OOF_DEVELOPMENT_ONLY"},
        fitted_parameters=parameters,
        sample_count=1_200,
        evidence_state=evidence,
        status=status or artifact.status,
        created_at=NOW,
    )


def sufficient_evidence(artifact: ModelArtifact) -> PromotionEvidence:
    return PromotionEvidence(
        evaluation_report_id=artifact.source_evaluation_report_id,
        evaluation_report_hash=artifact.source_evaluation_report_hash,
        sample_sufficiency=EvidenceState.SUFFICIENT,
        final_holdout_sample_count=200,
        data_integrity_passed=True,
        proper_scoring_acceptable=True,
        calibration_acceptable=True,
        subgroup_status=SubgroupStatus.CLEAR,
        subgroup_warnings=(),
        cost_complexity_acceptable=True,
        scoring_deltas={"one_x_two_log_loss": -0.02, "brier": -0.01, "rps": -0.01},
        calibration_deltas={"ece": -0.01},
        cost_complexity_effect={"external_cost_gbp": 0.0},
    )


def test_model_artifact_identity_is_deterministic_and_content_sensitive() -> None:
    first = model_artifact()
    repeated = model_artifact()
    later_creation = replace(first, created_at=NOW + timedelta(days=1))
    different_data = model_artifact(fingerprint="different-training-fingerprint")
    assert first.id == repeated.id == later_creation.id
    assert first.artifact_hash == repeated.artifact_hash == later_creation.artifact_hash
    assert different_data.id != first.id
    assert different_data.artifact_hash != first.artifact_hash
    with pytest.raises(RegistryError, match="non-finite"):
        ModelArtifact.create(
            model_variant=GoalModelVariant.DIXON_COLES,
            training_cutoff=NOW,
            training_data_fingerprint="fingerprint",
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            data_contract_version=DATA_CONTRACT_VERSION,
            data_class=DataClass.MODEL_BASIC,
            prediction_stage=PredictionStage.EARLY,
            fitting_configuration={},
            hyperparameters={},
            fitted_parameters={"rho": float("nan")},
            source_evaluation_report_id="report",
            source_evaluation_report_hash="report",
            code_commit="commit",
            status=ArtifactStatus.RESEARCH_ONLY,
        )


def test_m6_bridge_preserves_insufficient_history_and_blocks_production() -> None:
    fitted = FittedGoalParameters(
        competition_intercepts={COMPETITION_ID: 0.1},
        home_advantages={COMPETITION_ID: 0.2},
        attack={HOME_TEAM_ID: 0.1, AWAY_TEAM_ID: -0.1},
        defence={HOME_TEAM_ID: -0.1, AWAY_TEAM_ID: 0.1},
        rho=-0.05,
        half_life_days=90,
        l2_penalty=0.1,
        training_cutoff=NOW - timedelta(days=1),
        iterations=600,
    )
    report = {
        "report_id": "insufficient-report",
        "dataset_fingerprint": "real-local-history",
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "data_contract_version": DATA_CONTRACT_VERSION,
        "model_specification_version": "goal-model-v1.0.0",
        "code_commit": "4d1cbd0",
        "sample_sufficiency_status": INSUFFICIENT_HISTORY_STATE,
        "status": "INSUFFICIENT_EVIDENCE",
        "final_holdout": {"sample_count": 0},
        "selected_candidate": None,
        "eligible_sample_count": 0,
        "shadow_activation": {
            "permission": "SHADOW_ONLY",
            "evidence_classification": "INSUFFICIENT_EVIDENCE_FOR_PRODUCTION",
            "canonical_sufficiency_state": INSUFFICIENT_HISTORY_STATE,
            "model_variant": GoalModelVariant.INDEPENDENT_POISSON.value,
            "prediction_stage": "EARLY",
            "data_class": DataClass.MODEL_DEGRADED.value,
            "fit_source": "CANONICAL_FINAL_RESULTS_PROVISIONAL",
            "fit_sample_count": 10,
            "m6_eligible_sample_count": 0,
            "provisional_hyperparameters": {
                "half_life_days": 90,
                "l2_penalty": 0.1,
            },
            "selection_basis": "CANONICAL_CONSERVATIVE_FIXED_CONFIG_NOT_PERFORMANCE_SELECTED",
            "calibration_state": "UNAVAILABLE",
            "unseen_fixture_scope_policy": "REJECT_INCOMPATIBLE_COMPETITION_OR_TEAM",
            "production_promotion_allowed": False,
            "performance_claimed": False,
        },
    }
    research = model_artifact_from_m6(
        report,
        fitted,
        model_variant=GoalModelVariant.DIXON_COLES,
        data_class=DataClass.MODEL_BASIC,
    )
    assert research.status is ArtifactStatus.RESEARCH_ONLY
    shadow = model_artifact_from_m6(
        report,
        fitted,
        model_variant=GoalModelVariant.INDEPENDENT_POISSON,
        data_class=DataClass.MODEL_DEGRADED,
        requested_status=ArtifactStatus.SHADOW_ELIGIBLE,
    )
    assert shadow.status is ArtifactStatus.SHADOW_ELIGIBLE
    assert shadow.fitting_configuration["permission"] == "SHADOW_ONLY"
    assert shadow.fitting_configuration["production_promotion_allowed"] is False
    assert shadow.fitting_configuration["calibration_state"] == "UNAVAILABLE"
    with pytest.raises(RegistryError, match=INSUFFICIENT_HISTORY_STATE):
        model_artifact_from_m6(
            report,
            fitted,
            model_variant=GoalModelVariant.DIXON_COLES,
            data_class=DataClass.MODEL_BASIC,
            requested_status=ArtifactStatus.PRODUCTION_ELIGIBLE,
        )


def test_m13_7_sufficient_m6_bridge_creates_only_strict_team_specific_shadow() -> None:
    fitted = FittedGoalParameters(
        competition_intercepts={COMPETITION_ID: 0.12},
        home_advantages={COMPETITION_ID: 0.18},
        attack={HOME_TEAM_ID: 0.22, AWAY_TEAM_ID: -0.22},
        defence={HOME_TEAM_ID: 0.08, AWAY_TEAM_ID: -0.08},
        rho=-0.04,
        half_life_days=30.0,
        l2_penalty=1.0,
        training_cutoff=NOW - timedelta(hours=1),
        iterations=600,
    )
    report = {
        "report_id": "m13-7-canonical-report",
        "dataset_fingerprint": "m13-7-full-dataset",
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "data_contract_version": DATA_CONTRACT_VERSION,
        "model_specification_version": "goal-model-v1.0.0",
        "code_commit": "m13-7-research-commit",
        "sample_sufficiency_status": "EVALUATED",
        "status": "OK",
        "final_holdout": {"sample_count": 40},
        "selected_candidate": {"half_life_days": 30.0, "l2_penalty": 1.0},
    }
    configuration = {
        "permission": "SHADOW_ONLY",
        "evidence_classification": "INSUFFICIENT_EVIDENCE_FOR_PRODUCTION",
        "canonical_sufficiency_state": "EVALUATED",
        "model_variant": GoalModelVariant.DIXON_COLES.value,
        "prediction_stage": PredictionStage.EARLY.value,
        "data_class": DataClass.MODEL_BASIC.value,
        "fit_source": "M6_ALL_ELIGIBLE_COMPLETED_RESULTS_PROSPECTIVE_REFIT",
        "fit_sample_count": 120,
        "m6_eligible_sample_count": 120,
        "fit_dataset_fingerprint": "m13-7-fit-dataset",
        "selected_hyperparameters": {"half_life_days": 30.0, "l2_penalty": 1.0},
        "selection_basis": "M6_DEVELOPMENT_FOLDS_FINAL_HOLDOUT_EXCLUDED_FROM_SELECTION",
        "calibration_state": "UNAVAILABLE",
        "unseen_fixture_scope_policy": "REJECT_INCOMPATIBLE_COMPETITION_OR_TEAM",
        "inference_scope": {
            "policy": "STRICT_FITTED_COMPETITION_AND_BOTH_TEAMS",
        },
        "route_kind": "DIXON_COLES_TEAM_SPECIFIC_STRICT",
        "route_label": "Dixon–Coles · Team-specific",
        "production_promotion_allowed": False,
        "performance_claimed": False,
    }
    first = model_artifact_from_m6(
        report,
        fitted,
        model_variant=GoalModelVariant.DIXON_COLES,
        data_class=DataClass.MODEL_BASIC,
        requested_status=ArtifactStatus.SHADOW_ELIGIBLE,
        shadow_configuration=configuration,
    )
    second = model_artifact_from_m6(
        report,
        fitted,
        model_variant=GoalModelVariant.DIXON_COLES,
        data_class=DataClass.MODEL_BASIC,
        requested_status=ArtifactStatus.SHADOW_ELIGIBLE,
        shadow_configuration=configuration,
    )
    assert first == second
    assert first.status is ArtifactStatus.SHADOW_ELIGIBLE
    assert first.training_data_fingerprint == "m13-7-fit-dataset"
    assert first.fitted_parameters["attack"] == {
        str(AWAY_TEAM_ID): -0.22,
        str(HOME_TEAM_ID): 0.22,
    }
    assert first.fitting_configuration["route_kind"] == ("DIXON_COLES_TEAM_SPECIFIC_STRICT")
    raw = apply_calibrators(
        infer_with_artifact(
            first,
            feature_snapshot(),
            competition_id=COMPETITION_ID,
            home_team_id=HOME_TEAM_ID,
            away_team_id=AWAY_TEAM_ID,
        ),
        first,
    )
    assert raw.state is CalibrationState.UNAVAILABLE
    assert raw.calibrated_probabilities is None
    with pytest.raises(CompatibilityError, match="both fixture teams"):
        infer_with_artifact(
            first,
            feature_snapshot(),
            competition_id=COMPETITION_ID,
            home_team_id=HOME_TEAM_ID,
            away_team_id=uuid5(NAMESPACE, "m13-7-unseen"),
        )
    with pytest.raises(RegistryError, match="governed M6 activation report"):
        model_artifact_from_m6(
            {key: value for key, value in report.items() if key != "shadow_activation"},
            fitted,
            model_variant=GoalModelVariant.INDEPENDENT_POISSON,
            data_class=DataClass.MODEL_DEGRADED,
            requested_status=ArtifactStatus.SHADOW_ELIGIBLE,
        )


def test_artifact_inference_requires_exact_feature_and_data_compatibility() -> None:
    artifact = model_artifact()
    result = infer_with_artifact(
        artifact,
        feature_snapshot(),
        competition_id=COMPETITION_ID,
        home_team_id=HOME_TEAM_ID,
        away_team_id=AWAY_TEAM_ID,
    )
    assert result.model_specification_version == artifact.model_specification_version
    assert result.lambda_home > result.lambda_away
    with pytest.raises(CompatibilityError, match="feature schema"):
        infer_with_artifact(
            artifact,
            feature_snapshot(feature_version="features-v1.2.0"),
            competition_id=COMPETITION_ID,
            home_team_id=HOME_TEAM_ID,
            away_team_id=AWAY_TEAM_ID,
        )
    with pytest.raises(CompatibilityError, match="data contract"):
        infer_with_artifact(
            artifact,
            feature_snapshot(data_version="data-v1.1.0"),
            competition_id=COMPETITION_ID,
            home_team_id=HOME_TEAM_ID,
            away_team_id=AWAY_TEAM_ID,
        )
    with pytest.raises(CompatibilityError, match="specification"):
        infer_with_artifact(
            replace(artifact, model_specification_version="goal-model-v9.0.0"),
            feature_snapshot(),
            competition_id=COMPETITION_ID,
            home_team_id=HOME_TEAM_ID,
            away_team_id=AWAY_TEAM_ID,
        )


def test_artifact_inference_is_identical_when_market_access_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    artifact = model_artifact()
    feature = feature_snapshot()
    inputs = {
        "competition_id": COMPETITION_ID,
        "home_team_id": HOME_TEAM_ID,
        "away_team_id": AWAY_TEAM_ID,
    }
    baseline = infer_with_artifact(artifact, feature, **inputs)

    def reject_market_access(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("market tables are unavailable during model inference")

    monkeypatch.setattr(MarketService, "latest_snapshots_for_fixture", reject_market_access)
    without_market_access = infer_with_artifact(artifact, feature, **inputs)

    assert without_market_access == baseline


def test_broad_evidence_reuses_identical_b3_inputs_without_downgrade() -> None:
    artifact = model_artifact(status=ArtifactStatus.SHADOW_ELIGIBLE)
    basic = feature_snapshot()
    broad = feature_snapshot(data_class=DataClass.MODEL_BROAD)
    assert model_artifact_supports_feature_snapshot(artifact, broad)

    basic_result = infer_with_artifact(
        artifact,
        basic,
        competition_id=COMPETITION_ID,
        home_team_id=HOME_TEAM_ID,
        away_team_id=AWAY_TEAM_ID,
    )
    broad_result = infer_with_artifact(
        artifact,
        broad,
        competition_id=COMPETITION_ID,
        home_team_id=HOME_TEAM_ID,
        away_team_id=AWAY_TEAM_ID,
    )
    assert broad_result.data_class is DataClass.MODEL_BROAD
    assert basic_result.lambda_home == broad_result.lambda_home
    assert basic_result.lambda_away == broad_result.lambda_away
    assert basic_result.one_x_two == broad_result.one_x_two
    assert basic_result.btts == broad_result.btts
    assert basic_result.over_under_2_5 == broad_result.over_under_2_5

    application = apply_calibrators(broad_result, artifact)
    snapshot = build_prediction_snapshot(
        feature_snapshot_id=FEATURE_SNAPSHOT_ID,
        feature_snapshot=broad,
        model_artifact=artifact,
        result=broad_result,
        calibration=application,
        calibrators=CalibrationBundle(),
        registry_role=RegistryRole.CHALLENGER,
        code_commit="m13-13-test",
    )
    assert snapshot.data_class is DataClass.MODEL_BROAD
    provenance = snapshot.model_diagnostics["evidence_compatibility"]
    assert provenance["artifact_data_class"] == "MODEL_BASIC"
    assert provenance["prediction_data_class"] == "MODEL_BROAD"
    assert provenance["supporting_football_evidence"] == ["shots", "possession", "passing"]
    assert provenance["supporting_evidence_consumed_by_model"] is False


def test_broad_compatibility_is_narrow_and_cannot_relabel_other_classes() -> None:
    broad_artifact = model_artifact(data_class=DataClass.MODEL_BROAD)
    assert not model_artifact_supports_feature_snapshot(broad_artifact, feature_snapshot())
    with pytest.raises(CompatibilityError, match="data class"):
        infer_with_artifact(
            broad_artifact,
            feature_snapshot(),
            competition_id=COMPETITION_ID,
            home_team_id=HOME_TEAM_ID,
            away_team_id=AWAY_TEAM_ID,
        )


def test_calibration_is_deterministic_coherent_and_model_coupled() -> None:
    artifact = model_artifact()
    result = infer_with_artifact(
        artifact,
        feature_snapshot(),
        competition_id=COMPETITION_ID,
        home_team_id=HOME_TEAM_ID,
        away_team_id=AWAY_TEAM_ID,
    )
    bundle = CalibrationBundle(
        one_x_two=calibrator(artifact, CalibrationDomain.ONE_X_TWO),
        btts=calibrator(artifact, CalibrationDomain.BTTS),
        over_2_5=calibrator(artifact, CalibrationDomain.OVER_2_5),
    )
    first = apply_calibrators(result, artifact, bundle)
    second = apply_calibrators(result, artifact, bundle)
    assert first == second
    assert first.state is CalibrationState.CALIBRATED
    assert first.raw_probabilities != first.calibrated_probabilities
    one_x_two = first.calibrated_probabilities["ONE_X_TWO"]
    assert sum(one_x_two.values()) == pytest.approx(1.0)
    for domain in ("BTTS", "OVER_2_5"):
        assert sum(first.calibrated_probabilities[domain].values()) == pytest.approx(1.0)
    other_model = model_artifact(fingerprint="retrained")
    with pytest.raises(CompatibilityError, match="different model artifact"):
        apply_calibrators(result, other_model, bundle)
    wrong_domain = replace(bundle.btts, target_domain=CalibrationDomain.OVER_2_5)
    with pytest.raises(CompatibilityError, match="target-domain"):
        apply_calibrators(result, artifact, CalibrationBundle(btts=wrong_domain))
    with pytest.raises(CompatibilityError, match="binary-only"):
        CalibrationArtifact.create(
            model_artifact=artifact,
            calibration_method=CalibrationMethod.PLATT,
            target_domain=CalibrationDomain.ONE_X_TWO,
            fitting_sample_fingerprint="bad",
            calibration_configuration={},
            fitted_parameters={"intercept": 0.0, "slope": 1.0},
            sample_count=100,
            evidence_state=EvidenceState.SUFFICIENT,
            status=ArtifactStatus.RESEARCH_ONLY,
        )
    insufficient = calibrator(
        artifact,
        CalibrationDomain.BTTS,
        evidence=EvidenceState.INSUFFICIENT_EVIDENCE,
    )
    assert insufficient.evidence_state is EvidenceState.INSUFFICIENT_EVIDENCE


def test_calibration_failure_is_explicit_and_preserves_raw_result() -> None:
    artifact = model_artifact()
    result = infer_with_artifact(
        artifact,
        feature_snapshot(),
        competition_id=COMPETITION_ID,
        home_team_id=HOME_TEAM_ID,
        away_team_id=AWAY_TEAM_ID,
    )
    invalid = replace(
        calibrator(artifact, CalibrationDomain.BTTS),
        fitted_parameters={"intercept": "invalid", "slope": 1.0},
    )
    application = apply_calibrators(result, artifact, CalibrationBundle(btts=invalid))
    assert application.state is CalibrationState.FAILED
    assert application.calibrated_probabilities is None
    assert application.raw_probabilities["BTTS"]["yes"] == result.btts.yes
    assert application.diagnostics


def test_prediction_snapshot_is_idempotent_raw_preserving_and_market_free() -> None:
    artifact = model_artifact(status=ArtifactStatus.SHADOW_ELIGIBLE)
    feature = feature_snapshot()
    result = infer_with_artifact(
        artifact,
        feature,
        competition_id=COMPETITION_ID,
        home_team_id=HOME_TEAM_ID,
        away_team_id=AWAY_TEAM_ID,
    )
    bundle = CalibrationBundle(btts=calibrator(artifact, CalibrationDomain.BTTS))
    application = apply_calibrators(result, artifact, bundle)
    first = build_prediction_snapshot(
        feature_snapshot_id=FEATURE_SNAPSHOT_ID,
        feature_snapshot=feature,
        model_artifact=artifact,
        result=result,
        calibration=application,
        calibrators=bundle,
        registry_role=RegistryRole.CHALLENGER,
        code_commit="4d1cbd0",
        created_at=NOW,
    )
    second = build_prediction_snapshot(
        feature_snapshot_id=FEATURE_SNAPSHOT_ID,
        feature_snapshot=feature,
        model_artifact=artifact,
        result=result,
        calibration=application,
        calibrators=bundle,
        registry_role=RegistryRole.CHALLENGER,
        code_commit="4d1cbd0",
        created_at=NOW + timedelta(days=1),
    )
    assert first.id == second.id
    assert first.content_hash == second.content_hash
    assert first.registry_role is RegistryRole.CHALLENGER
    assert first.raw_probabilities["BTTS"]["yes"] == result.btts.yes
    assert first.calibrated_probabilities["BTTS"]["yes"] != result.btts.yes
    serialized = str(asdict_without_created_at(first)).lower()
    for forbidden in ("odds", "market", "edge", "expected_value", "decision"):
        assert forbidden not in serialized


def test_shadow_artifact_runs_raw_without_calibrator_and_cannot_be_champion() -> None:
    artifact = model_artifact(status=ArtifactStatus.SHADOW_ELIGIBLE)
    feature = feature_snapshot()
    result = infer_with_artifact(
        artifact,
        feature,
        competition_id=COMPETITION_ID,
        home_team_id=HOME_TEAM_ID,
        away_team_id=AWAY_TEAM_ID,
    )
    application = apply_calibrators(result, artifact)
    assert application.state is CalibrationState.UNAVAILABLE
    challenger = build_prediction_snapshot(
        feature_snapshot_id=FEATURE_SNAPSHOT_ID,
        feature_snapshot=feature,
        model_artifact=artifact,
        result=result,
        calibration=application,
        calibrators=CalibrationBundle(),
        registry_role=RegistryRole.CHALLENGER,
        code_commit="m13-1-test",
    )
    assert challenger.registry_role is RegistryRole.CHALLENGER
    assert challenger.calibrated_probabilities is None
    with pytest.raises(CompatibilityError, match="production-eligible"):
        build_prediction_snapshot(
            feature_snapshot_id=FEATURE_SNAPSHOT_ID,
            feature_snapshot=feature,
            model_artifact=artifact,
            result=result,
            calibration=application,
            calibrators=CalibrationBundle(),
            registry_role=RegistryRole.CHAMPION,
            code_commit="m13-1-test",
        )


def asdict_without_created_at(snapshot) -> dict[str, object]:
    return {key: value for key, value in snapshot.__dict__.items() if key != "created_at"}


def test_promotion_uses_all_gates_and_requires_explicit_approval() -> None:
    challenger = model_artifact(status=ArtifactStatus.PRODUCTION_ELIGIBLE)
    evidence = sufficient_evidence(challenger)
    needs_review = evaluate_promotion(challenger, None, evidence)
    approved = evaluate_promotion(
        challenger,
        None,
        evidence,
        approved_by="synthetic-test-governor",
        approved_at=NOW,
    )
    assert needs_review.decision is PromotionDecision.REQUIRES_REVIEW
    assert approved.decision is PromotionDecision.APPROVED
    assert approved.approved_at == NOW
    missing_holdout = evaluate_promotion(
        challenger,
        None,
        replace(evidence, final_holdout_sample_count=0),
        approved_by="synthetic-test-governor",
    )
    subgroup_blocked = evaluate_promotion(
        challenger,
        None,
        replace(evidence, subgroup_status=SubgroupStatus.BLOCKING),
        approved_by="synthetic-test-governor",
    )
    assert missing_holdout.decision is PromotionDecision.REJECTED
    assert "holdout" in missing_holdout.decision_reason
    assert subgroup_blocked.decision is PromotionDecision.REJECTED
    assert "subgroup" in subgroup_blocked.decision_reason


def test_current_insufficient_evidence_can_never_create_production_champion() -> None:
    research = model_artifact(status=ArtifactStatus.RESEARCH_ONLY)
    evidence = replace(
        sufficient_evidence(research),
        sample_sufficiency=EvidenceState.INSUFFICIENT_EVIDENCE,
        final_holdout_sample_count=0,
    )
    record = evaluate_promotion(
        research,
        None,
        evidence,
        approved_by="must-not-override-evidence",
    )
    empty = ProductionRegistryStatus(
        RegistryAvailability.NO_CHAMPION,
        "INSUFFICIENT_EVIDENCE: no production-eligible artifact has been promoted",
        None,
    )
    assert record.decision is PromotionDecision.REJECTED
    assert INSUFFICIENT_HISTORY_STATE in record.decision_reason
    assert empty.availability is RegistryAvailability.NO_CHAMPION


def test_registry_math_has_no_network_or_credential_dependency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("M7 registry must remain local-only")

    monkeypatch.setattr(socket, "socket", forbidden)
    artifact = model_artifact()
    result = infer_with_artifact(
        artifact,
        feature_snapshot(),
        competition_id=COMPETITION_ID,
        home_team_id=HOME_TEAM_ID,
        away_team_id=AWAY_TEAM_ID,
    )
    application = apply_calibrators(result, artifact)
    assert application.state is CalibrationState.UNAVAILABLE
