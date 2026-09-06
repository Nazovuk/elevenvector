"""M7 immutable model registry, calibration, promotion and prediction snapshots.

The module is deliberately local-only.  It contains no provider, HTTP,
credential, market, decision or AI integration.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4, uuid5

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .features import DataClass, FeatureEngine, FeatureSnapshot, PredictionStage
from .finite_support import FINITE_SUPPORT_POLICY_VERSION
from .goal_model import (
    GOAL_MODEL_CONFIGURATION_VERSION,
    GOAL_MODEL_SPECIFICATION_VERSION,
    GoalModelInput,
    GoalModelResult,
    GoalModelVariant,
    ModelDiagnosticCode,
    infer_goal_model,
)
from .research import (
    FittedGoalParameters,
    ForecastDiagnostic,
    GoalHyperparameterCandidate,
    PlattCalibrator,
    ResearchDatasetBuilder,
    TemperatureCalibrator,
    build_evaluation_report,
    build_shadow_activation_report,
    build_walk_forward_plan,
    canonical_shadow_candidate_grid,
    dataset_fingerprint,
    fit_provisional_shadow_goal_parameters,
    fit_selected_shadow_goal_parameters,
    forecast_differentiation,
    provisional_shadow_fit_samples,
    team_effect_diagnostics,
    write_evaluation_report,
)

MODEL_ARTIFACT_SCHEMA_VERSION = "model-artifact-v1.0.0"
CALIBRATION_ARTIFACT_SCHEMA_VERSION = "calibration-artifact-v1.0.0"
REGISTRY_POLICY_VERSION = "registry-policy-v1.0.0"
PROMOTION_POLICY_VERSION = "promotion-policy-v1.0.0"
PREDICTION_SNAPSHOT_SCHEMA_VERSION = "prediction-snapshot-v1.0.0"
BROAD_EVIDENCE_COMPATIBILITY_POLICY_VERSION = "broad-evidence-compatibility-v1.0.0"
ARTIFACT_NAMESPACE = UUID("7c9304d7-940e-508a-80dd-a307cd10efca")
PROBABILITY_TOLERANCE = 1e-10
INSUFFICIENT_HISTORY_STATE = "INSUFFICIENT_REAL_HISTORY_FOR_MODEL_SELECTION"
TEAM_SPECIFIC_SHADOW_ROUTE = "DIXON_COLES_TEAM_SPECIFIC_STRICT"
M13_7_TEAM_SPECIFIC_ARTIFACT_ID = UUID("b1c1b69d-aa71-5747-8964-cdcf3438d2b0")


class RegistryError(ValueError):
    """Base class for explicit registry boundary failures."""


class CompatibilityError(RegistryError):
    """An artifact, feature snapshot or calibrator is not compatible."""


class PromotionError(RegistryError):
    """A governed champion operation is invalid."""


class ArtifactStatus(StrEnum):
    RESEARCH_ONLY = "RESEARCH_ONLY"
    SHADOW_ELIGIBLE = "SHADOW_ELIGIBLE"
    PRODUCTION_ELIGIBLE = "PRODUCTION_ELIGIBLE"
    RETIRED = "RETIRED"


class EvidenceState(StrEnum):
    SUFFICIENT = "SUFFICIENT"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class CalibrationMethod(StrEnum):
    PLATT = "PLATT"
    TEMPERATURE = "TEMPERATURE"


class CalibrationDomain(StrEnum):
    ONE_X_TWO = "ONE_X_TWO"
    BTTS = "BTTS"
    OVER_2_5 = "OVER_2_5"


class ProbabilitySemantics(StrEnum):
    MULTICLASS_1X2_SIMPLEX = "MULTICLASS_1X2_SIMPLEX"
    BINARY_YES_NO = "BINARY_YES_NO"


class CalibrationState(StrEnum):
    UNAVAILABLE = "UNAVAILABLE"
    PARTIAL = "PARTIAL"
    CALIBRATED = "CALIBRATED"
    FAILED = "FAILED"


class RegistryRole(StrEnum):
    CHAMPION = "CHAMPION"
    CHALLENGER = "CHALLENGER"
    RESEARCH = "RESEARCH"


class PromotionDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    REQUIRES_REVIEW = "REQUIRES_REVIEW"


class SubgroupStatus(StrEnum):
    CLEAR = "CLEAR"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    BLOCKING = "BLOCKING"


class ChampionEventType(StrEnum):
    PROMOTION = "PROMOTION"
    ROLLBACK = "ROLLBACK"
    CLEAR = "CLEAR"


class RegistryAvailability(StrEnum):
    ACTIVE_CHAMPION = "ACTIVE_CHAMPION"
    NO_CHAMPION = "NO_CHAMPION"


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _content_hash(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _content_id(prefix: str, digest: str) -> UUID:
    return uuid5(ARTIFACT_NAMESPACE, f"{prefix}:{digest}")


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise RegistryError("registry timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _validate_json_numbers(value: object, path: str = "payload") -> None:
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise RegistryError(f"{path} contains a non-finite number")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise RegistryError(f"{path} must use string JSON keys")
            _validate_json_numbers(item, f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _validate_json_numbers(item, f"{path}[{index}]")
        return
    raise RegistryError(f"{path} contains a non-JSON value: {type(value).__name__}")


def _validate_probability(value: float, label: str) -> None:
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise RegistryError(f"{label} must be finite and within [0, 1]")


def _validate_simplex(values: tuple[float, float, float], label: str) -> None:
    for index, value in enumerate(values):
        _validate_probability(value, f"{label}[{index}]")
    if abs(math.fsum(values) - 1.0) > PROBABILITY_TOLERANCE:
        raise RegistryError(f"{label} must sum to one")


def _validate_binary(yes: float, no: float, label: str) -> None:
    _validate_probability(yes, f"{label}.yes")
    _validate_probability(no, f"{label}.no")
    if abs(yes + no - 1.0) > PROBABILITY_TOLERANCE:
        raise RegistryError(f"{label} must contain complementary probabilities")


@dataclass(frozen=True)
class ModelArtifact:
    id: UUID
    model_specification_version: str
    model_variant: GoalModelVariant
    training_cutoff: datetime
    training_data_fingerprint: str
    feature_schema_version: str
    data_contract_version: str
    data_class: DataClass
    prediction_stage: PredictionStage
    fitting_configuration: dict[str, Any]
    hyperparameters: dict[str, Any]
    fitted_parameters: dict[str, Any]
    source_evaluation_report_id: str
    source_evaluation_report_hash: str
    code_commit: str
    artifact_hash: str
    status: ArtifactStatus
    artifact_schema_version: str = MODEL_ARTIFACT_SCHEMA_VERSION
    created_at: datetime | None = None

    def identity_content(self) -> dict[str, Any]:
        return {
            "artifact_schema_version": self.artifact_schema_version,
            "model_specification_version": self.model_specification_version,
            "model_variant": self.model_variant.value,
            "training_cutoff": _utc(self.training_cutoff).isoformat(),
            "training_data_fingerprint": self.training_data_fingerprint,
            "feature_schema_version": self.feature_schema_version,
            "data_contract_version": self.data_contract_version,
            "data_class": self.data_class.value,
            "prediction_stage": self.prediction_stage.value,
            "fitting_configuration": self.fitting_configuration,
            "hyperparameters": self.hyperparameters,
            "fitted_parameters": self.fitted_parameters,
            "source_evaluation_report_id": self.source_evaluation_report_id,
            "source_evaluation_report_hash": self.source_evaluation_report_hash,
            "code_commit": self.code_commit,
            "status": self.status.value,
        }

    @classmethod
    def create(
        cls,
        *,
        model_variant: GoalModelVariant,
        training_cutoff: datetime,
        training_data_fingerprint: str,
        feature_schema_version: str,
        data_contract_version: str,
        data_class: DataClass,
        prediction_stage: PredictionStage,
        fitting_configuration: dict[str, Any],
        hyperparameters: dict[str, Any],
        fitted_parameters: dict[str, Any],
        source_evaluation_report_id: str,
        source_evaluation_report_hash: str,
        code_commit: str,
        status: ArtifactStatus,
        model_specification_version: str = GOAL_MODEL_SPECIFICATION_VERSION,
        created_at: datetime | None = None,
    ) -> ModelArtifact:
        for label, value in (
            ("training_data_fingerprint", training_data_fingerprint),
            ("feature_schema_version", feature_schema_version),
            ("data_contract_version", data_contract_version),
            ("source_evaluation_report_id", source_evaluation_report_id),
            ("source_evaluation_report_hash", source_evaluation_report_hash),
            ("code_commit", code_commit),
        ):
            if not value.strip():
                raise RegistryError(f"{label} must be non-empty")
        for payload in (fitting_configuration, hyperparameters, fitted_parameters):
            _validate_json_numbers(payload)
        provisional = cls(
            id=UUID(int=0),
            model_specification_version=model_specification_version,
            model_variant=model_variant,
            training_cutoff=_utc(training_cutoff),
            training_data_fingerprint=training_data_fingerprint,
            feature_schema_version=feature_schema_version,
            data_contract_version=data_contract_version,
            data_class=data_class,
            prediction_stage=prediction_stage,
            fitting_configuration=fitting_configuration,
            hyperparameters=hyperparameters,
            fitted_parameters=fitted_parameters,
            source_evaluation_report_id=source_evaluation_report_id,
            source_evaluation_report_hash=source_evaluation_report_hash,
            code_commit=code_commit,
            artifact_hash="",
            status=status,
            created_at=_utc(created_at) if created_at else None,
        )
        digest = _content_hash(provisional.identity_content())
        return cls(
            **{
                **asdict(provisional),
                "id": _content_id("model", digest),
                "artifact_hash": digest,
            }
        )


@dataclass(frozen=True)
class CalibrationArtifact:
    id: UUID
    calibration_method: CalibrationMethod
    target_domain: CalibrationDomain
    probability_semantics: ProbabilitySemantics
    compatible_model_artifact_id: UUID
    compatible_model_specification_version: str
    compatible_model_variant: GoalModelVariant
    prediction_stage: PredictionStage
    data_class: DataClass
    source_evaluation_report_id: str
    source_evaluation_report_hash: str
    fitting_sample_fingerprint: str
    calibration_configuration: dict[str, Any]
    fitted_parameters: dict[str, Any]
    sample_count: int
    evidence_state: EvidenceState
    artifact_hash: str
    status: ArtifactStatus
    fit_source: str = "OOF_DEVELOPMENT_ONLY"
    calibration_artifact_schema_version: str = CALIBRATION_ARTIFACT_SCHEMA_VERSION
    created_at: datetime | None = None

    def identity_content(self) -> dict[str, Any]:
        return {
            "calibration_artifact_schema_version": self.calibration_artifact_schema_version,
            "calibration_method": self.calibration_method.value,
            "target_domain": self.target_domain.value,
            "probability_semantics": self.probability_semantics.value,
            "compatible_model_artifact_id": str(self.compatible_model_artifact_id),
            "compatible_model_specification_version": self.compatible_model_specification_version,
            "compatible_model_variant": self.compatible_model_variant.value,
            "prediction_stage": self.prediction_stage.value,
            "data_class": self.data_class.value,
            "source_evaluation_report_id": self.source_evaluation_report_id,
            "source_evaluation_report_hash": self.source_evaluation_report_hash,
            "fitting_sample_fingerprint": self.fitting_sample_fingerprint,
            "calibration_configuration": self.calibration_configuration,
            "fitted_parameters": self.fitted_parameters,
            "sample_count": self.sample_count,
            "evidence_state": self.evidence_state.value,
            "fit_source": self.fit_source,
            "status": self.status.value,
        }

    @classmethod
    def create(
        cls,
        *,
        model_artifact: ModelArtifact,
        calibration_method: CalibrationMethod,
        target_domain: CalibrationDomain,
        fitting_sample_fingerprint: str,
        calibration_configuration: dict[str, Any],
        fitted_parameters: dict[str, Any],
        sample_count: int,
        evidence_state: EvidenceState,
        status: ArtifactStatus,
        source_evaluation_report_id: str | None = None,
        source_evaluation_report_hash: str | None = None,
        created_at: datetime | None = None,
    ) -> CalibrationArtifact:
        semantics = (
            ProbabilitySemantics.MULTICLASS_1X2_SIMPLEX
            if target_domain is CalibrationDomain.ONE_X_TWO
            else ProbabilitySemantics.BINARY_YES_NO
        )
        if (calibration_method is CalibrationMethod.TEMPERATURE) != (
            target_domain is CalibrationDomain.ONE_X_TWO
        ):
            raise CompatibilityError("temperature is 1X2-only and Platt is binary-only")
        if sample_count <= 0:
            raise RegistryError("calibration sample_count must be positive")
        if not fitting_sample_fingerprint.strip():
            raise RegistryError("fitting_sample_fingerprint must be non-empty")
        if status is ArtifactStatus.PRODUCTION_ELIGIBLE and (
            evidence_state is not EvidenceState.SUFFICIENT
            or model_artifact.status is not ArtifactStatus.PRODUCTION_ELIGIBLE
        ):
            raise RegistryError(
                "production calibration requires sufficient evidence and production model"
            )
        if status is ArtifactStatus.SHADOW_ELIGIBLE and model_artifact.status not in (
            ArtifactStatus.SHADOW_ELIGIBLE,
            ArtifactStatus.PRODUCTION_ELIGIBLE,
        ):
            raise RegistryError("shadow calibrator requires a shadow/production model artifact")
        _validate_json_numbers(calibration_configuration)
        _validate_json_numbers(fitted_parameters)
        report_id = source_evaluation_report_id or model_artifact.source_evaluation_report_id
        report_hash = source_evaluation_report_hash or model_artifact.source_evaluation_report_hash
        provisional = cls(
            id=UUID(int=0),
            calibration_method=calibration_method,
            target_domain=target_domain,
            probability_semantics=semantics,
            compatible_model_artifact_id=model_artifact.id,
            compatible_model_specification_version=model_artifact.model_specification_version,
            compatible_model_variant=model_artifact.model_variant,
            prediction_stage=model_artifact.prediction_stage,
            data_class=model_artifact.data_class,
            source_evaluation_report_id=report_id,
            source_evaluation_report_hash=report_hash,
            fitting_sample_fingerprint=fitting_sample_fingerprint,
            calibration_configuration=calibration_configuration,
            fitted_parameters=fitted_parameters,
            sample_count=sample_count,
            evidence_state=evidence_state,
            artifact_hash="",
            status=status,
            created_at=_utc(created_at) if created_at else None,
        )
        digest = _content_hash(provisional.identity_content())
        return cls(
            **{
                **asdict(provisional),
                "id": _content_id("calibration", digest),
                "artifact_hash": digest,
            }
        )


@dataclass(frozen=True)
class CalibrationBundle:
    one_x_two: CalibrationArtifact | None = None
    btts: CalibrationArtifact | None = None
    over_2_5: CalibrationArtifact | None = None

    def artifacts(self) -> tuple[CalibrationArtifact, ...]:
        return tuple(value for value in (self.one_x_two, self.btts, self.over_2_5) if value)


@dataclass(frozen=True)
class CalibrationApplication:
    state: CalibrationState
    raw_probabilities: dict[str, Any]
    calibrated_probabilities: dict[str, Any] | None
    calibration_artifact_ids: dict[str, str]
    diagnostics: tuple[str, ...]


@dataclass(frozen=True)
class PromotionEvidence:
    evaluation_report_id: str
    evaluation_report_hash: str
    sample_sufficiency: EvidenceState
    final_holdout_sample_count: int
    data_integrity_passed: bool
    proper_scoring_acceptable: bool
    calibration_acceptable: bool
    subgroup_status: SubgroupStatus
    subgroup_warnings: tuple[str, ...]
    cost_complexity_acceptable: bool
    scoring_deltas: dict[str, Any]
    calibration_deltas: dict[str, Any]
    cost_complexity_effect: dict[str, Any]


@dataclass(frozen=True)
class PromotionRecord:
    id: UUID
    challenger_artifact_id: UUID
    incumbent_artifact_id: UUID | None
    evaluation_report_id: str
    evaluation_report_hash: str
    decision: PromotionDecision
    decision_reason: str
    scoring_deltas: dict[str, Any]
    calibration_deltas: dict[str, Any]
    subgroup_warnings: tuple[str, ...]
    cost_complexity_effect: dict[str, Any]
    evidence_sufficiency: EvidenceState
    evidence: dict[str, Any]
    approved_by: str | None
    approved_at: datetime | None
    record_hash: str
    promotion_policy_version: str = PROMOTION_POLICY_VERSION
    created_at: datetime | None = None


@dataclass(frozen=True)
class ChampionAssignment:
    id: UUID
    data_class: DataClass
    prediction_stage: PredictionStage
    competition_id: UUID | None
    model_artifact_id: UUID | None
    one_x_two_calibration_artifact_id: UUID | None
    btts_calibration_artifact_id: UUID | None
    over_2_5_calibration_artifact_id: UUID | None
    promotion_record_id: UUID | None
    event_type: ChampionEventType
    reason: str
    effective_from: datetime
    assigned_by: str
    event_hash: str
    registry_policy_version: str = REGISTRY_POLICY_VERSION
    created_at: datetime | None = None


@dataclass(frozen=True)
class ProductionRegistryStatus:
    availability: RegistryAvailability
    reason: str
    assignment: ChampionAssignment | None


@dataclass(frozen=True)
class PredictionSnapshot:
    id: UUID
    fixture_id: UUID
    feature_snapshot_id: UUID
    prediction_timestamp: datetime
    prediction_stage: PredictionStage
    registry_role: RegistryRole
    model_artifact_id: UUID
    model_specification_version: str
    raw_probabilities: dict[str, Any]
    raw_lambdas: dict[str, float]
    model_diagnostics: dict[str, Any]
    one_x_two_calibration_artifact_id: UUID | None
    btts_calibration_artifact_id: UUID | None
    over_2_5_calibration_artifact_id: UUID | None
    calibration_state: CalibrationState
    calibrated_probabilities: dict[str, Any] | None
    data_class: DataClass
    feq_snapshot: dict[str, Any]
    content_hash: str
    code_commit: str
    prediction_snapshot_schema_version: str = PREDICTION_SNAPSHOT_SCHEMA_VERSION
    created_at: datetime | None = None


def fitted_parameters_payload(parameters: FittedGoalParameters) -> dict[str, Any]:
    def keyed(values: dict[UUID, float]) -> dict[str, float]:
        return {
            str(key): value for key, value in sorted(values.items(), key=lambda item: str(item[0]))
        }

    return {
        "competition_intercepts": keyed(parameters.competition_intercepts),
        "home_advantages": keyed(parameters.home_advantages),
        "attack": keyed(parameters.attack),
        "defence": keyed(parameters.defence),
        "rho": parameters.rho,
    }


def model_artifact_from_m6(
    report: dict[str, Any],
    fitted_parameters: FittedGoalParameters,
    *,
    model_variant: GoalModelVariant,
    data_class: DataClass,
    prediction_stage: PredictionStage = PredictionStage.EARLY,
    requested_status: ArtifactStatus = ArtifactStatus.RESEARCH_ONLY,
    shadow_configuration: dict[str, Any] | None = None,
) -> ModelArtifact:
    required = (
        "report_id",
        "dataset_fingerprint",
        "feature_schema_version",
        "data_contract_version",
        "model_specification_version",
        "code_commit",
        "sample_sufficiency_status",
    )
    missing = [key for key in required if not report.get(key)]
    if missing:
        raise RegistryError(f"M6 report is missing required fields: {', '.join(missing)}")
    if report["model_specification_version"] != GOAL_MODEL_SPECIFICATION_VERSION:
        raise CompatibilityError("M6 report model specification does not match M5")
    selected = report.get("selected_candidate")
    if selected is not None and (
        float(selected["half_life_days"]) != fitted_parameters.half_life_days
        or float(selected["l2_penalty"]) != fitted_parameters.l2_penalty
    ):
        raise RegistryError("fitted parameters do not match the M6 selected hyperparameters")
    sufficient = (
        report.get("status") == "OK"
        and report["sample_sufficiency_status"] == "EVALUATED"
        and int(report.get("final_holdout", {}).get("sample_count", 0)) > 0
    )
    if requested_status is ArtifactStatus.PRODUCTION_ELIGIBLE and not sufficient:
        raise RegistryError(INSUFFICIENT_HISTORY_STATE)
    shadow_activation = shadow_configuration or report.get("shadow_activation")
    if requested_status is ArtifactStatus.SHADOW_ELIGIBLE:
        if not isinstance(shadow_activation, dict):
            raise RegistryError(
                "shadow eligibility requires a governed M6 activation report/configuration"
            )
        expected_candidate = shadow_activation.get(
            "selected_hyperparameters",
            shadow_activation.get("provisional_hyperparameters", {}),
        )
        if (
            shadow_activation.get("permission") != "SHADOW_ONLY"
            or shadow_activation.get("production_promotion_allowed") is not False
            or shadow_activation.get("evidence_classification")
            != "INSUFFICIENT_EVIDENCE_FOR_PRODUCTION"
            or shadow_activation.get("calibration_state") != CalibrationState.UNAVAILABLE.value
            or shadow_activation.get("model_variant") != model_variant.value
            or shadow_activation.get("prediction_stage") != prediction_stage.value
            or shadow_activation.get("data_class") != data_class.value
            or int(shadow_activation.get("fit_sample_count", 0)) <= 0
            or float(expected_candidate.get("half_life_days", -1))
            != fitted_parameters.half_life_days
            or float(expected_candidate.get("l2_penalty", -1)) != fitted_parameters.l2_penalty
        ):
            raise RegistryError("M6 shadow activation report is not governance-compatible")
    elif not sufficient and requested_status is not ArtifactStatus.RESEARCH_ONLY:
        raise RegistryError("insufficient M6 evidence is not eligible for the requested status")
    fitting_configuration: dict[str, Any] = {
        "iterations": fitted_parameters.iterations,
        "goal_model_configuration_version": GOAL_MODEL_CONFIGURATION_VERSION,
    }
    if requested_status is ArtifactStatus.SHADOW_ELIGIBLE and isinstance(shadow_activation, dict):
        route_metadata = {
            key: shadow_activation[key]
            for key in ("route_kind", "route_label")
            if shadow_activation.get(key) is not None
        }
        fitting_configuration.update(
            {
                "permission": shadow_activation["permission"],
                "fit_source": shadow_activation["fit_source"],
                "fit_sample_count": shadow_activation["fit_sample_count"],
                "m6_eligible_sample_count": shadow_activation["m6_eligible_sample_count"],
                "evidence_classification": shadow_activation["evidence_classification"],
                "canonical_sufficiency_state": shadow_activation["canonical_sufficiency_state"],
                "selection_basis": shadow_activation["selection_basis"],
                "calibration_state": shadow_activation["calibration_state"],
                "unseen_fixture_scope_policy": shadow_activation["unseen_fixture_scope_policy"],
                "fit_dataset_fingerprint": shadow_activation.get("fit_dataset_fingerprint"),
                "inference_scope": shadow_activation.get("inference_scope", {}),
                "production_promotion_allowed": False,
                "performance_claimed": False,
                **route_metadata,
            }
        )
    return ModelArtifact.create(
        model_variant=model_variant,
        training_cutoff=fitted_parameters.training_cutoff,
        training_data_fingerprint=(
            shadow_activation.get("fit_dataset_fingerprint", report["dataset_fingerprint"])
            if isinstance(shadow_activation, dict)
            else report["dataset_fingerprint"]
        ),
        feature_schema_version=report["feature_schema_version"],
        data_contract_version=report["data_contract_version"],
        data_class=data_class,
        prediction_stage=prediction_stage,
        fitting_configuration=fitting_configuration,
        hyperparameters={
            "half_life_days": fitted_parameters.half_life_days,
            "l2_penalty": fitted_parameters.l2_penalty,
        },
        fitted_parameters=fitted_parameters_payload(fitted_parameters),
        source_evaluation_report_id=report["report_id"],
        source_evaluation_report_hash=report["report_id"],
        code_commit=report["code_commit"],
        status=requested_status,
        model_specification_version=report["model_specification_version"],
    )


def calibration_artifact_from_m6(
    report: dict[str, Any],
    model_artifact: ModelArtifact,
    *,
    target_domain: CalibrationDomain,
    requested_status: ArtifactStatus = ArtifactStatus.RESEARCH_ONLY,
) -> CalibrationArtifact:
    key = {
        CalibrationDomain.ONE_X_TWO: "1x2_temperature",
        CalibrationDomain.BTTS: "btts_platt",
        CalibrationDomain.OVER_2_5: "over_2_5_platt",
    }[target_domain]
    candidate = report.get("calibration_candidates", {}).get(key)
    if not isinstance(candidate, dict):
        raise RegistryError(f"M6 report has no serializable {key} candidate")
    if report.get("report_id") != model_artifact.source_evaluation_report_id:
        raise CompatibilityError("calibrator report does not match the model artifact report")
    method = (
        CalibrationMethod.TEMPERATURE
        if target_domain is CalibrationDomain.ONE_X_TWO
        else CalibrationMethod.PLATT
    )
    parameters = (
        {"temperature": candidate["temperature"]}
        if method is CalibrationMethod.TEMPERATURE
        else {"intercept": candidate["intercept"], "slope": candidate["slope"]}
    )
    sample_count = int(candidate["fit_sample_count"])
    sufficient = (
        report.get("sample_sufficiency_status") == "EVALUATED"
        and report.get("status") == "OK"
        and bool(candidate.get("selected"))
    )
    evidence_state = EvidenceState.SUFFICIENT if sufficient else EvidenceState.INSUFFICIENT_EVIDENCE
    if requested_status is ArtifactStatus.PRODUCTION_ELIGIBLE and not sufficient:
        raise RegistryError("insufficient OOF calibration evidence cannot be production eligible")
    if not sufficient and requested_status is not ArtifactStatus.RESEARCH_ONLY:
        raise RegistryError(
            "insufficient calibration evidence may only create RESEARCH_ONLY artifacts"
        )
    fingerprint = candidate.get("fitting_sample_fingerprint")
    if not fingerprint:
        raise RegistryError("M6 calibration candidate lacks fitting_sample_fingerprint")
    return CalibrationArtifact.create(
        model_artifact=model_artifact,
        calibration_method=method,
        target_domain=target_domain,
        fitting_sample_fingerprint=fingerprint,
        calibration_configuration={
            "fit_source": candidate.get("fit_source", "OOF_DEVELOPMENT_ONLY")
        },
        fitted_parameters=parameters,
        sample_count=sample_count,
        evidence_state=evidence_state,
        status=requested_status,
        source_evaluation_report_id=report["report_id"],
        source_evaluation_report_hash=report["report_id"],
    )


def _raw_probability_payload(result: GoalModelResult) -> dict[str, Any]:
    values = (result.one_x_two.home, result.one_x_two.draw, result.one_x_two.away)
    _validate_simplex(values, "raw.ONE_X_TWO")
    _validate_binary(result.btts.yes, result.btts.no, "raw.BTTS")
    _validate_binary(result.over_under_2_5.yes, result.over_under_2_5.no, "raw.OVER_2_5")
    return {
        "ONE_X_TWO": {"home": values[0], "draw": values[1], "away": values[2]},
        "BTTS": {"yes": result.btts.yes, "no": result.btts.no},
        "OVER_2_5": {
            "yes": result.over_under_2_5.yes,
            "no": result.over_under_2_5.no,
        },
    }


def _require_calibrator_compatibility(
    artifact: CalibrationArtifact,
    model_artifact: ModelArtifact,
    domain: CalibrationDomain,
) -> None:
    if artifact.compatible_model_artifact_id != model_artifact.id:
        raise CompatibilityError("calibrator is fitted to a different model artifact")
    if (
        artifact.compatible_model_specification_version
        != model_artifact.model_specification_version
    ):
        raise CompatibilityError("calibrator model specification mismatch")
    if artifact.compatible_model_variant is not model_artifact.model_variant:
        raise CompatibilityError("calibrator model variant mismatch")
    if artifact.prediction_stage is not model_artifact.prediction_stage:
        raise CompatibilityError("calibrator prediction-stage mismatch")
    if artifact.data_class is not model_artifact.data_class:
        raise CompatibilityError("calibrator data-class mismatch")
    if artifact.target_domain is not domain:
        raise CompatibilityError("calibrator target-domain mismatch")
    if artifact.status is ArtifactStatus.RETIRED:
        raise CompatibilityError("retired calibrator cannot be applied")


def apply_calibrators(
    result: GoalModelResult,
    model_artifact: ModelArtifact,
    calibrators: CalibrationBundle = CalibrationBundle(),
) -> CalibrationApplication:
    raw = _raw_probability_payload(result)
    if not calibrators.artifacts():
        return CalibrationApplication(CalibrationState.UNAVAILABLE, raw, None, {}, ())
    calibrated: dict[str, Any] = {}
    artifact_ids: dict[str, str] = {}
    try:
        if calibrators.one_x_two:
            artifact = calibrators.one_x_two
            _require_calibrator_compatibility(artifact, model_artifact, CalibrationDomain.ONE_X_TWO)
            parameters = artifact.fitted_parameters
            calibrator = TemperatureCalibrator(
                float(parameters["temperature"]), artifact.sample_count
            )
            values = calibrator.apply(
                (
                    result.one_x_two.home,
                    result.one_x_two.draw,
                    result.one_x_two.away,
                )
            )
            _validate_simplex(values, "calibrated.ONE_X_TWO")
            calibrated[CalibrationDomain.ONE_X_TWO.value] = {
                "home": values[0],
                "draw": values[1],
                "away": values[2],
            }
            artifact_ids[CalibrationDomain.ONE_X_TWO.value] = str(artifact.id)
        for domain, artifact, probability in (
            (CalibrationDomain.BTTS, calibrators.btts, result.btts.yes),
            (CalibrationDomain.OVER_2_5, calibrators.over_2_5, result.over_under_2_5.yes),
        ):
            if artifact:
                _require_calibrator_compatibility(artifact, model_artifact, domain)
                parameters = artifact.fitted_parameters
                calibrator = PlattCalibrator(
                    float(parameters["intercept"]),
                    float(parameters["slope"]),
                    artifact.sample_count,
                )
                yes = calibrator.apply(probability)
                _validate_binary(yes, 1 - yes, f"calibrated.{domain.value}")
                calibrated[domain.value] = {"yes": yes, "no": 1 - yes}
                artifact_ids[domain.value] = str(artifact.id)
    except CompatibilityError:
        raise
    except (KeyError, TypeError, ValueError, OverflowError, RegistryError) as error:
        return CalibrationApplication(
            CalibrationState.FAILED,
            raw,
            None,
            artifact_ids,
            (f"calibration application failed: {error}",),
        )
    state = CalibrationState.CALIBRATED if len(calibrated) == 3 else CalibrationState.PARTIAL
    return CalibrationApplication(state, raw, calibrated, artifact_ids, ())


def _artifact_number_map(artifact: ModelArtifact, key: str) -> dict[str, float]:
    values = artifact.fitted_parameters.get(key)
    if not isinstance(values, dict) or not values:
        raise CompatibilityError(f"model artifact has no {key} parameter map")
    result = {str(item_key): float(item_value) for item_key, item_value in values.items()}
    if not all(math.isfinite(value) for value in result.values()):
        raise CompatibilityError(f"model artifact {key} parameters must be finite")
    return result


def model_artifact_supports_feature_snapshot(
    artifact: ModelArtifact, feature_snapshot: FeatureSnapshot
) -> bool:
    """Return governed M5 input compatibility without changing evidence class.

    MODEL_BROAD adds process evidence used by M4 FEQ, but goal-model-v1.0.0
    inference reads only the artifact's fitted competition and team parameters.
    A Basic artifact can therefore serve a Broad snapshot under this explicit
    policy. Rich and Degraded remain exact-class only.
    """
    if feature_snapshot.data_class is artifact.data_class:
        return True
    return (
        artifact.data_class is DataClass.MODEL_BASIC
        and feature_snapshot.data_class is DataClass.MODEL_BROAD
        and artifact.model_specification_version == GOAL_MODEL_SPECIFICATION_VERSION
    )


def infer_with_artifact(
    artifact: ModelArtifact,
    feature_snapshot: FeatureSnapshot,
    *,
    competition_id: UUID,
    home_team_id: UUID,
    away_team_id: UUID,
) -> GoalModelResult:
    if artifact.status is ArtifactStatus.RETIRED:
        raise CompatibilityError("retired model artifact cannot run inference")
    if feature_snapshot.feature_schema_version != artifact.feature_schema_version:
        raise CompatibilityError("feature schema is incompatible with model artifact")
    if feature_snapshot.data_contract_version != artifact.data_contract_version:
        raise CompatibilityError("data contract is incompatible with model artifact")
    if not model_artifact_supports_feature_snapshot(artifact, feature_snapshot):
        raise CompatibilityError("data class is incompatible with model artifact")
    if feature_snapshot.prediction_stage is not artifact.prediction_stage:
        raise CompatibilityError("prediction stage is incompatible with model artifact")
    if artifact.model_specification_version != GOAL_MODEL_SPECIFICATION_VERSION:
        raise CompatibilityError("model artifact specification is not supported by M5")
    intercepts = _artifact_number_map(artifact, "competition_intercepts")
    advantages = _artifact_number_map(artifact, "home_advantages")
    attack = _artifact_number_map(artifact, "attack")
    defence = _artifact_number_map(artifact, "defence")
    keys = (str(competition_id), str(home_team_id), str(away_team_id))
    scope_policy = artifact.fitting_configuration.get("scope_policy_version")
    if scope_policy is not None:
        if scope_policy != FINITE_SUPPORT_POLICY_VERSION:
            raise CompatibilityError("unsupported artifact finite-scope policy")
        members = (
            artifact.fitting_configuration.get("inference_scope", {})
            .get("competition_team_ids", {})
            .get(keys[0], ())
        )
        if any(key not in members for key in keys[1:]):
            raise CompatibilityError("fixture is outside immutable finite competition/team scope")
    if keys[0] not in intercepts or keys[0] not in advantages:
        raise CompatibilityError("model artifact has no parameters for the fixture competition")
    if any(key not in attack or key not in defence for key in keys[1:]):
        raise CompatibilityError("model artifact has no parameters for both fixture teams")
    rho = float(artifact.fitted_parameters.get("rho", 0.0))
    model_input = GoalModelInput(
        competition_scoring_intercept=intercepts[keys[0]],
        home_advantage_log=advantages[keys[0]],
        home_attack_log_strength=attack[keys[1]],
        home_defence_log_strength=defence[keys[1]],
        away_attack_log_strength=attack[keys[2]],
        away_defence_log_strength=defence[keys[2]],
        # Preserve the evidence class. This is compatibility, never a Broad-to-Basic
        # relabel or a claim that process evidence entered the B3 input vector.
        data_class=feature_snapshot.data_class,
        configuration_version=artifact.fitting_configuration.get(
            "goal_model_configuration_version", GOAL_MODEL_CONFIGURATION_VERSION
        ),
        model_specification_version=artifact.model_specification_version,
        dixon_coles_rho=rho if artifact.model_variant is GoalModelVariant.DIXON_COLES else 0.0,
    )
    inference = infer_goal_model(model_input, variant=artifact.model_variant)
    if inference.result is None or inference.eligibility.code is not ModelDiagnosticCode.OK:
        raise RegistryError(f"artifact inference failed: {inference.eligibility.reason}")
    return inference.result


def build_prediction_snapshot(
    *,
    feature_snapshot_id: UUID,
    feature_snapshot: FeatureSnapshot,
    model_artifact: ModelArtifact,
    result: GoalModelResult,
    calibration: CalibrationApplication,
    calibrators: CalibrationBundle,
    registry_role: RegistryRole,
    code_commit: str,
    created_at: datetime | None = None,
) -> PredictionSnapshot:
    if feature_snapshot.content_hash.strip() == "":
        raise RegistryError("feature snapshot content hash is required")
    if result.model_specification_version != model_artifact.model_specification_version:
        raise CompatibilityError("prediction result model specification mismatch")
    if result.data_class is not feature_snapshot.data_class:
        raise CompatibilityError("prediction result data class mismatch")
    if not model_artifact_supports_feature_snapshot(model_artifact, feature_snapshot):
        raise CompatibilityError("data class is incompatible with model artifact")
    if feature_snapshot.feature_schema_version != model_artifact.feature_schema_version:
        raise CompatibilityError("feature schema is incompatible with model artifact")
    if feature_snapshot.data_contract_version != model_artifact.data_contract_version:
        raise CompatibilityError("data contract is incompatible with model artifact")
    if feature_snapshot.prediction_stage is not model_artifact.prediction_stage:
        raise CompatibilityError("prediction stage is incompatible with model artifact")
    if registry_role is RegistryRole.CHAMPION and (
        model_artifact.status is not ArtifactStatus.PRODUCTION_ELIGIBLE
    ):
        raise CompatibilityError(
            "only production-eligible artifacts may produce champion snapshots"
        )
    if registry_role is RegistryRole.CHALLENGER and model_artifact.status not in (
        ArtifactStatus.SHADOW_ELIGIBLE,
        ArtifactStatus.PRODUCTION_ELIGIBLE,
    ):
        raise CompatibilityError(
            "challenger snapshots require SHADOW_ELIGIBLE or PRODUCTION_ELIGIBLE artifacts"
        )
    if calibration.raw_probabilities != _raw_probability_payload(result):
        raise RegistryError("calibration boundary did not preserve raw probabilities")
    calibrator_by_domain = {
        CalibrationDomain.ONE_X_TWO: calibrators.one_x_two,
        CalibrationDomain.BTTS: calibrators.btts,
        CalibrationDomain.OVER_2_5: calibrators.over_2_5,
    }
    for domain, calibrator in calibrator_by_domain.items():
        if calibrator:
            _require_calibrator_compatibility(calibrator, model_artifact, domain)
    content = {
        "prediction_snapshot_schema_version": PREDICTION_SNAPSHOT_SCHEMA_VERSION,
        "fixture_id": str(feature_snapshot.fixture_id),
        "feature_snapshot_id": str(feature_snapshot_id),
        "feature_snapshot_hash": feature_snapshot.content_hash,
        "prediction_timestamp": _utc(feature_snapshot.prediction_timestamp).isoformat(),
        "prediction_stage": feature_snapshot.prediction_stage.value,
        "registry_role": registry_role.value,
        "model_artifact_id": str(model_artifact.id),
        "model_specification_version": model_artifact.model_specification_version,
        "raw_probabilities": calibration.raw_probabilities,
        "raw_lambdas": {"home": result.lambda_home, "away": result.lambda_away},
        "model_diagnostics": {
            "variant": result.variant.value,
            "configuration_version": result.configuration_version,
            "dixon_coles_rho": result.dixon_coles_rho,
            "score_grid_max": result.score_grid_max,
            "omitted_joint_tail_probability": result.omitted_joint_tail_probability,
            "normalization_residual": result.normalization_residual,
            "evidence_compatibility": {
                "policy_version": BROAD_EVIDENCE_COMPATIBILITY_POLICY_VERSION,
                "artifact_data_class": model_artifact.data_class.value,
                "prediction_data_class": feature_snapshot.data_class.value,
                "model_inputs": [
                    "competition_intercept",
                    "home_advantage",
                    "home_team_attack",
                    "home_team_defence",
                    "away_team_attack",
                    "away_team_defence",
                    "dixon_coles_rho",
                ],
                "supporting_football_evidence": (
                    ["shots", "possession", "passing"]
                    if feature_snapshot.data_class is DataClass.MODEL_BROAD
                    else []
                ),
                "supporting_evidence_consumed_by_model": False,
            },
        },
        "calibration_artifact_ids": {
            domain.value: str(artifact.id)
            for domain, artifact in calibrator_by_domain.items()
            if artifact
        },
        "calibration_state": calibration.state.value,
        "calibrated_probabilities": calibration.calibrated_probabilities,
        "data_class": feature_snapshot.data_class.value,
        "feq_snapshot": feature_snapshot.feq_inputs,
        "code_commit": code_commit,
    }
    _validate_json_numbers(content)
    digest = _content_hash(content)
    return PredictionSnapshot(
        id=_content_id("prediction", digest),
        fixture_id=feature_snapshot.fixture_id,
        feature_snapshot_id=feature_snapshot_id,
        prediction_timestamp=_utc(feature_snapshot.prediction_timestamp),
        prediction_stage=feature_snapshot.prediction_stage,
        registry_role=registry_role,
        model_artifact_id=model_artifact.id,
        model_specification_version=model_artifact.model_specification_version,
        raw_probabilities=calibration.raw_probabilities,
        raw_lambdas=content["raw_lambdas"],
        model_diagnostics=content["model_diagnostics"],
        one_x_two_calibration_artifact_id=(
            calibrators.one_x_two.id if calibrators.one_x_two else None
        ),
        btts_calibration_artifact_id=calibrators.btts.id if calibrators.btts else None,
        over_2_5_calibration_artifact_id=(
            calibrators.over_2_5.id if calibrators.over_2_5 else None
        ),
        calibration_state=calibration.state,
        calibrated_probabilities=calibration.calibrated_probabilities,
        data_class=feature_snapshot.data_class,
        feq_snapshot=feature_snapshot.feq_inputs,
        content_hash=digest,
        code_commit=code_commit,
        created_at=_utc(created_at) if created_at else None,
    )


def promotion_evidence_from_m6(report: dict[str, Any]) -> PromotionEvidence:
    report_id = str(report.get("report_id", ""))
    if not report_id:
        raise RegistryError("M6 report ID is required for promotion evidence")
    sufficient = (
        report.get("status") == "OK" and report.get("sample_sufficiency_status") == "EVALUATED"
    )
    model_comparison = report.get("model_comparison", {})
    dc = model_comparison.get("B3_DIXON_COLES", {})
    scoring_ok = (
        isinstance(dc, dict)
        and isinstance(dc.get("delta_1x2_log_loss_vs_b0"), (int, float))
        and dc["delta_1x2_log_loss_vs_b0"] < 0
    )
    subgroup = report.get("subgroup_metrics", {})
    subgroup_warnings = tuple(
        key
        for key, value in sorted(subgroup.items())
        if not isinstance(value, dict) or value.get("status") != "OK"
    )
    calibration = report.get("calibration_candidates", {})
    calibration_ok = bool(calibration) and calibration.get("fit_source") == "OOF_DEVELOPMENT_ONLY"
    cost = report.get("cost_compute_summary", {})
    cost_ok = (
        cost.get("external_cost_gbp") == 0.0
        and cost.get("provider_calls") == 0
        and cost.get("ai_calls") == 0
    )
    return PromotionEvidence(
        evaluation_report_id=report_id,
        evaluation_report_hash=report_id,
        sample_sufficiency=(
            EvidenceState.SUFFICIENT if sufficient else EvidenceState.INSUFFICIENT_EVIDENCE
        ),
        final_holdout_sample_count=int(report.get("final_holdout", {}).get("sample_count", 0)),
        data_integrity_passed=not report.get("warnings"),
        proper_scoring_acceptable=scoring_ok,
        calibration_acceptable=calibration_ok,
        subgroup_status=(
            SubgroupStatus.CLEAR if not subgroup_warnings else SubgroupStatus.BLOCKING
        ),
        subgroup_warnings=subgroup_warnings,
        cost_complexity_acceptable=cost_ok,
        scoring_deltas=model_comparison,
        calibration_deltas=calibration,
        cost_complexity_effect=cost,
    )


def evaluate_promotion(
    challenger: ModelArtifact,
    incumbent: ModelArtifact | None,
    evidence: PromotionEvidence,
    *,
    approved_by: str | None = None,
    approved_at: datetime | None = None,
) -> PromotionRecord:
    failures: list[str] = []
    if challenger.source_evaluation_report_id != evidence.evaluation_report_id:
        failures.append("evaluation report does not match challenger artifact")
    if challenger.source_evaluation_report_hash != evidence.evaluation_report_hash:
        failures.append("evaluation report hash does not match challenger artifact")
    if challenger.status is not ArtifactStatus.PRODUCTION_ELIGIBLE:
        failures.append("challenger is not PRODUCTION_ELIGIBLE")
    if evidence.sample_sufficiency is not EvidenceState.SUFFICIENT:
        failures.append(INSUFFICIENT_HISTORY_STATE)
    if evidence.final_holdout_sample_count <= 0:
        failures.append("final holdout is missing")
    if not evidence.data_integrity_passed:
        failures.append("data integrity warnings are blocking")
    if not evidence.proper_scoring_acceptable:
        failures.append("proper scoring evidence is not acceptable")
    if not evidence.calibration_acceptable:
        failures.append("calibration evidence is not acceptable")
    if evidence.subgroup_status is SubgroupStatus.BLOCKING:
        failures.append("blocking subgroup regression or insufficient subgroup evidence")
    if not evidence.cost_complexity_acceptable:
        failures.append("cost/complexity effect is not acceptable")
    if failures:
        decision = PromotionDecision.REJECTED
        reason = "; ".join(failures)
        actor = None
        decision_at = None
    elif evidence.subgroup_status is SubgroupStatus.REVIEW_REQUIRED or not approved_by:
        decision = PromotionDecision.REQUIRES_REVIEW
        reason = "qualifying multi-metric evidence requires explicit governance approval"
        actor = None
        decision_at = None
    else:
        decision = PromotionDecision.APPROVED
        reason = "all M6 evidence, integrity, calibration, subgroup and cost gates passed"
        actor = approved_by
        decision_at = _utc(approved_at or datetime.now(UTC))
    evidence_payload = {
        "final_holdout_sample_count": evidence.final_holdout_sample_count,
        "data_integrity_passed": evidence.data_integrity_passed,
        "proper_scoring_acceptable": evidence.proper_scoring_acceptable,
        "calibration_acceptable": evidence.calibration_acceptable,
        "subgroup_status": evidence.subgroup_status.value,
        "cost_complexity_acceptable": evidence.cost_complexity_acceptable,
    }
    content = {
        "challenger_artifact_id": str(challenger.id),
        "incumbent_artifact_id": str(incumbent.id) if incumbent else None,
        "evaluation_report_id": evidence.evaluation_report_id,
        "evaluation_report_hash": evidence.evaluation_report_hash,
        "decision": decision.value,
        "decision_reason": reason,
        "scoring_deltas": evidence.scoring_deltas,
        "calibration_deltas": evidence.calibration_deltas,
        "subgroup_warnings": list(evidence.subgroup_warnings),
        "cost_complexity_effect": evidence.cost_complexity_effect,
        "evidence_sufficiency": evidence.sample_sufficiency.value,
        "evidence": evidence_payload,
        "promotion_policy_version": PROMOTION_POLICY_VERSION,
        "approved_by": actor,
    }
    digest = _content_hash(content)
    return PromotionRecord(
        id=_content_id("promotion", digest),
        challenger_artifact_id=challenger.id,
        incumbent_artifact_id=incumbent.id if incumbent else None,
        evaluation_report_id=evidence.evaluation_report_id,
        evaluation_report_hash=evidence.evaluation_report_hash,
        decision=decision,
        decision_reason=reason,
        scoring_deltas=evidence.scoring_deltas,
        calibration_deltas=evidence.calibration_deltas,
        subgroup_warnings=evidence.subgroup_warnings,
        cost_complexity_effect=evidence.cost_complexity_effect,
        evidence_sufficiency=evidence.sample_sufficiency,
        evidence=evidence_payload,
        approved_by=actor,
        approved_at=decision_at,
        record_hash=digest,
    )


class RegistryService:
    """The sole thin-psycopg service boundary for M7 registry state."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self.connection = connection

    def register_model_artifact(self, artifact: ModelArtifact) -> ModelArtifact:
        self.connection.execute(
            """
            INSERT INTO model_artifacts (
                id, artifact_schema_version, model_specification_version, model_variant,
                training_cutoff, training_data_fingerprint, feature_schema_version,
                data_contract_version, data_class, prediction_stage, fitting_configuration,
                hyperparameters, fitted_parameters, source_evaluation_report_id,
                source_evaluation_report_hash, code_commit, artifact_hash, status, created_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                COALESCE(%s, CURRENT_TIMESTAMP)
            ) ON CONFLICT (artifact_hash) DO NOTHING
            """,
            (
                artifact.id,
                artifact.artifact_schema_version,
                artifact.model_specification_version,
                artifact.model_variant.value,
                artifact.training_cutoff,
                artifact.training_data_fingerprint,
                artifact.feature_schema_version,
                artifact.data_contract_version,
                artifact.data_class.value,
                artifact.prediction_stage.value,
                Jsonb(artifact.fitting_configuration),
                Jsonb(artifact.hyperparameters),
                Jsonb(artifact.fitted_parameters),
                artifact.source_evaluation_report_id,
                artifact.source_evaluation_report_hash,
                artifact.code_commit,
                artifact.artifact_hash,
                artifact.status.value,
                artifact.created_at,
            ),
        )
        stored = self.get_model_artifact(artifact.id)
        if stored.artifact_hash != artifact.artifact_hash:
            raise RegistryError("deterministic model artifact ID collision")
        return stored

    def register_challenger(self, artifact: ModelArtifact) -> ModelArtifact:
        if artifact.status not in (
            ArtifactStatus.RESEARCH_ONLY,
            ArtifactStatus.SHADOW_ELIGIBLE,
            ArtifactStatus.PRODUCTION_ELIGIBLE,
        ):
            raise RegistryError("retired artifacts cannot be registered as challengers")
        return self.register_model_artifact(artifact)

    def get_model_artifact(self, artifact_id: UUID) -> ModelArtifact:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "SELECT id,artifact_schema_version,model_specification_version,model_variant,"
                "training_cutoff,training_data_fingerprint,feature_schema_version,"
                "data_contract_version,data_class,prediction_stage,fitting_configuration,"
                "hyperparameters,fitted_parameters,source_evaluation_report_id,"
                "source_evaluation_report_hash,code_commit,artifact_hash,status,"
                "created_at FROM model_artifacts WHERE id = %s LIMIT 1",
                (artifact_id,),
            )
            row = cursor.fetchone()
        if row is None:
            raise RegistryError(f"unknown model artifact {artifact_id}")
        return _model_from_row(row)

    def register_calibration_artifact(self, artifact: CalibrationArtifact) -> CalibrationArtifact:
        model = self.get_model_artifact(artifact.compatible_model_artifact_id)
        _require_calibrator_compatibility(artifact, model, artifact.target_domain)
        self.connection.execute(
            """
            INSERT INTO calibration_artifacts (
                id, calibration_artifact_schema_version, calibration_method, target_domain,
                probability_semantics, compatible_model_artifact_id,
                compatible_model_specification_version, compatible_model_variant,
                prediction_stage, data_class, source_evaluation_report_id,
                source_evaluation_report_hash, fitting_sample_fingerprint,
                calibration_configuration, fitted_parameters, sample_count, evidence_state,
                fit_source, artifact_hash, status, created_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, COALESCE(%s, CURRENT_TIMESTAMP)
            ) ON CONFLICT (artifact_hash) DO NOTHING
            """,
            (
                artifact.id,
                artifact.calibration_artifact_schema_version,
                artifact.calibration_method.value,
                artifact.target_domain.value,
                artifact.probability_semantics.value,
                artifact.compatible_model_artifact_id,
                artifact.compatible_model_specification_version,
                artifact.compatible_model_variant.value,
                artifact.prediction_stage.value,
                artifact.data_class.value,
                artifact.source_evaluation_report_id,
                artifact.source_evaluation_report_hash,
                artifact.fitting_sample_fingerprint,
                Jsonb(artifact.calibration_configuration),
                Jsonb(artifact.fitted_parameters),
                artifact.sample_count,
                artifact.evidence_state.value,
                artifact.fit_source,
                artifact.artifact_hash,
                artifact.status.value,
                artifact.created_at,
            ),
        )
        stored = self.get_calibration_artifact(artifact.id)
        if stored.artifact_hash != artifact.artifact_hash:
            raise RegistryError("deterministic calibration artifact ID collision")
        return stored

    def get_calibration_artifact(self, artifact_id: UUID) -> CalibrationArtifact:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("SELECT * FROM calibration_artifacts WHERE id = %s", (artifact_id,))
            row = cursor.fetchone()
        if row is None:
            raise RegistryError(f"unknown calibration artifact {artifact_id}")
        return _calibration_from_row(row)

    def list_compatible_calibrators(
        self, model_artifact_id: UUID, domain: CalibrationDomain | None = None
    ) -> tuple[CalibrationArtifact, ...]:
        parameters: list[object] = [model_artifact_id]
        domain_sql = ""
        if domain:
            domain_sql = " AND target_domain = %s"
            parameters.append(domain.value)
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT * FROM calibration_artifacts
                WHERE compatible_model_artifact_id = %s AND status <> 'RETIRED'
                """
                + domain_sql
                + " ORDER BY target_domain, created_at, id",
                parameters,
            )
            return tuple(_calibration_from_row(row) for row in cursor.fetchall())

    def register_promotion_record(self, record: PromotionRecord) -> PromotionRecord:
        self.connection.execute(
            """
            INSERT INTO promotion_records (
                id, challenger_artifact_id, incumbent_artifact_id, evaluation_report_id,
                evaluation_report_hash, decision, decision_reason, scoring_deltas,
                calibration_deltas, subgroup_warnings, cost_complexity_effect,
                evidence_sufficiency, evidence, promotion_policy_version, approved_by,
                approved_at, record_hash, created_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                COALESCE(%s, CURRENT_TIMESTAMP)
            ) ON CONFLICT (record_hash) DO NOTHING
            """,
            (
                record.id,
                record.challenger_artifact_id,
                record.incumbent_artifact_id,
                record.evaluation_report_id,
                record.evaluation_report_hash,
                record.decision.value,
                record.decision_reason,
                Jsonb(record.scoring_deltas),
                Jsonb(record.calibration_deltas),
                Jsonb(list(record.subgroup_warnings)),
                Jsonb(record.cost_complexity_effect),
                record.evidence_sufficiency.value,
                Jsonb(record.evidence),
                record.promotion_policy_version,
                record.approved_by,
                record.approved_at,
                record.record_hash,
                record.created_at,
            ),
        )
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("SELECT * FROM promotion_records WHERE id = %s", (record.id,))
            row = cursor.fetchone()
        if row is None:
            raise RegistryError("promotion record registration failed")
        return _promotion_from_row(row)

    def promote(
        self,
        record: PromotionRecord,
        *,
        data_class: DataClass,
        prediction_stage: PredictionStage,
        calibrators: CalibrationBundle = CalibrationBundle(),
        competition_id: UUID | None = None,
        effective_from: datetime | None = None,
    ) -> ChampionAssignment:
        if record.decision is not PromotionDecision.APPROVED or not record.approved_by:
            raise PromotionError("only an explicitly approved promotion record may be activated")
        challenger = self.get_model_artifact(record.challenger_artifact_id)
        if challenger.status is not ArtifactStatus.PRODUCTION_ELIGIBLE:
            raise PromotionError("champion must be PRODUCTION_ELIGIBLE")
        if (
            challenger.data_class is not data_class
            or challenger.prediction_stage is not prediction_stage
        ):
            raise CompatibilityError("champion route does not match model artifact")
        for domain, artifact in (
            (CalibrationDomain.ONE_X_TWO, calibrators.one_x_two),
            (CalibrationDomain.BTTS, calibrators.btts),
            (CalibrationDomain.OVER_2_5, calibrators.over_2_5),
        ):
            if artifact:
                _require_calibrator_compatibility(artifact, challenger, domain)
                if artifact.status is not ArtifactStatus.PRODUCTION_ELIGIBLE:
                    raise PromotionError("champion calibrators must be PRODUCTION_ELIGIBLE")
        scope = f"{data_class.value}:{prediction_stage.value}:{competition_id or 'GLOBAL'}"
        self.connection.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (scope,))
        active = self.active_champion(data_class, prediction_stage, competition_id=competition_id)
        incumbent_id = active.assignment.model_artifact_id if active.assignment else None
        if incumbent_id != record.incumbent_artifact_id:
            raise PromotionError("promotion incumbent no longer matches active champion")
        timestamp = _utc(effective_from or datetime.now(UTC))
        content = {
            "data_class": data_class.value,
            "prediction_stage": prediction_stage.value,
            "competition_id": str(competition_id) if competition_id else None,
            "model_artifact_id": str(challenger.id),
            "calibration_artifact_ids": [str(value.id) for value in calibrators.artifacts()],
            "promotion_record_id": str(record.id),
            "event_type": ChampionEventType.PROMOTION.value,
            "effective_from": timestamp.isoformat(),
            "assigned_by": record.approved_by,
            "registry_policy_version": REGISTRY_POLICY_VERSION,
        }
        digest = _content_hash(content)
        assignment = ChampionAssignment(
            id=_content_id("champion-event", digest),
            data_class=data_class,
            prediction_stage=prediction_stage,
            competition_id=competition_id,
            model_artifact_id=challenger.id,
            one_x_two_calibration_artifact_id=(
                calibrators.one_x_two.id if calibrators.one_x_two else None
            ),
            btts_calibration_artifact_id=calibrators.btts.id if calibrators.btts else None,
            over_2_5_calibration_artifact_id=(
                calibrators.over_2_5.id if calibrators.over_2_5 else None
            ),
            promotion_record_id=record.id,
            event_type=ChampionEventType.PROMOTION,
            reason=record.decision_reason,
            effective_from=timestamp,
            assigned_by=record.approved_by,
            event_hash=digest,
        )
        return self._insert_assignment(assignment)

    def active_champion(
        self,
        data_class: DataClass,
        prediction_stage: PredictionStage,
        *,
        competition_id: UUID | None = None,
        as_of: datetime | None = None,
    ) -> ProductionRegistryStatus:
        cutoff = _utc(as_of or datetime.now(UTC))
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT * FROM champion_assignments
                WHERE data_class = %s AND prediction_stage = %s
                  AND competition_id IS NOT DISTINCT FROM %s
                  AND effective_from <= %s
                ORDER BY effective_from DESC, created_at DESC, id DESC LIMIT 1
                """,
                (data_class.value, prediction_stage.value, competition_id, cutoff),
            )
            row = cursor.fetchone()
        if row is None or row["model_artifact_id"] is None:
            return ProductionRegistryStatus(
                RegistryAvailability.NO_CHAMPION,
                "INSUFFICIENT_EVIDENCE: no production-eligible artifact has been promoted",
                _assignment_from_row(row) if row else None,
            )
        return ProductionRegistryStatus(
            RegistryAvailability.ACTIVE_CHAMPION,
            "active governed champion",
            _assignment_from_row(row),
        )

    def champion_history(
        self,
        data_class: DataClass,
        prediction_stage: PredictionStage,
        *,
        competition_id: UUID | None = None,
    ) -> tuple[ChampionAssignment, ...]:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT * FROM champion_assignments
                WHERE data_class = %s AND prediction_stage = %s
                  AND competition_id IS NOT DISTINCT FROM %s
                ORDER BY effective_from, created_at, id
                """,
                (data_class.value, prediction_stage.value, competition_id),
            )
            return tuple(_assignment_from_row(row) for row in cursor.fetchall())

    def rollback_champion(
        self,
        data_class: DataClass,
        prediction_stage: PredictionStage,
        *,
        assigned_by: str,
        reason: str,
        competition_id: UUID | None = None,
        effective_from: datetime | None = None,
    ) -> ChampionAssignment:
        history = list(
            reversed(
                self.champion_history(data_class, prediction_stage, competition_id=competition_id)
            )
        )
        current = next((value for value in history if value.model_artifact_id), None)
        previous = next(
            (
                value
                for value in history
                if value.model_artifact_id
                and current
                and value.id != current.id
                and value.model_artifact_id != current.model_artifact_id
            ),
            None,
        )
        if current is None or previous is None:
            raise PromotionError("no prior distinct champion is available for rollback")
        timestamp = _utc(effective_from or datetime.now(UTC))
        content = {
            "data_class": data_class.value,
            "prediction_stage": prediction_stage.value,
            "competition_id": str(competition_id) if competition_id else None,
            "model_artifact_id": str(previous.model_artifact_id),
            "source_assignment_id": str(previous.id),
            "event_type": ChampionEventType.ROLLBACK.value,
            "effective_from": timestamp.isoformat(),
            "assigned_by": assigned_by,
            "reason": reason,
            "registry_policy_version": REGISTRY_POLICY_VERSION,
        }
        digest = _content_hash(content)
        return self._insert_assignment(
            ChampionAssignment(
                id=_content_id("champion-event", digest),
                data_class=data_class,
                prediction_stage=prediction_stage,
                competition_id=competition_id,
                model_artifact_id=previous.model_artifact_id,
                one_x_two_calibration_artifact_id=(previous.one_x_two_calibration_artifact_id),
                btts_calibration_artifact_id=previous.btts_calibration_artifact_id,
                over_2_5_calibration_artifact_id=(previous.over_2_5_calibration_artifact_id),
                promotion_record_id=None,
                event_type=ChampionEventType.ROLLBACK,
                reason=reason,
                effective_from=timestamp,
                assigned_by=assigned_by,
                event_hash=digest,
            )
        )

    def clear_champion(
        self,
        data_class: DataClass,
        prediction_stage: PredictionStage,
        *,
        assigned_by: str,
        reason: str,
        competition_id: UUID | None = None,
        effective_from: datetime | None = None,
    ) -> ChampionAssignment:
        timestamp = _utc(effective_from or datetime.now(UTC))
        content = {
            "data_class": data_class.value,
            "prediction_stage": prediction_stage.value,
            "competition_id": str(competition_id) if competition_id else None,
            "event_type": ChampionEventType.CLEAR.value,
            "effective_from": timestamp.isoformat(),
            "assigned_by": assigned_by,
            "reason": reason,
            "registry_policy_version": REGISTRY_POLICY_VERSION,
        }
        digest = _content_hash(content)
        return self._insert_assignment(
            ChampionAssignment(
                id=_content_id("champion-event", digest),
                data_class=data_class,
                prediction_stage=prediction_stage,
                competition_id=competition_id,
                model_artifact_id=None,
                one_x_two_calibration_artifact_id=None,
                btts_calibration_artifact_id=None,
                over_2_5_calibration_artifact_id=None,
                promotion_record_id=None,
                event_type=ChampionEventType.CLEAR,
                reason=reason,
                effective_from=timestamp,
                assigned_by=assigned_by,
                event_hash=digest,
            )
        )

    def _insert_assignment(self, assignment: ChampionAssignment) -> ChampionAssignment:
        self.connection.execute(
            """
            INSERT INTO champion_assignments (
                id, data_class, prediction_stage, competition_id, model_artifact_id,
                one_x_two_calibration_artifact_id, btts_calibration_artifact_id,
                over_2_5_calibration_artifact_id, promotion_record_id, event_type, reason,
                effective_from, assigned_by, registry_policy_version, event_hash, created_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                COALESCE(%s, CURRENT_TIMESTAMP)
            ) ON CONFLICT (event_hash) DO NOTHING
            """,
            (
                assignment.id,
                assignment.data_class.value,
                assignment.prediction_stage.value,
                assignment.competition_id,
                assignment.model_artifact_id,
                assignment.one_x_two_calibration_artifact_id,
                assignment.btts_calibration_artifact_id,
                assignment.over_2_5_calibration_artifact_id,
                assignment.promotion_record_id,
                assignment.event_type.value,
                assignment.reason,
                assignment.effective_from,
                assignment.assigned_by,
                assignment.registry_policy_version,
                assignment.event_hash,
                assignment.created_at,
            ),
        )
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("SELECT * FROM champion_assignments WHERE id = %s", (assignment.id,))
            row = cursor.fetchone()
        if row is None:
            raise RegistryError("champion event registration failed")
        return _assignment_from_row(row)

    def persist_prediction_snapshot(self, snapshot: PredictionSnapshot) -> PredictionSnapshot:
        if snapshot.registry_role is RegistryRole.CHAMPION:
            active = self.active_champion(
                snapshot.data_class,
                snapshot.prediction_stage,
                as_of=snapshot.prediction_timestamp,
            )
            if (
                active.assignment is None
                or active.assignment.model_artifact_id != snapshot.model_artifact_id
            ):
                raise CompatibilityError(
                    "champion snapshot model does not match the active governed pointer"
                )
        self.connection.execute(
            """
            INSERT INTO prediction_snapshots (
                id, prediction_snapshot_schema_version, fixture_id, feature_snapshot_id,
                prediction_timestamp, prediction_stage, registry_role, model_artifact_id,
                model_specification_version, raw_probabilities, raw_lambdas, model_diagnostics,
                one_x_two_calibration_artifact_id, btts_calibration_artifact_id,
                over_2_5_calibration_artifact_id, calibration_state,
                calibrated_probabilities, data_class, feq_snapshot, content_hash, code_commit,
                created_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, COALESCE(%s, CURRENT_TIMESTAMP)
            ) ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                snapshot.id,
                snapshot.prediction_snapshot_schema_version,
                snapshot.fixture_id,
                snapshot.feature_snapshot_id,
                snapshot.prediction_timestamp,
                snapshot.prediction_stage.value,
                snapshot.registry_role.value,
                snapshot.model_artifact_id,
                snapshot.model_specification_version,
                Jsonb(snapshot.raw_probabilities),
                Jsonb(snapshot.raw_lambdas),
                Jsonb(snapshot.model_diagnostics),
                snapshot.one_x_two_calibration_artifact_id,
                snapshot.btts_calibration_artifact_id,
                snapshot.over_2_5_calibration_artifact_id,
                snapshot.calibration_state.value,
                Jsonb(snapshot.calibrated_probabilities)
                if snapshot.calibrated_probabilities is not None
                else None,
                snapshot.data_class.value,
                Jsonb(snapshot.feq_snapshot),
                snapshot.content_hash,
                snapshot.code_commit,
                snapshot.created_at,
            ),
        )
        return self.get_prediction_snapshot(snapshot.id)

    def get_prediction_snapshot(self, snapshot_id: UUID) -> PredictionSnapshot:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "SELECT id,prediction_snapshot_schema_version,fixture_id,feature_snapshot_id,"
                "prediction_timestamp,prediction_stage,registry_role,model_artifact_id,"
                "model_specification_version,raw_probabilities,raw_lambdas,model_diagnostics,"
                "one_x_two_calibration_artifact_id,btts_calibration_artifact_id,"
                "over_2_5_calibration_artifact_id,calibration_state,calibrated_probabilities,"
                "data_class,feq_snapshot,content_hash,code_commit,"
                "created_at FROM prediction_snapshots WHERE id = %s LIMIT 1",
                (snapshot_id,),
            )
            row = cursor.fetchone()
        if row is None:
            raise RegistryError(f"unknown prediction snapshot {snapshot_id}")
        return _prediction_from_row(row)


def run_local_registry_smoke(database_url: str) -> dict[str, Any]:
    """Exercise M7 with synthetic rows and roll the entire smoke transaction back."""

    with psycopg.connect(database_url) as connection:
        try:
            suffix = str(uuid4())
            competition_id = connection.execute(
                """
                INSERT INTO competitions (canonical_name, association_code, competition_type)
                VALUES (%s, 'GB', 'DOMESTIC_LEAGUE') RETURNING id
                """,
                (f"M7 Local Smoke {suffix}",),
            ).fetchone()[0]
            season_id = connection.execute(
                """
                INSERT INTO competition_seasons (competition_id, season_label)
                VALUES (%s, 'SYNTHETIC') RETURNING id
                """,
                (competition_id,),
            ).fetchone()[0]
            home_team_id = connection.execute(
                """
                INSERT INTO teams (canonical_name, team_class)
                VALUES (%s, 'SENIOR_MEN') RETURNING id
                """,
                (f"M7 Smoke Home {suffix}",),
            ).fetchone()[0]
            away_team_id = connection.execute(
                """
                INSERT INTO teams (canonical_name, team_class)
                VALUES (%s, 'SENIOR_MEN') RETURNING id
                """,
                (f"M7 Smoke Away {suffix}",),
            ).fetchone()[0]
            prediction_time = datetime.now(UTC)
            fixture_id = connection.execute(
                """
                INSERT INTO fixtures (
                    competition_season_id, home_team_id, away_team_id, kickoff_at
                ) VALUES (%s, %s, %s, %s) RETURNING id
                """,
                (season_id, home_team_id, away_team_id, prediction_time + timedelta(hours=2)),
            ).fetchone()[0]
            feature_hash = f"m7-smoke-feature-{suffix}"
            feature_snapshot_id = connection.execute(
                """
                INSERT INTO feature_snapshots (
                    fixture_id, prediction_timestamp, prediction_stage, feature_schema_version,
                    data_contract_version, feature_configuration_version, data_class,
                    feature_payload, missingness_metadata, provenance_summary, feq_inputs,
                    content_hash
                ) VALUES (
                    %s, %s, 'EARLY', %s, %s, 'feature-config-v1.0.0', 'MODEL_BASIC',
                    %s, %s, %s, %s, %s
                ) RETURNING id
                """,
                (
                    fixture_id,
                    prediction_time,
                    "features-v1.0.0",
                    "data-v1.0.0",
                    Jsonb({}),
                    Jsonb({}),
                    Jsonb({"provider_calls": 0, "network_calls": 0}),
                    Jsonb({"history": {"status": "SYNTHETIC"}}),
                    feature_hash,
                ),
            ).fetchone()[0]
            feature = FeatureSnapshot(
                fixture_id=fixture_id,
                prediction_timestamp=prediction_time,
                prediction_stage=PredictionStage.EARLY,
                feature_schema_version="features-v1.0.0",
                data_contract_version="data-v1.0.0",
                feature_configuration_version="feature-config-v1.0.0",
                data_class=DataClass.MODEL_BASIC,
                features={},
                missingness_metadata={},
                provenance_summary={"provider_calls": 0, "network_calls": 0},
                feq_inputs={"history": {"status": "SYNTHETIC"}},
                content_hash=feature_hash,
            )
            code_commit = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            model = ModelArtifact.create(
                model_variant=GoalModelVariant.DIXON_COLES,
                training_cutoff=prediction_time - timedelta(days=1),
                training_data_fingerprint="synthetic-insufficient-history",
                feature_schema_version=feature.feature_schema_version,
                data_contract_version=feature.data_contract_version,
                data_class=feature.data_class,
                prediction_stage=feature.prediction_stage,
                fitting_configuration={
                    "goal_model_configuration_version": GOAL_MODEL_CONFIGURATION_VERSION
                },
                hyperparameters={"half_life_days": 90.0, "l2_penalty": 0.1},
                fitted_parameters={
                    "competition_intercepts": {str(competition_id): 0.1},
                    "home_advantages": {str(competition_id): 0.2},
                    "attack": {str(home_team_id): 0.1, str(away_team_id): -0.1},
                    "defence": {str(home_team_id): -0.05, str(away_team_id): 0.05},
                    "rho": -0.04,
                },
                source_evaluation_report_id="synthetic-insufficient-report",
                source_evaluation_report_hash="synthetic-insufficient-report",
                code_commit=code_commit,
                status=ArtifactStatus.RESEARCH_ONLY,
            )
            service = RegistryService(connection)
            model = service.register_challenger(model)
            calibrator = service.register_calibration_artifact(
                CalibrationArtifact.create(
                    model_artifact=model,
                    calibration_method=CalibrationMethod.PLATT,
                    target_domain=CalibrationDomain.BTTS,
                    fitting_sample_fingerprint="synthetic-oof-five-samples",
                    calibration_configuration={"fit_source": "OOF_DEVELOPMENT_ONLY"},
                    fitted_parameters={"intercept": 0.0, "slope": 1.0},
                    sample_count=5,
                    evidence_state=EvidenceState.INSUFFICIENT_EVIDENCE,
                    status=ArtifactStatus.RESEARCH_ONLY,
                )
            )
            bundle = CalibrationBundle(btts=calibrator)
            raw = infer_with_artifact(
                model,
                feature,
                competition_id=competition_id,
                home_team_id=home_team_id,
                away_team_id=away_team_id,
            )
            application = apply_calibrators(raw, model, bundle)
            snapshot = service.persist_prediction_snapshot(
                build_prediction_snapshot(
                    feature_snapshot_id=feature_snapshot_id,
                    feature_snapshot=feature,
                    model_artifact=model,
                    result=raw,
                    calibration=application,
                    calibrators=bundle,
                    registry_role=RegistryRole.RESEARCH,
                    code_commit=code_commit,
                )
            )
            evidence = PromotionEvidence(
                evaluation_report_id=model.source_evaluation_report_id,
                evaluation_report_hash=model.source_evaluation_report_hash,
                sample_sufficiency=EvidenceState.INSUFFICIENT_EVIDENCE,
                final_holdout_sample_count=0,
                data_integrity_passed=True,
                proper_scoring_acceptable=False,
                calibration_acceptable=False,
                subgroup_status=SubgroupStatus.BLOCKING,
                subgroup_warnings=("insufficient synthetic subgroup evidence",),
                cost_complexity_acceptable=True,
                scoring_deltas={},
                calibration_deltas={},
                cost_complexity_effect={"external_cost_gbp": 0.0},
            )
            promotion = service.register_promotion_record(
                evaluate_promotion(model, None, evidence, approved_by="local-smoke")
            )
            try:
                service.promote(
                    promotion,
                    data_class=model.data_class,
                    prediction_stage=model.prediction_stage,
                )
            except PromotionError as error:
                promotion_block = str(error)
            else:  # pragma: no cover - a safety tripwire
                raise AssertionError("insufficient synthetic evidence was promoted")
            registry_status = service.active_champion(
                model.data_class,
                model.prediction_stage,
                competition_id=competition_id,
            )
            return {
                "model_artifact_status": model.status.value,
                "calibration_evidence_state": calibrator.evidence_state.value,
                "prediction_snapshot_id": str(snapshot.id),
                "calibration_state": snapshot.calibration_state.value,
                "raw_probabilities_preserved": bool(snapshot.raw_probabilities),
                "promotion_decision": promotion.decision.value,
                "promotion_block": promotion_block,
                "production_registry_status": registry_status.availability.value,
                "production_registry_reason": registry_status.reason,
                "provider_calls": 0,
                "network_calls": 0,
                "ai_calls": 0,
                "external_cost_gbp": 0.0,
                "transaction": "ROLLED_BACK",
            }
        finally:
            connection.rollback()


def verify_canonical_m6_report(
    samples: tuple[Any, ...],
    report: dict[str, Any],
) -> dict[str, Any]:
    """Reproduce the supplied immutable scientific report without changing identity."""

    selected = report.get("selected_candidate")
    if selected != {"half_life_days": 30.0, "l2_penalty": 1.0}:
        raise RegistryError("canonical M6 selected candidate is not 30-day/L2 1.0")
    serialized_candidates = report.get("hyperparameter_candidates")
    if serialized_candidates:
        try:
            candidates = tuple(
                GoalHyperparameterCandidate(
                    float(candidate["half_life_days"]),
                    float(candidate["l2_penalty"]),
                )
                for candidate in serialized_candidates
            )
        except (KeyError, TypeError, ValueError) as error:
            raise RegistryError("canonical M6 candidate grid is malformed") from error
    else:
        candidates = canonical_shadow_candidate_grid()

    plan = build_walk_forward_plan(samples)
    rerun = build_evaluation_report(
        samples=samples,
        plan=plan,
        code_commit=str(report.get("code_commit", "")),
        candidates=candidates,
    )
    if rerun["report_id"] != report.get("report_id"):
        raise RegistryError("canonical M6 report did not reproduce independently")
    if int(report.get("dataset_sample_count", 0)) != len(samples):
        raise RegistryError("canonical M6 dataset sample count does not match its cohort")
    if int(report.get("eligible_sample_count", 0)) != sum(sample.eligible for sample in samples):
        raise RegistryError("canonical M6 eligible sample count does not match its cohort")
    if not plan.development.folds or not plan.final_holdout.samples:
        raise RegistryError("canonical M6 plan lacks development folds or final holdout")
    for fold in plan.development.folds:
        if fold.training_samples[-1].kickoff >= fold.validation_samples[0].kickoff:
            raise RegistryError("canonical M6 development fold is not chronological")
    development_ids = {sample.fixture_id for sample in plan.development.samples}
    holdout_ids = {sample.fixture_id for sample in plan.final_holdout.samples}
    if development_ids & holdout_ids:
        raise RegistryError("canonical M6 development and final holdout overlap")
    b3 = report.get("metrics", {}).get("B3_DIXON_COLES")
    if not isinstance(b3, dict) or int(b3.get("sample_count", 0)) <= 0:
        raise RegistryError("canonical M6 B3 metrics are unavailable or unexpected")
    return {
        "report_id": report["report_id"],
        "reproduced": True,
        "eligible_sample_count": report["eligible_sample_count"],
        "development_fold_count": len(plan.development.folds),
        "development_sample_count": len(plan.development.samples),
        "final_holdout_sample_count": len(plan.final_holdout.samples),
        "final_holdout_excluded_from_selection": True,
        "selected_candidate": selected,
        "b3_metrics": b3,
        "dataset_fingerprint": report["dataset_fingerprint"],
        "provider_calls": 0,
        "network_calls": 0,
        "external_cost_gbp": 0.0,
    }


def prepare_team_specific_shadow_activation(
    connection: psycopg.Connection[Any],
    *,
    code_commit: str,
    canonical_report: dict[str, Any],
    canonical_verification_cutoff: datetime | None = None,
    canonical_snapshot_cutoff: datetime | None = None,
) -> tuple[dict[str, Any], FittedGoalParameters, ModelArtifact]:
    """Build the governed team-specific B3 prospective challenger."""

    samples = tuple(ResearchDatasetBuilder(connection, persist_feature_snapshots=False).build())
    if canonical_verification_cutoff is None:
        verification_samples = samples
    else:
        historical_samples = tuple(
            ResearchDatasetBuilder(
                connection,
                persist_feature_snapshots=False,
                snapshot_created_before=canonical_snapshot_cutoff,
                canonical_created_before=canonical_snapshot_cutoff,
            ).build()
        )
        verification_samples = tuple(
            sample
            for sample in historical_samples
            if sample.target_observed_at <= canonical_verification_cutoff
        )
    verification = verify_canonical_m6_report(verification_samples, canonical_report)
    selected = canonical_report["selected_candidate"]
    candidate = GoalHyperparameterCandidate(
        float(selected["half_life_days"]),
        float(selected["l2_penalty"]),
    )
    fit_samples = provisional_shadow_fit_samples(samples)
    parameters = fit_selected_shadow_goal_parameters(samples, candidate)
    repeated = fit_selected_shadow_goal_parameters(tuple(reversed(samples)), candidate)
    if parameters != repeated:
        raise RegistryError("team-specific B3 deployment refit is not deterministic")
    effects = team_effect_diagnostics(parameters)
    if effects.nonzero_attack_count != effects.team_count:
        raise RegistryError("team-specific B3 contains a zero attack fallback")
    if effects.nonzero_defence_count != effects.team_count:
        raise RegistryError("team-specific B3 contains a zero defence fallback")
    if not -0.30 <= parameters.rho <= 0.30:
        raise RegistryError("team-specific B3 rho is outside the canonical fitted region")
    competition_ids = sorted(parameters.competition_intercepts, key=str)
    team_ids = sorted(parameters.attack, key=str)
    configuration = {
        "permission": "SHADOW_ONLY",
        "evidence_classification": "INSUFFICIENT_EVIDENCE_FOR_PRODUCTION",
        "canonical_sufficiency_state": canonical_report["sample_sufficiency_status"],
        "model_variant": GoalModelVariant.DIXON_COLES.value,
        "prediction_stage": PredictionStage.EARLY.value,
        "data_class": DataClass.MODEL_BASIC.value,
        "fit_source": (
            "M6_FROZEN_B3_EXPANDED_ELIGIBLE_RESULTS_PROSPECTIVE_REFIT"
            if canonical_verification_cutoff is not None
            else "M6_ALL_ELIGIBLE_COMPLETED_RESULTS_PROSPECTIVE_REFIT"
        ),
        "fit_sample_count": len(fit_samples),
        "m6_eligible_sample_count": canonical_report["eligible_sample_count"],
        "fit_dataset_fingerprint": dataset_fingerprint(fit_samples),
        "fit_sample_data_classes": sorted({sample.data_class.value for sample in fit_samples}),
        "competition_ids": [str(value) for value in competition_ids],
        "competitions": sorted({sample.competition_name for sample in fit_samples}),
        "inference_scope": {
            "policy": "STRICT_FITTED_COMPETITION_AND_BOTH_TEAMS",
            "competition_ids": [str(value) for value in competition_ids],
            "team_ids": [str(value) for value in team_ids],
            "competition_count": len(competition_ids),
            "team_count": len(team_ids),
            "data_classes": [DataClass.MODEL_BASIC.value],
            "prediction_stages": [PredictionStage.EARLY.value],
        },
        "training_cutoff": parameters.training_cutoff.isoformat(),
        "selected_hyperparameters": asdict(candidate),
        "selection_basis": "M6_DEVELOPMENT_FOLDS_FINAL_HOLDOUT_EXCLUDED_FROM_SELECTION",
        "calibration_state": CalibrationState.UNAVAILABLE.value,
        "unseen_fixture_scope_policy": "REJECT_INCOMPATIBLE_COMPETITION_OR_TEAM",
        "route_kind": TEAM_SPECIFIC_SHADOW_ROUTE,
        "route_label": "Dixon–Coles · Team-specific",
        "production_promotion_allowed": False,
        "performance_claimed": False,
        "provider_calls": 0,
        "network_calls": 0,
        "external_cost_gbp": 0.0,
    }
    if canonical_verification_cutoff is not None:
        configuration.update(
            {
                "parent_artifact_id": str(M13_7_TEAM_SPECIFIC_ARTIFACT_ID),
                "canonical_verification_cutoff": canonical_verification_cutoff.isoformat(),
                "model_selection_reopened": False,
            }
        )
    artifact_report = {**canonical_report, "code_commit": code_commit}
    artifact = model_artifact_from_m6(
        artifact_report,
        parameters,
        model_variant=GoalModelVariant.DIXON_COLES,
        data_class=DataClass.MODEL_BASIC,
        prediction_stage=PredictionStage.EARLY,
        requested_status=ArtifactStatus.SHADOW_ELIGIBLE,
        shadow_configuration=configuration,
    )
    return {"verification": verification, "activation": configuration}, parameters, artifact


def prepare_shadow_activation(
    connection: psycopg.Connection[Any],
    *,
    code_commit: str,
) -> tuple[dict[str, Any], FittedGoalParameters, ModelArtifact]:
    """Build the first real-history, explicitly shadow-only model artifact."""

    samples = ResearchDatasetBuilder(connection, persist_feature_snapshots=False).build()
    candidate = GoalHyperparameterCandidate(180.0, 1.0)
    competition_rows = connection.execute(
        """SELECT id FROM competitions
           WHERE coverage_status IN ('ACTIVE', 'SPECIAL_CASE')
             AND competition_type = 'DOMESTIC_LEAGUE'
           ORDER BY id"""
    ).fetchall()
    team_rows = connection.execute(
        """SELECT id FROM teams WHERE is_active AND team_class = 'SENIOR_MEN' ORDER BY id"""
    ).fetchall()
    scope_competitions = tuple(row[0] for row in competition_rows)
    scope_teams = tuple(row[0] for row in team_rows)
    report = build_shadow_activation_report(
        samples=samples,
        code_commit=code_commit,
        candidate=candidate,
        inference_scope={
            "policy": "POOLED_B2_COMPLETE_SHRINKAGE_WITHIN_ACTIVE_SCOPE",
            "competition_ids": [str(value) for value in scope_competitions],
            "team_ids": [str(value) for value in scope_teams],
            "competition_count": len(scope_competitions),
            "team_count": len(scope_teams),
            "data_classes": [DataClass.MODEL_BASIC.value],
            "prediction_stages": [PredictionStage.EARLY.value],
        },
    )
    fitted = fit_provisional_shadow_goal_parameters(samples, candidate)
    fit_samples = tuple(sample for sample in samples if sample.eligible)
    competition_counts: dict[UUID, int] = {}
    for sample in fit_samples:
        competition_counts[sample.competition_id] = (
            competition_counts.get(sample.competition_id, 0) + 1
        )
    weight = sum(competition_counts.values())
    pooled_intercept = (
        math.fsum(
            fitted.competition_intercepts[key] * count for key, count in competition_counts.items()
        )
        / weight
    )
    pooled_advantage = (
        math.fsum(fitted.home_advantages[key] * count for key, count in competition_counts.items())
        / weight
    )
    parameters = FittedGoalParameters(
        competition_intercepts={key: pooled_intercept for key in scope_competitions},
        home_advantages={key: pooled_advantage for key in scope_competitions},
        attack={key: 0.0 for key in scope_teams},
        defence={key: 0.0 for key in scope_teams},
        rho=0.0,
        half_life_days=fitted.half_life_days,
        l2_penalty=fitted.l2_penalty,
        training_cutoff=fitted.training_cutoff,
        iterations=fitted.iterations,
    )
    artifact = model_artifact_from_m6(
        report,
        parameters,
        model_variant=GoalModelVariant.INDEPENDENT_POISSON,
        data_class=DataClass.MODEL_BASIC,
        prediction_stage=PredictionStage.EARLY,
        requested_status=ArtifactStatus.SHADOW_ELIGIBLE,
    )
    return report, parameters, artifact


def shadow_activation_inference_smoke(
    connection: psycopg.Connection[Any],
    artifact: ModelArtifact,
    *,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    """Prove deterministic raw inference for an in-scope due fixture without writes."""

    from .shadow import ShadowService

    now = _utc(as_of or datetime.now(UTC))
    due = ShadowService(connection).due_fixtures(now)
    skipped: list[dict[str, str]] = []
    for plan in due:
        feature = FeatureEngine(connection).build_snapshot(
            fixture_id=plan.fixture_id,
            prediction_timestamp=now,
            prediction_stage=plan.stage,
        )
        if (
            feature.data_class is not artifact.data_class
            or feature.prediction_stage is not artifact.prediction_stage
        ):
            skipped.append(
                {
                    "fixture_id": str(plan.fixture_id),
                    "stage": plan.stage.value,
                    "reason": (
                        f"INCOMPATIBLE_ROUTE:{feature.data_class.value}:"
                        f"{feature.prediction_stage.value}"
                    ),
                }
            )
            continue
        row = connection.execute(
            """SELECT season.competition_id, fixture.home_team_id, fixture.away_team_id
               FROM fixtures AS fixture
               JOIN competition_seasons AS season
                 ON season.id = fixture.competition_season_id
               WHERE fixture.id = %s""",
            (plan.fixture_id,),
        ).fetchone()
        if row is None:
            continue
        try:
            first = infer_with_artifact(
                artifact,
                feature,
                competition_id=row[0],
                home_team_id=row[1],
                away_team_id=row[2],
            )
            second = infer_with_artifact(
                artifact,
                feature,
                competition_id=row[0],
                home_team_id=row[1],
                away_team_id=row[2],
            )
        except CompatibilityError as error:
            skipped.append(
                {
                    "fixture_id": str(plan.fixture_id),
                    "stage": plan.stage.value,
                    "reason": str(error),
                }
            )
            continue
        raw = apply_calibrators(first, artifact)
        one_x_two = raw.raw_probabilities[CalibrationDomain.ONE_X_TWO.value]
        btts = raw.raw_probabilities[CalibrationDomain.BTTS.value]
        over_2_5 = raw.raw_probabilities[CalibrationDomain.OVER_2_5.value]
        return {
            "status": "RAW_SHADOW_FORECAST_READY",
            "fixture_id": str(plan.fixture_id),
            "stage": plan.stage.value,
            "artifact_id": str(artifact.id),
            "deterministic_repeatability": first == second,
            "lambda_home": first.lambda_home,
            "lambda_away": first.lambda_away,
            "valid_lambdas": (
                math.isfinite(first.lambda_home)
                and math.isfinite(first.lambda_away)
                and first.lambda_home > 0
                and first.lambda_away > 0
            ),
            "one_x_two": one_x_two,
            "one_x_two_simplex_valid": math.isclose(
                math.fsum(one_x_two.values()), 1.0, abs_tol=PROBABILITY_TOLERANCE
            ),
            "btts": btts,
            "btts_complementary": math.isclose(
                math.fsum(btts.values()), 1.0, abs_tol=PROBABILITY_TOLERANCE
            ),
            "over_2_5": over_2_5,
            "over_2_5_complementary": math.isclose(
                math.fsum(over_2_5.values()), 1.0, abs_tol=PROBABILITY_TOLERANCE
            ),
            "calibration_state": raw.state.value,
            "registry_role": RegistryRole.CHALLENGER.value,
            "market_inputs": 0,
            "provider_calls": 0,
            "network_calls": 0,
            "external_cost_gbp": 0.0,
        }
    return {
        "status": "NO_COMPATIBLE_DUE_FIXTURE",
        "due_stage_count": len(due),
        "artifact_id": str(artifact.id),
        "skipped": skipped,
        "provider_calls": 0,
        "network_calls": 0,
        "external_cost_gbp": 0.0,
    }


def activate_shadow_artifact(
    database_url: str,
    *,
    dry_run: bool,
    output_directory: Path,
) -> dict[str, Any]:
    code_commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    with psycopg.connect(database_url) as connection:
        report, parameters, artifact = prepare_shadow_activation(
            connection,
            code_commit=code_commit,
        )
        smoke = shadow_activation_inference_smoke(connection, artifact)
        if dry_run:
            connection.rollback()
            registered = False
        else:
            write_evaluation_report(report, output_directory)
            artifact = RegistryService(connection).register_challenger(artifact)
            connection.commit()
            registered = True
        activation = report["shadow_activation"]
        return {
            "status": "SHADOW_ARTIFACT_REGISTERED" if registered else "SHADOW_ARTIFACT_READY",
            "registered": registered,
            "artifact_id": str(artifact.id),
            "artifact_hash": artifact.artifact_hash,
            "artifact_status": artifact.status.value,
            "model_variant": artifact.model_variant.value,
            "prediction_stage": artifact.prediction_stage.value,
            "data_class": artifact.data_class.value,
            "canonical_dataset_sample_count": report["dataset_sample_count"],
            "training_fixture_count": activation["fit_sample_count"],
            "fit_sample_count": activation["fit_sample_count"],
            "m6_eligible_sample_count": report["eligible_sample_count"],
            "evidence_classification": activation["evidence_classification"],
            "sample_sufficiency_status": report["sample_sufficiency_status"],
            "training_cutoff": parameters.training_cutoff.isoformat(),
            "dataset_fingerprint": artifact.training_data_fingerprint,
            "canonical_dataset_fingerprint": report["dataset_fingerprint"],
            "inference_scope": activation["inference_scope"],
            "report_id": report["report_id"],
            "selection_basis": activation["selection_basis"],
            "calibration_state": activation["calibration_state"],
            "inference_smoke": smoke,
            "provider_calls": 0,
            "network_calls": 0,
            "ai_calls": 0,
            "external_cost_gbp": 0.0,
        }


def _team_specific_numerical_audit(
    connection: psycopg.Connection[Any],
    parameters: FittedGoalParameters,
) -> dict[str, Any]:
    samples = provisional_shadow_fit_samples(
        ResearchDatasetBuilder(connection, persist_feature_snapshots=False).build()
    )
    teams_by_competition: dict[UUID, set[UUID]] = {}
    for sample in samples:
        teams_by_competition.setdefault(sample.competition_id, set()).update(
            (sample.home_team_id, sample.away_team_id)
        )
    combination_count = 0
    minimum_lambda = math.inf
    maximum_lambda = 0.0
    maximum_tail = 0.0
    maximum_normalization_residual = 0.0
    for competition_id, teams in teams_by_competition.items():
        for home_team_id in sorted(teams, key=str):
            for away_team_id in sorted(teams, key=str):
                if home_team_id == away_team_id:
                    continue
                model_input = GoalModelInput(
                    competition_scoring_intercept=parameters.competition_intercepts[competition_id],
                    home_advantage_log=parameters.home_advantages[competition_id],
                    home_attack_log_strength=parameters.attack[home_team_id],
                    home_defence_log_strength=parameters.defence[home_team_id],
                    away_attack_log_strength=parameters.attack[away_team_id],
                    away_defence_log_strength=parameters.defence[away_team_id],
                    data_class=DataClass.MODEL_BASIC,
                    dixon_coles_rho=parameters.rho,
                )
                inference = infer_goal_model(model_input, variant=GoalModelVariant.DIXON_COLES)
                if inference.result is None:
                    raise RegistryError(
                        f"B3 numerical audit failed: {inference.eligibility.reason}"
                    )
                result = inference.result
                probabilities = (
                    result.one_x_two.home,
                    result.one_x_two.draw,
                    result.one_x_two.away,
                )
                if not math.isclose(math.fsum(probabilities), 1.0, abs_tol=1e-10):
                    raise RegistryError("B3 numerical audit found an invalid 1X2 simplex")
                if not math.isclose(result.btts.yes + result.btts.no, 1.0, abs_tol=1e-10):
                    raise RegistryError("B3 numerical audit found invalid BTTS probabilities")
                if not math.isclose(
                    result.over_under_2_5.yes + result.over_under_2_5.no,
                    1.0,
                    abs_tol=1e-10,
                ):
                    raise RegistryError("B3 numerical audit found invalid totals probabilities")
                score_probabilities = tuple(
                    value for row in result.joint_score_probabilities for value in row
                )
                if any(not math.isfinite(value) or value < 0 for value in score_probabilities):
                    raise RegistryError("B3 numerical audit found an invalid score probability")
                minimum_lambda = min(minimum_lambda, result.lambda_home, result.lambda_away)
                maximum_lambda = max(maximum_lambda, result.lambda_home, result.lambda_away)
                maximum_tail = max(maximum_tail, result.omitted_joint_tail_probability)
                maximum_normalization_residual = max(
                    maximum_normalization_residual, abs(result.normalization_residual)
                )
                combination_count += 1
    if maximum_tail > 1e-8:
        raise RegistryError("B3 numerical audit exceeded the adaptive score-grid tail limit")
    return {
        "competition_team_combinations": combination_count,
        "positive_lambdas": minimum_lambda > 0,
        "minimum_lambda": minimum_lambda,
        "maximum_lambda": maximum_lambda,
        "finite_probabilities": True,
        "one_x_two_simplex_valid": True,
        "btts_complementary": True,
        "over_under_complementary": True,
        "dixon_coles_adjustment_valid": True,
        "negative_score_probabilities": 0,
        "maximum_omitted_joint_tail_probability": maximum_tail,
        "maximum_normalization_residual": maximum_normalization_residual,
    }


def _current_forecast_audit(
    connection: psycopg.Connection[Any],
    *,
    as_of: datetime,
    preferred_artifact_id: UUID | None = None,
) -> dict[str, Any]:
    rows = connection.execute(
        """WITH upcoming AS (
             SELECT fixture.id, fixture.kickoff_at, home.canonical_name AS home,
                    away.canonical_name AS away
             FROM fixtures AS fixture
             JOIN teams AS home ON home.id = fixture.home_team_id
             JOIN teams AS away ON away.id = fixture.away_team_id
             WHERE fixture.fixture_status IN ('SCHEDULED','POSTPONED')
               AND fixture.kickoff_at > %s
             ORDER BY fixture.kickoff_at, fixture.id LIMIT 12
           )
           SELECT upcoming.id, upcoming.home, upcoming.away, upcoming.kickoff_at,
                  prediction.id AS prediction_id, prediction.model_artifact_id,
                  prediction.raw_probabilities, prediction.raw_lambdas,
                  artifact.model_variant, artifact.fitted_parameters,
                  artifact.fitting_configuration
           FROM upcoming
           LEFT JOIN LATERAL (
             SELECT value.* FROM prediction_snapshots AS value
             WHERE value.fixture_id = upcoming.id AND value.registry_role = 'CHALLENGER'
             ORDER BY CASE WHEN value.model_artifact_id = %s THEN 1 ELSE 0 END DESC,
                      value.prediction_timestamp DESC, value.created_at DESC, value.id DESC
             LIMIT 1
           ) AS prediction ON TRUE
           LEFT JOIN model_artifacts AS artifact ON artifact.id = prediction.model_artifact_id
           ORDER BY upcoming.kickoff_at, upcoming.id""",
        (as_of, preferred_artifact_id),
    ).fetchall()
    forecasts: list[ForecastDiagnostic] = []
    details: list[dict[str, Any]] = []
    for row in rows:
        if row[4] is None:
            continue
        raw = row[6]
        one_x_two = raw[CalibrationDomain.ONE_X_TWO.value]
        lambdas = row[7]
        fitted = row[9]
        fixture = connection.execute(
            "SELECT home_team_id, away_team_id FROM fixtures WHERE id = %s", (row[0],)
        ).fetchone()
        effects = [
            float(fitted.get(channel, {}).get(str(team_id), 0.0))
            for team_id in fixture
            for channel in ("attack", "defence")
        ]
        pooled = not any(abs(value) > 1e-12 for value in effects)
        forecast = ForecastDiagnostic(
            fixture_id=row[0],
            one_x_two=(
                float(one_x_two["home"]),
                float(one_x_two["draw"]),
                float(one_x_two["away"]),
            ),
            lambdas=(float(lambdas["home"]), float(lambdas["away"])),
            uses_nonzero_team_effect=not pooled,
            uses_pooled_fallback=pooled,
        )
        forecasts.append(forecast)
        details.append(
            {
                "fixture_id": str(row[0]),
                "fixture": f"{row[1]} · {row[2]}",
                "kickoff": row[3].isoformat(),
                "prediction_snapshot_id": str(row[4]),
                "model_artifact_id": str(row[5]),
                "model_variant": row[8],
                "route_label": (row[10] or {}).get("route_label"),
                "one_x_two": forecast.one_x_two,
                "lambdas": forecast.lambdas,
                "uses_team_specific_effects": not pooled,
                "uses_pooled_baseline": pooled,
            }
        )
    summary = asdict(forecast_differentiation(forecasts))
    return {"summary": summary, "forecasts": details}


def activate_team_specific_shadow_artifact(
    database_url: str,
    *,
    dry_run: bool,
    report_path: Path,
    expanded: bool = False,
) -> dict[str, Any]:
    """Verify, register and prospectively capture the governed B3 challenger."""

    code_commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()
    canonical_report = json.loads(report_path.read_text(encoding="utf-8"))
    now = datetime.now(UTC)
    with psycopg.connect(database_url) as connection:
        registry = RegistryService(connection)
        previous_artifact = (
            registry.get_model_artifact(M13_7_TEAM_SPECIFIC_ARTIFACT_ID) if expanded else None
        )
        previous_hash = previous_artifact.artifact_hash if previous_artifact else None
        previous_predictions_before = (
            tuple(
                connection.execute(
                    """SELECT id, content_hash FROM prediction_snapshots
                       WHERE model_artifact_id = %s ORDER BY id""",
                    (previous_artifact.id,),
                ).fetchall()
            )
            if previous_artifact
            else ()
        )
        metadata, parameters, artifact = prepare_team_specific_shadow_activation(
            connection,
            code_commit=code_commit,
            canonical_report=canonical_report,
            canonical_verification_cutoff=(
                previous_artifact.training_cutoff if previous_artifact else None
            ),
            canonical_snapshot_cutoff=previous_artifact.created_at if previous_artifact else None,
        )
        numerical = _team_specific_numerical_audit(connection, parameters)
        effects = team_effect_diagnostics(parameters)
        before = _current_forecast_audit(connection, as_of=now)
        strict_rows = connection.execute(
            """WITH upcoming AS (
                 SELECT id, competition_season_id, home_team_id, away_team_id
                 FROM fixtures
                 WHERE fixture_status IN ('SCHEDULED','POSTPONED')
                   AND kickoff_at > %s
                 ORDER BY kickoff_at, id LIMIT 12
               )
               SELECT upcoming.id, season.competition_id,
                      upcoming.home_team_id, upcoming.away_team_id
               FROM upcoming
               JOIN competition_seasons AS season
                 ON season.id = upcoming.competition_season_id
               WHERE season.competition_id = ANY(%s)
                 AND upcoming.home_team_id = ANY(%s)
                 AND upcoming.away_team_id = ANY(%s)
               ORDER BY upcoming.id""",
            (
                now,
                list(parameters.competition_intercepts),
                list(parameters.attack),
                list(parameters.attack),
            ),
        ).fetchall()
        strict_fixture_ids = tuple(row[0] for row in strict_rows)
        previous_competitions = (
            {UUID(value) for value in previous_artifact.fitted_parameters["competition_intercepts"]}
            if previous_artifact
            else set()
        )
        previous_teams = (
            {UUID(value) for value in previous_artifact.fitted_parameters["attack"]}
            if previous_artifact
            else set()
        )
        previous_compatible_fixture_ids = tuple(
            row[0]
            for row in strict_rows
            if row[1] in previous_competitions
            and row[2] in previous_teams
            and row[3] in previous_teams
        )
        expanded_only_fixture_ids = tuple(
            value for value in strict_fixture_ids if value not in previous_compatible_fixture_ids
        )
        baseline = connection.execute(
            """SELECT id FROM model_artifacts
               WHERE status = 'SHADOW_ELIGIBLE'
                 AND model_variant = 'INDEPENDENT_POISSON'
                 AND fitting_configuration->>'unseen_fixture_scope_policy'
                     = 'POOLED_B2_COMPLETE_SHRINKAGE_WITHIN_ACTIVE_SCOPE'
               ORDER BY (fitting_configuration->>'fit_sample_count')::integer DESC NULLS LAST,
                        created_at DESC, id DESC LIMIT 1"""
        ).fetchone()
        if baseline is None:
            raise RegistryError("governed pooled Shadow baseline artifact was not found")
        baseline_artifact_id = baseline[0]
        baseline_artifact = registry.get_model_artifact(baseline_artifact_id)
        baseline_competitions = {
            UUID(value) for value in baseline_artifact.fitted_parameters["competition_intercepts"]
        }
        baseline_teams = {UUID(value) for value in baseline_artifact.fitted_parameters["attack"]}
        previous_compatible_fixture_ids = tuple(
            row[0]
            for row in strict_rows
            if row[1] in previous_competitions
            and row[2] in previous_teams
            and row[3] in previous_teams
            and row[1] in baseline_competitions
            and row[2] in baseline_teams
            and row[3] in baseline_teams
        )
        baseline_compatible_expanded_fixture_ids = tuple(
            row[0]
            for row in strict_rows
            if row[0] not in previous_compatible_fixture_ids
            and row[1] in baseline_competitions
            and row[2] in baseline_teams
            and row[3] in baseline_teams
        )
        baseline_incompatible_expanded_fixture_ids = tuple(
            value
            for value in strict_fixture_ids
            if value not in previous_compatible_fixture_ids
            and value not in baseline_compatible_expanded_fixture_ids
        )
        if dry_run:
            connection.rollback()
            after = before
            cohort: tuple[Any, ...] = ()
            product = {"status": "DRY_RUN_NOT_MATERIALIZED"}
            outcome_joined = 0
            outcome_evaluated = 0
            registered = False
        else:
            artifact = registry.register_challenger(artifact)
            from .shadow import ShadowService, ShadowStatus, StageSchedulePolicy

            shadow = ShadowService(connection)
            capture_at = datetime.now(UTC)
            prior_scope_cohort = shadow.capture_matched_artifact_cohort(
                fixture_ids=previous_compatible_fixture_ids,
                artifact_ids=(
                    baseline_artifact_id,
                    previous_artifact.id if previous_artifact else artifact.id,
                    artifact.id,
                ),
                now=capture_at,
                code_commit=code_commit,
            )
            expanded_scope_cohort = (
                list(
                    shadow.capture_matched_artifact_cohort(
                        fixture_ids=baseline_compatible_expanded_fixture_ids,
                        artifact_ids=(baseline_artifact_id, artifact.id),
                        now=capture_at,
                        code_commit=code_commit,
                    )
                )
                if baseline_compatible_expanded_fixture_ids
                else []
            )
            due_by_fixture = {
                item.fixture_id: item
                for item in shadow.due_fixtures(capture_at)
                if item.stage is artifact.prediction_stage
            }
            for fixture_id in baseline_incompatible_expanded_fixture_ids:
                plan = due_by_fixture.get(fixture_id)
                if plan is None:
                    continue
                expanded_scope_cohort.append(
                    shadow.capture_plan_with_diagnostics(
                        plan,
                        now=capture_at,
                        code_commit=code_commit,
                    )
                )
            expanded_scope_cohort = tuple(expanded_scope_cohort)
            cohort = (*prior_scope_cohort, *expanded_scope_cohort)
            if any(item.status is ShadowStatus.FAILED for item in cohort):
                raise RegistryError("matched prospective expanded B3 cohort capture failed")
            shadow.persist_run(
                run_kind="MANUAL",
                trigger_source="CLI",
                scheduled_at=capture_at,
                started_at=capture_at,
                ended_at=datetime.now(UTC),
                status=(
                    "COMPLETED"
                    if any(item.status is ShadowStatus.CAPTURED for item in cohort)
                    else "NO_STAGE_DUE"
                ),
                policy=StageSchedulePolicy(),
                fixtures_considered=len(strict_fixture_ids),
                fixtures_eligible=sum(item.status is ShadowStatus.CAPTURED for item in cohort),
                snapshots_created=sum(len(item.snapshot_ids) for item in cohort),
                snapshots_skipped=sum(item.status is not ShadowStatus.CAPTURED for item in cohort),
                acquisition_requests=0,
                cache_hits=0,
                failures=0,
                monetary_cost_gbp=0.0,
                outcomes=cohort,
            )
            product = shadow.materialize_product_evidence(
                as_of=capture_at, model_artifact_id=artifact.id
            )
            outcome_joined = shadow.join_outcomes(as_of=capture_at)
            outcome_evaluated = shadow.evaluate_completed(as_of=capture_at)
            after = _current_forecast_audit(
                connection, as_of=capture_at, preferred_artifact_id=artifact.id
            )
            champion_count = connection.execute(
                "SELECT count(*) FROM champion_assignments"
            ).fetchone()[0]
            production_predictions = connection.execute(
                """SELECT count(*) FROM prediction_snapshots
                   WHERE model_artifact_id = %s AND registry_role = 'CHAMPION'""",
                (artifact.id,),
            ).fetchone()[0]
            production_decisions = connection.execute(
                """SELECT count(*) FROM decision_snapshots AS decision
                   JOIN prediction_snapshots AS prediction
                     ON prediction.id = decision.prediction_snapshot_id
                   WHERE prediction.model_artifact_id = %s AND decision.mode = 'PRODUCTION'""",
                (artifact.id,),
            ).fetchone()[0]
            if champion_count or production_predictions or production_decisions:
                raise RegistryError("team-specific production-isolation assertion failed")
            previous_predictions_after = previous_predictions_before
            if previous_artifact is not None:
                if registry.get_model_artifact(previous_artifact.id).artifact_hash != previous_hash:
                    raise RegistryError("previous M13.7 B3 artifact changed")
                previous_predictions_after = tuple(
                    connection.execute(
                        """SELECT id, content_hash FROM prediction_snapshots
                           WHERE model_artifact_id = %s ORDER BY id""",
                        (previous_artifact.id,),
                    ).fetchall()
                )
                if not set(previous_predictions_before).issubset(set(previous_predictions_after)):
                    raise RegistryError("previous M13.7 prediction snapshots changed")
            connection.commit()
            registered = True
        attacks = tuple(parameters.attack.values())
        defences = tuple(parameters.defence.values())
        return {
            "status": (
                "TEAM_SPECIFIC_SHADOW_REGISTERED" if registered else "TEAM_SPECIFIC_SHADOW_READY"
            ),
            "registered": registered,
            "artifact_id": str(artifact.id),
            "artifact_hash": artifact.artifact_hash,
            "previous_artifact_id": str(previous_artifact.id) if previous_artifact else None,
            "previous_artifact_hash": previous_hash,
            "previous_artifact_immutable": previous_artifact is not None,
            "previous_prediction_snapshots_before": len(previous_predictions_before),
            "previous_prediction_snapshots_after": (
                len(previous_predictions_before) if dry_run else len(previous_predictions_after)
            ),
            "previous_predictions_preserved": previous_artifact is not None,
            "artifact_status": artifact.status.value,
            "model_variant": artifact.model_variant.value,
            "registry_role": RegistryRole.CHALLENGER.value,
            "calibration_state": CalibrationState.UNAVAILABLE.value,
            "code_commit": code_commit,
            "training_cutoff": parameters.training_cutoff.isoformat(),
            "training_data_fingerprint": artifact.training_data_fingerprint,
            "training_sample_count": metadata["activation"]["fit_sample_count"],
            "competition_count": len(parameters.competition_intercepts),
            "team_count": effects.team_count,
            "team_effects": {
                **asdict(effects),
                "minimum_attack": min(attacks),
                "maximum_attack": max(attacks),
                "minimum_defence": min(defences),
                "maximum_defence": max(defences),
                "attack_population_variance": math.fsum(
                    (value - math.fsum(attacks) / len(attacks)) ** 2 for value in attacks
                )
                / len(attacks),
                "defence_population_variance": math.fsum(
                    (value - math.fsum(defences) / len(defences)) ** 2 for value in defences
                )
                / len(defences),
                "pathological_values": any(abs(value) > 3.0 for value in (*attacks, *defences)),
            },
            "rho": parameters.rho,
            "numerical_sanity": numerical,
            "m6_verification": metadata["verification"],
            "inference_scope": metadata["activation"]["inference_scope"],
            "strict_fixture_ids": [str(value) for value in strict_fixture_ids],
            "strict_fixture_count": len(strict_fixture_ids),
            "three_artifact_matched_fixture_ids": [
                str(value) for value in previous_compatible_fixture_ids
            ],
            "two_artifact_expanded_fixture_ids": [
                str(value) for value in expanded_only_fixture_ids
            ],
            "pooled_baseline_artifact_id": str(baseline_artifact_id),
            "forecast_diversity_before": before,
            "forecast_diversity_after": after,
            "prospective_cohort": [
                {
                    "fixture_id": str(item.plan.fixture_id),
                    "stage": item.plan.stage.value,
                    "status": item.status.value,
                    "reason": item.reason,
                    "snapshot_ids": [str(value) for value in item.snapshot_ids],
                    "diagnostics": item.diagnostics,
                }
                for item in cohort
            ],
            "product_evidence": product,
            "outcomes_joined": outcome_joined,
            "evaluations_created": outcome_evaluated,
            "production_champion_count": 0,
            "production_predictions_from_artifact": 0,
            "production_decisions_from_artifact": 0,
            "provider_calls": 0,
            "network_calls": 0,
            "ai_calls": 0,
            "external_cost_gbp": 0.0,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ElevenVector local M7 registry smoke")
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--activate-shadow", action="store_true")
    parser.add_argument("--activate-team-shadow", action="store_true")
    parser.add_argument("--expand-team-shadow", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--output-directory",
        type=Path,
        default=Path("data/research/reports"),
    )
    parser.add_argument(
        "--m6-report",
        type=Path,
        default=Path(
            "data/research/reports/"
            "bfec36df90e3f80711c53515fb17783c6ed8993d851d2eb01254c71c80a1970d.json"
        ),
    )
    args = parser.parse_args(argv)
    activation_modes = sum(
        (args.activate_shadow, args.activate_team_shadow, args.expand_team_shadow)
    )
    if activation_modes > 1:
        parser.error("choose only one Shadow activation mode")
    if args.activate_team_shadow or args.expand_team_shadow:
        result = activate_team_specific_shadow_artifact(
            args.database_url,
            dry_run=args.dry_run,
            report_path=args.m6_report,
            expanded=args.expand_team_shadow,
        )
    elif args.activate_shadow:
        result = activate_shadow_artifact(
            args.database_url,
            dry_run=args.dry_run,
            output_directory=args.output_directory,
        )
    else:
        result = run_local_registry_smoke(args.database_url)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def _model_from_row(row: dict[str, Any]) -> ModelArtifact:
    return ModelArtifact(
        id=row["id"],
        artifact_schema_version=row["artifact_schema_version"],
        model_specification_version=row["model_specification_version"],
        model_variant=GoalModelVariant(row["model_variant"]),
        training_cutoff=row["training_cutoff"],
        training_data_fingerprint=row["training_data_fingerprint"],
        feature_schema_version=row["feature_schema_version"],
        data_contract_version=row["data_contract_version"],
        data_class=DataClass(row["data_class"]),
        prediction_stage=PredictionStage(row["prediction_stage"]),
        fitting_configuration=row["fitting_configuration"],
        hyperparameters=row["hyperparameters"],
        fitted_parameters=row["fitted_parameters"],
        source_evaluation_report_id=row["source_evaluation_report_id"],
        source_evaluation_report_hash=row["source_evaluation_report_hash"],
        code_commit=row["code_commit"],
        artifact_hash=row["artifact_hash"],
        status=ArtifactStatus(row["status"]),
        created_at=row["created_at"],
    )


def _calibration_from_row(row: dict[str, Any]) -> CalibrationArtifact:
    return CalibrationArtifact(
        id=row["id"],
        calibration_artifact_schema_version=row["calibration_artifact_schema_version"],
        calibration_method=CalibrationMethod(row["calibration_method"]),
        target_domain=CalibrationDomain(row["target_domain"]),
        probability_semantics=ProbabilitySemantics(row["probability_semantics"]),
        compatible_model_artifact_id=row["compatible_model_artifact_id"],
        compatible_model_specification_version=row["compatible_model_specification_version"],
        compatible_model_variant=GoalModelVariant(row["compatible_model_variant"]),
        prediction_stage=PredictionStage(row["prediction_stage"]),
        data_class=DataClass(row["data_class"]),
        source_evaluation_report_id=row["source_evaluation_report_id"],
        source_evaluation_report_hash=row["source_evaluation_report_hash"],
        fitting_sample_fingerprint=row["fitting_sample_fingerprint"],
        calibration_configuration=row["calibration_configuration"],
        fitted_parameters=row["fitted_parameters"],
        sample_count=row["sample_count"],
        evidence_state=EvidenceState(row["evidence_state"]),
        fit_source=row["fit_source"],
        artifact_hash=row["artifact_hash"],
        status=ArtifactStatus(row["status"]),
        created_at=row["created_at"],
    )


def _promotion_from_row(row: dict[str, Any]) -> PromotionRecord:
    return PromotionRecord(
        id=row["id"],
        challenger_artifact_id=row["challenger_artifact_id"],
        incumbent_artifact_id=row["incumbent_artifact_id"],
        evaluation_report_id=row["evaluation_report_id"],
        evaluation_report_hash=row["evaluation_report_hash"],
        decision=PromotionDecision(row["decision"]),
        decision_reason=row["decision_reason"],
        scoring_deltas=row["scoring_deltas"],
        calibration_deltas=row["calibration_deltas"],
        subgroup_warnings=tuple(row["subgroup_warnings"]),
        cost_complexity_effect=row["cost_complexity_effect"],
        evidence_sufficiency=EvidenceState(row["evidence_sufficiency"]),
        evidence=row["evidence"],
        promotion_policy_version=row["promotion_policy_version"],
        approved_by=row["approved_by"],
        approved_at=row["approved_at"],
        record_hash=row["record_hash"],
        created_at=row["created_at"],
    )


def _assignment_from_row(row: dict[str, Any]) -> ChampionAssignment:
    return ChampionAssignment(
        id=row["id"],
        data_class=DataClass(row["data_class"]),
        prediction_stage=PredictionStage(row["prediction_stage"]),
        competition_id=row["competition_id"],
        model_artifact_id=row["model_artifact_id"],
        one_x_two_calibration_artifact_id=row["one_x_two_calibration_artifact_id"],
        btts_calibration_artifact_id=row["btts_calibration_artifact_id"],
        over_2_5_calibration_artifact_id=row["over_2_5_calibration_artifact_id"],
        promotion_record_id=row["promotion_record_id"],
        event_type=ChampionEventType(row["event_type"]),
        reason=row["reason"],
        effective_from=row["effective_from"],
        assigned_by=row["assigned_by"],
        registry_policy_version=row["registry_policy_version"],
        event_hash=row["event_hash"],
        created_at=row["created_at"],
    )


def _prediction_from_row(row: dict[str, Any]) -> PredictionSnapshot:
    return PredictionSnapshot(
        id=row["id"],
        prediction_snapshot_schema_version=row["prediction_snapshot_schema_version"],
        fixture_id=row["fixture_id"],
        feature_snapshot_id=row["feature_snapshot_id"],
        prediction_timestamp=row["prediction_timestamp"],
        prediction_stage=PredictionStage(row["prediction_stage"]),
        registry_role=RegistryRole(row["registry_role"]),
        model_artifact_id=row["model_artifact_id"],
        model_specification_version=row["model_specification_version"],
        raw_probabilities=row["raw_probabilities"],
        raw_lambdas={key: float(value) for key, value in row["raw_lambdas"].items()},
        model_diagnostics=row["model_diagnostics"],
        one_x_two_calibration_artifact_id=row["one_x_two_calibration_artifact_id"],
        btts_calibration_artifact_id=row["btts_calibration_artifact_id"],
        over_2_5_calibration_artifact_id=row["over_2_5_calibration_artifact_id"],
        calibration_state=CalibrationState(row["calibration_state"]),
        calibrated_probabilities=row["calibrated_probabilities"],
        data_class=DataClass(row["data_class"]),
        feq_snapshot=row["feq_snapshot"],
        content_hash=row["content_hash"],
        code_commit=row["code_commit"],
        created_at=row["created_at"],
    )


if __name__ == "__main__":
    raise SystemExit(main())
