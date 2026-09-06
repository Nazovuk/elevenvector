"""M6 leakage-safe, local-only research and walk-forward evaluation harness."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from .db_safety import is_local_database
from .features import (
    DATA_CONTRACT_VERSION,
    FEATURE_SCHEMA_VERSION,
    DataClass,
    FeatureEngine,
    FeatureObservation,
    FeatureSnapshot,
    FeatureState,
    PredictionStage,
)
from .goal_model import (
    GOAL_MODEL_SPECIFICATION_VERSION,
    GoalModelInput,
    GoalModelResult,
    GoalModelVariant,
    infer_goal_model,
    input_from_feature_snapshot,
)

RESEARCH_PROTOCOL_VERSION = "research-v1.0.0"
RESEARCH_CUTOFF_POLICY_VERSION = "research-cutoff-v1.0.0"
FOLD_POLICY_VERSION = "walk-forward-v1.0.0"
EVALUATION_SCHEMA_VERSION = "evaluation-v1.0.0"
CALIBRATION_RESEARCH_SCHEMA_VERSION = "calibration-research-v1.0.0"
METRIC_EPSILON = 1e-15
RELIABILITY_BIN_COUNT = 10
ISOTONIC_MINIMUM_SAMPLES = 1_000
M10_ABLATION_MINIMUM_SAMPLES = 200
M11_ABLATION_MINIMUM_SAMPLES = 200
SHADOW_BASELINE_HALF_LIFE_DAYS = 180.0
SHADOW_BASELINE_L2_PENALTY = 1.0
CANONICAL_SHADOW_HALF_LIFE_GRID = (30.0, 90.0, 180.0)
CANONICAL_SHADOW_L2_GRID = (0.01, 0.1, 1.0)
TEAM_EFFECT_ZERO_TOLERANCE = 1e-10


def research_exclusion_reason(reason: str) -> str:
    """Map raw M4/M5 gates to stable, audit-friendly M13.3 categories."""
    lowered = reason.casefold()
    if "competition.goal_rate" in lowered or "competition.home_advantage" in lowered:
        return "COMPETITION_PRIOR_UNAVAILABLE"
    if any(key in lowered for key in ("team.elo_state", "team.attack_state", "team.defence_state")):
        return "TEAM_HISTORY_UNAVAILABLE"
    if "observed" in lowered or "available" in lowered:
        return "EVIDENCE_UNAVAILABLE_AT_CUTOFF"
    if "identity" in lowered:
        return "IDENTITY_ISSUE"
    if "sample" in lowered:
        return "MINIMUM_SAMPLE_FAILURE"
    return "OTHER"


class ResearchStatus(StrEnum):
    OK = "OK"
    INSUFFICIENT_FEATURES = "INSUFFICIENT_FEATURES"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    INVALID_PREDICTION = "INVALID_PREDICTION"


class ActualOutcome(StrEnum):
    HOME = "HOME"
    DRAW = "DRAW"
    AWAY = "AWAY"


class BenchmarkModel(StrEnum):
    B0_COMPETITION_PRIOR = "B0_COMPETITION_PRIOR"
    B1_ELO = "B1_ELO"
    B2_INDEPENDENT_POISSON = "B2_INDEPENDENT_POISSON"
    B3_DIXON_COLES = "B3_DIXON_COLES"
    B3_DIXON_COLES_CALIBRATED = "B3_DIXON_COLES_CALIBRATED_RESEARCH"


def m10_ablation_readiness(
    *, total_samples: int, timestamp_safe_confirmed_xi_samples: int
) -> dict[str, Any]:
    """Expose M10 as an optional M6 ablation without fabricating an uplift."""
    if min(total_samples, timestamp_safe_confirmed_xi_samples) < 0:
        raise ValueError("M10 ablation sample counts cannot be negative")
    if timestamp_safe_confirmed_xi_samples > total_samples:
        raise ValueError("timestamp-safe M10 samples cannot exceed total samples")
    eligible = timestamp_safe_confirmed_xi_samples >= M10_ABLATION_MINIMUM_SAMPLES
    return {
        "status": (
            "ELIGIBLE_FOR_M10_ABLATION" if eligible else "INSUFFICIENT_EVIDENCE_FOR_M10_ABLATION"
        ),
        "total_samples": total_samples,
        "timestamp_safe_confirmed_xi_samples": timestamp_safe_confirmed_xi_samples,
        "required_samples": M10_ABLATION_MINIMUM_SAMPLES,
        "metrics": None,
        "uplift_claimed": False,
    }


def m11_ablation_readiness(
    *, total_samples: int, timestamp_safe_context_samples: int
) -> dict[str, Any]:
    """Expose M11 after M10 without inventing context uplift."""
    if min(total_samples, timestamp_safe_context_samples) < 0:
        raise ValueError("M11 ablation sample counts cannot be negative")
    if timestamp_safe_context_samples > total_samples:
        raise ValueError("timestamp-safe M11 samples cannot exceed total samples")
    eligible = timestamp_safe_context_samples >= M11_ABLATION_MINIMUM_SAMPLES
    return {
        "status": (
            "ELIGIBLE_FOR_M11_ABLATION" if eligible else "INSUFFICIENT_EVIDENCE_FOR_M11_ABLATION"
        ),
        "comparison": ("baseline", "baseline_plus_m10", "baseline_plus_m10_plus_m11"),
        "total_samples": total_samples,
        "timestamp_safe_context_samples": timestamp_safe_context_samples,
        "required_samples": M11_ABLATION_MINIMUM_SAMPLES,
        "metrics": None,
        "uplift_claimed": False,
    }


@dataclass(frozen=True)
class ResearchCutoffPolicy:
    version: str = RESEARCH_CUTOFF_POLICY_VERSION
    minutes_before_kickoff: int = 1
    prediction_stage: PredictionStage = PredictionStage.EARLY

    def cutoff(self, kickoff: datetime) -> datetime:
        if self.minutes_before_kickoff <= 0:
            raise ValueError("research cutoff must be strictly before kickoff")
        return kickoff - timedelta(minutes=self.minutes_before_kickoff)


@dataclass(frozen=True)
class ResearchSample:
    fixture_id: UUID
    competition_id: UUID
    competition_season_id: UUID
    competition_name: str
    season_label: str
    home_team_id: UUID
    away_team_id: UUID
    kickoff: datetime
    prediction_cutoff: datetime
    feature_snapshot_hash: str
    m5_input: GoalModelInput | None
    home_elo: float | None
    away_elo: float | None
    actual_home_goals: int
    actual_away_goals: int
    actual_outcome: ActualOutcome
    actual_btts: bool
    actual_over_2_5: bool
    data_class: DataClass
    feature_schema_version: str
    data_contract_version: str
    target_observed_at: datetime
    status: ResearchStatus
    reason: str

    @property
    def eligible(self) -> bool:
        return self.status is ResearchStatus.OK and self.m5_input is not None


@dataclass(frozen=True)
class WalkForwardConfiguration:
    version: str = FOLD_POLICY_VERSION
    minimum_training_samples: int = 60
    validation_samples: int = 20
    step_samples: int = 20
    final_holdout_samples: int = 40
    minimum_reporting_samples: int = 30


@dataclass(frozen=True)
class WalkForwardFold:
    fold_id: str
    training_samples: tuple[ResearchSample, ...]
    validation_samples: tuple[ResearchSample, ...]

    def serializable(self) -> dict[str, object]:
        return {
            "fold_id": self.fold_id,
            "training_count": len(self.training_samples),
            "validation_count": len(self.validation_samples),
            "training_start": self.training_samples[0].kickoff.isoformat(),
            "training_end": self.training_samples[-1].kickoff.isoformat(),
            "validation_start": self.validation_samples[0].kickoff.isoformat(),
            "validation_end": self.validation_samples[-1].kickoff.isoformat(),
        }


@dataclass(frozen=True)
class DevelopmentDataset:
    samples: tuple[ResearchSample, ...]
    folds: tuple[WalkForwardFold, ...]


@dataclass(frozen=True)
class FinalHoldout:
    """Isolated type deliberately absent from candidate-selection APIs."""

    samples: tuple[ResearchSample, ...]


@dataclass(frozen=True)
class WalkForwardPlan:
    status: ResearchStatus
    reason: str
    development: DevelopmentDataset
    final_holdout: FinalHoldout


@dataclass(frozen=True, order=True)
class GoalHyperparameterCandidate:
    half_life_days: float
    l2_penalty: float


@dataclass(frozen=True)
class CandidateEvaluation:
    candidate: GoalHyperparameterCandidate
    fold_log_losses: tuple[float, ...]
    mean_log_loss: float
    prediction_count: int


@dataclass(frozen=True)
class HyperparameterSelection:
    selected: GoalHyperparameterCandidate
    evaluations: tuple[CandidateEvaluation, ...]


@dataclass(frozen=True)
class FittedGoalParameters:
    competition_intercepts: dict[UUID, float]
    home_advantages: dict[UUID, float]
    attack: dict[UUID, float]
    defence: dict[UUID, float]
    rho: float
    half_life_days: float
    l2_penalty: float
    training_cutoff: datetime
    iterations: int


@dataclass(frozen=True)
class TeamEffectDiagnostics:
    team_count: int
    nonzero_attack_count: int
    nonzero_defence_count: int
    zero_attack_count: int
    zero_defence_count: int
    attack_l2_norm: float
    defence_l2_norm: float
    maximum_absolute_attack: float
    maximum_absolute_defence: float


@dataclass(frozen=True)
class ForecastDiagnostic:
    fixture_id: UUID
    one_x_two: tuple[float, float, float]
    lambdas: tuple[float, float]
    uses_nonzero_team_effect: bool
    uses_pooled_fallback: bool


@dataclass(frozen=True)
class ForecastDifferentiation:
    fixture_count: int
    distinct_probability_count: int
    distinct_lambda_count: int
    mean_pairwise_probability_distance: float
    lambda_home_variance: float
    lambda_away_variance: float
    team_specific_share: float
    pooled_fallback_share: float


@dataclass(frozen=True)
class CandidateGridDiagnostic:
    candidate: GoalHyperparameterCandidate
    team_effects: TeamEffectDiagnostics
    rho: float
    independent_scoreline_nll: float
    dixon_coles_scoreline_nll: float
    differentiation: ForecastDifferentiation
    numerically_valid: bool


@dataclass(frozen=True)
class FixtureScope:
    fixture_id: UUID
    competition_id: UUID
    home_team_id: UUID
    away_team_id: UUID


@dataclass(frozen=True)
class CandidateCoverage:
    fixture_count: int
    covered_count: int
    coverage_share: float
    uncovered_fixture_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class CompetitionPrior:
    one_x_two: tuple[float, float, float]
    btts: float
    over_2_5: float


@dataclass(frozen=True)
class FittedElo:
    ratings: dict[UUID, float]
    competition_priors: dict[UUID, CompetitionPrior]
    k_factor: float
    home_advantage_points: float


@dataclass(frozen=True)
class BenchmarkPrediction:
    fixture_id: UUID
    model: BenchmarkModel
    one_x_two: tuple[float, float, float]
    btts: float
    over_2_5: float
    actual_outcome: ActualOutcome
    actual_btts: bool
    actual_over_2_5: bool
    actual_home_goals: int
    actual_away_goals: int
    data_class: DataClass
    competition_id: UUID
    scoreline_probability: float | None = None


@dataclass(frozen=True)
class MetricSummary:
    status: ResearchStatus
    sample_count: int
    one_x_two_log_loss: float | None
    one_x_two_brier: float | None
    one_x_two_rps: float | None
    btts_log_loss: float | None
    btts_brier: float | None
    over_2_5_log_loss: float | None
    over_2_5_brier: float | None
    scoreline_nll: float | None


@dataclass(frozen=True)
class ReliabilityBin:
    lower: float
    upper: float
    count: int
    mean_probability: float | None
    observed_frequency: float | None


@dataclass(frozen=True)
class CalibrationDiagnostics:
    sample_count: int
    expected_calibration_error: float
    bins: tuple[ReliabilityBin, ...]


@dataclass(frozen=True)
class PlattCalibrator:
    intercept: float
    slope: float
    fit_sample_count: int
    fit_source: str = "OOF_DEVELOPMENT_ONLY"

    def apply(self, probability: float) -> float:
        logit = math.log(_clip_metric(probability) / (1 - _clip_metric(probability)))
        return _sigmoid(self.intercept + self.slope * logit)


@dataclass(frozen=True)
class TemperatureCalibrator:
    temperature: float
    fit_sample_count: int
    fit_source: str = "OOF_DEVELOPMENT_ONLY"

    def apply(self, probabilities: tuple[float, float, float]) -> tuple[float, float, float]:
        powered = tuple(_clip_metric(value) ** (1 / self.temperature) for value in probabilities)
        total = math.fsum(powered)
        return tuple(value / total for value in powered)  # type: ignore[return-value]


def canonical_shadow_candidate_grid() -> tuple[GoalHyperparameterCandidate, ...]:
    """Return the complete governed M13.5 grid without adding search dimensions."""

    return tuple(
        GoalHyperparameterCandidate(half_life, l2_penalty)
        for half_life in CANONICAL_SHADOW_HALF_LIFE_GRID
        for l2_penalty in CANONICAL_SHADOW_L2_GRID
    )


def team_effect_diagnostics(
    parameters: FittedGoalParameters,
    *,
    zero_tolerance: float = TEAM_EFFECT_ZERO_TOLERANCE,
) -> TeamEffectDiagnostics:
    """Describe fitted effects without treating an explicit zero fallback as evidence."""

    if zero_tolerance < 0:
        raise ValueError("zero tolerance cannot be negative")
    team_ids = set(parameters.attack) | set(parameters.defence)
    attack_values = tuple(parameters.attack.get(team_id, 0.0) for team_id in team_ids)
    defence_values = tuple(parameters.defence.get(team_id, 0.0) for team_id in team_ids)
    nonzero_attack = sum(abs(value) > zero_tolerance for value in attack_values)
    nonzero_defence = sum(abs(value) > zero_tolerance for value in defence_values)
    return TeamEffectDiagnostics(
        team_count=len(team_ids),
        nonzero_attack_count=nonzero_attack,
        nonzero_defence_count=nonzero_defence,
        zero_attack_count=len(team_ids) - nonzero_attack,
        zero_defence_count=len(team_ids) - nonzero_defence,
        attack_l2_norm=math.sqrt(math.fsum(value * value for value in attack_values)),
        defence_l2_norm=math.sqrt(math.fsum(value * value for value in defence_values)),
        maximum_absolute_attack=max((abs(value) for value in attack_values), default=0.0),
        maximum_absolute_defence=max((abs(value) for value in defence_values), default=0.0),
    )


def _population_variance(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    mean = math.fsum(values) / len(values)
    return math.fsum((value - mean) ** 2 for value in values) / len(values)


def forecast_differentiation(
    forecasts: Sequence[ForecastDiagnostic],
    *,
    rounding_digits: int = 12,
) -> ForecastDifferentiation:
    """Measure fixture differentiation; this is a sanity diagnostic, not promotion evidence."""

    values = tuple(forecasts)
    if rounding_digits < 0:
        raise ValueError("rounding digits cannot be negative")
    for forecast in values:
        if not math.isclose(math.fsum(forecast.one_x_two), 1.0, abs_tol=1e-10):
            raise ValueError("forecast probabilities must sum to one")
        if any(not math.isfinite(value) or value < 0 for value in forecast.one_x_two):
            raise ValueError("forecast probabilities must be finite and non-negative")
        if any(not math.isfinite(value) or value <= 0 for value in forecast.lambdas):
            raise ValueError("forecast lambdas must be finite and positive")
    pairs = 0
    distance_sum = 0.0
    for left_index, left in enumerate(values):
        for right in values[left_index + 1 :]:
            distance_sum += math.sqrt(
                math.fsum(
                    (left_value - right_value) ** 2
                    for left_value, right_value in zip(left.one_x_two, right.one_x_two, strict=True)
                )
            )
            pairs += 1
    count = len(values)
    return ForecastDifferentiation(
        fixture_count=count,
        distinct_probability_count=len(
            {tuple(round(value, rounding_digits) for value in item.one_x_two) for item in values}
        ),
        distinct_lambda_count=len(
            {tuple(round(value, rounding_digits) for value in item.lambdas) for item in values}
        ),
        mean_pairwise_probability_distance=distance_sum / pairs if pairs else 0.0,
        lambda_home_variance=_population_variance([item.lambdas[0] for item in values]),
        lambda_away_variance=_population_variance([item.lambdas[1] for item in values]),
        team_specific_share=(
            sum(item.uses_nonzero_team_effect for item in values) / count if count else 0.0
        ),
        pooled_fallback_share=(
            sum(item.uses_pooled_fallback for item in values) / count if count else 0.0
        ),
    )


def candidate_scope_coverage(
    parameters: FittedGoalParameters,
    fixtures: Sequence[FixtureScope],
) -> CandidateCoverage:
    """Report strict artifact scope; unseen identifiers are never silently pooled here."""

    values = tuple(fixtures)
    covered = []
    uncovered = []
    for fixture in values:
        compatible = (
            fixture.competition_id in parameters.competition_intercepts
            and fixture.competition_id in parameters.home_advantages
            and fixture.home_team_id in parameters.attack
            and fixture.home_team_id in parameters.defence
            and fixture.away_team_id in parameters.attack
            and fixture.away_team_id in parameters.defence
        )
        (covered if compatible else uncovered).append(fixture.fixture_id)
    return CandidateCoverage(
        fixture_count=len(values),
        covered_count=len(covered),
        coverage_share=len(covered) / len(values) if values else 0.0,
        uncovered_fixture_ids=tuple(uncovered),
    )


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _hash(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _clip_metric(probability: float) -> float:
    return min(1 - METRIC_EPSILON, max(METRIC_EPSILON, probability))


def _sigmoid(value: float) -> float:
    if value >= 0:
        inverse = math.exp(-value)
        return 1 / (1 + inverse)
    exponent = math.exp(value)
    return exponent / (1 + exponent)


def _actual_outcome(home_goals: int, away_goals: int) -> ActualOutcome:
    if home_goals > away_goals:
        return ActualOutcome.HOME
    if home_goals < away_goals:
        return ActualOutcome.AWAY
    return ActualOutcome.DRAW


def _observation_from_json(value: dict[str, Any]) -> FeatureObservation:
    return FeatureObservation(
        value=value.get("value"),
        state=FeatureState(value["state"]),
        unit=value["unit"],
        owner=value["owner"],
        sample_count=int(value.get("sample_count", 0)),
        effective_sample_size=value.get("effective_sample_size"),
        methodology_version=value.get("methodology_version"),
    )


class ResearchDatasetBuilder:
    """Build research samples from canonical PostgreSQL and M4/M5 only."""

    def __init__(
        self,
        connection: psycopg.Connection[Any],
        cutoff_policy: ResearchCutoffPolicy = ResearchCutoffPolicy(),
        *,
        persist_feature_snapshots: bool = True,
        reuse_cached_snapshots: bool = True,
        snapshot_created_before: datetime | None = None,
        canonical_created_before: datetime | None = None,
    ) -> None:
        self.connection = connection
        self.cutoff_policy = cutoff_policy
        self.persist_feature_snapshots = persist_feature_snapshots
        self.reuse_cached_snapshots = reuse_cached_snapshots
        self.snapshot_created_before = snapshot_created_before
        self.canonical_created_before = canonical_created_before
        self.feature_engine = FeatureEngine(connection)

    def build(
        self,
        *,
        competition_id: UUID | None = None,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
    ) -> tuple[ResearchSample, ...]:
        rows = self._fixture_targets(competition_id, from_date, to_date)
        samples = [self._build_sample(row) for row in rows]
        return tuple(sorted(samples, key=lambda sample: (sample.kickoff, str(sample.fixture_id))))

    def _fixture_targets(
        self,
        competition_id: UUID | None,
        from_date: datetime | None,
        to_date: datetime | None,
    ) -> list[dict[str, Any]]:
        clauses = ["fixture.fixture_status = 'COMPLETED'", "competition.is_official"]
        parameters: list[object] = []
        if competition_id is not None:
            clauses.append("competition.id = %s")
            parameters.append(competition_id)
        if from_date is not None:
            clauses.append("fixture.kickoff_at >= %s")
            parameters.append(from_date)
        if to_date is not None:
            clauses.append("fixture.kickoff_at < %s")
            parameters.append(to_date)
        if self.canonical_created_before is not None:
            clauses.append("fixture.created_at <= %s")
            parameters.append(self.canonical_created_before)
        where = " AND ".join(clauses)
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                f"""
                WITH active_final AS (
                    SELECT result.id,result.fixture_id,result.home_score,result.away_score,
                           result.observed_at,result.created_at
                    FROM fixture_results AS result
                    WHERE result.result_finality = 'FINAL'
                      AND result.home_score IS NOT NULL AND result.away_score IS NOT NULL
                      AND (%s::timestamptz IS NULL OR result.created_at <= %s)
                      AND NOT EXISTS (
                          SELECT 1 FROM fixture_results AS replacement
                          WHERE replacement.supersedes_result_id = result.id
                            AND (%s::timestamptz IS NULL OR replacement.created_at <= %s)
                      )
                ), unambiguous AS (
                    SELECT fixture_id FROM active_final GROUP BY fixture_id HAVING count(*) = 1
                )
                SELECT fixture.id AS fixture_id, fixture.kickoff_at,
                       fixture.competition_season_id, fixture.home_team_id, fixture.away_team_id,
                       competition.id AS competition_id,
                       competition.canonical_name AS competition_name,
                       season.season_label, result.home_score, result.away_score,
                       result.observed_at AS target_observed_at
                FROM fixtures AS fixture
                JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
                JOIN competitions AS competition ON competition.id = season.competition_id
                JOIN unambiguous ON unambiguous.fixture_id = fixture.id
                JOIN active_final AS result ON result.fixture_id = fixture.id
                WHERE {where}
                ORDER BY fixture.kickoff_at, fixture.id
                """,
                [self.canonical_created_before] * 4 + parameters,
            )
            return list(cursor.fetchall())

    def _cached_snapshot(
        self, fixture_id: UUID, prediction_cutoff: datetime
    ) -> FeatureSnapshot | None:
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT prediction_stage, feature_schema_version, data_contract_version,
                       feature_configuration_version, data_class, feature_payload,
                       missingness_metadata, provenance_summary, feq_inputs, content_hash,
                       created_at
                FROM feature_snapshots
                WHERE fixture_id = %s AND prediction_timestamp = %s AND prediction_stage = %s
                  AND feature_schema_version = %s AND data_contract_version = %s
                  AND (%s::timestamptz IS NULL OR created_at <= %s::timestamptz)
                ORDER BY created_at DESC LIMIT 1
                """,
                (
                    fixture_id,
                    prediction_cutoff,
                    self.cutoff_policy.prediction_stage.value,
                    FEATURE_SCHEMA_VERSION,
                    DATA_CONTRACT_VERSION,
                    self.snapshot_created_before,
                    self.snapshot_created_before,
                ),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        return FeatureSnapshot(
            fixture_id=fixture_id,
            prediction_timestamp=prediction_cutoff,
            prediction_stage=PredictionStage(row["prediction_stage"]),
            feature_schema_version=row["feature_schema_version"],
            data_contract_version=row["data_contract_version"],
            feature_configuration_version=row["feature_configuration_version"],
            data_class=DataClass(row["data_class"]),
            features={
                scope: {key: _observation_from_json(value) for key, value in values.items()}
                for scope, values in row["feature_payload"].items()
            },
            missingness_metadata=row["missingness_metadata"],
            provenance_summary=row["provenance_summary"],
            feq_inputs=row["feq_inputs"],
            content_hash=row["content_hash"],
            created_at=row["created_at"],
        )

    def _build_sample(self, row: dict[str, Any]) -> ResearchSample:
        kickoff = row["kickoff_at"].astimezone(UTC)
        prediction_cutoff = self.cutoff_policy.cutoff(kickoff)
        snapshot = (
            self._cached_snapshot(row["fixture_id"], prediction_cutoff)
            if self.reuse_cached_snapshots
            else None
        )
        if snapshot is None:
            snapshot = self.feature_engine.build_snapshot(
                fixture_id=row["fixture_id"],
                prediction_timestamp=prediction_cutoff,
                prediction_stage=self.cutoff_policy.prediction_stage,
            )
            if self.persist_feature_snapshots:
                snapshot = self.feature_engine.persist(snapshot)
        bridge = input_from_feature_snapshot(snapshot)
        home_elo = snapshot.features.get("home", {}).get("team.elo_state")
        away_elo = snapshot.features.get("away", {}).get("team.elo_state")
        home_goals = int(row["home_score"])
        away_goals = int(row["away_score"])
        status = (
            ResearchStatus.OK if bridge.input is not None else ResearchStatus.INSUFFICIENT_FEATURES
        )
        return ResearchSample(
            fixture_id=row["fixture_id"],
            competition_id=row["competition_id"],
            competition_season_id=row["competition_season_id"],
            competition_name=row["competition_name"],
            season_label=row["season_label"],
            home_team_id=row["home_team_id"],
            away_team_id=row["away_team_id"],
            kickoff=kickoff,
            prediction_cutoff=prediction_cutoff,
            feature_snapshot_hash=snapshot.content_hash,
            m5_input=bridge.input,
            home_elo=float(home_elo.value)
            if home_elo and isinstance(home_elo.value, float)
            else None,
            away_elo=float(away_elo.value)
            if away_elo and isinstance(away_elo.value, float)
            else None,
            actual_home_goals=home_goals,
            actual_away_goals=away_goals,
            actual_outcome=_actual_outcome(home_goals, away_goals),
            actual_btts=home_goals > 0 and away_goals > 0,
            actual_over_2_5=home_goals + away_goals >= 3,
            data_class=snapshot.data_class,
            feature_schema_version=snapshot.feature_schema_version,
            data_contract_version=snapshot.data_contract_version,
            target_observed_at=row["target_observed_at"].astimezone(UTC),
            status=status,
            reason=bridge.eligibility.reason,
        )

    @staticmethod
    def eligibility_audit(samples: Sequence[ResearchSample]) -> dict[str, Any]:
        exclusions: dict[str, int] = {
            "COMPETITION_PRIOR_UNAVAILABLE": 0,
            "TEAM_HISTORY_UNAVAILABLE": 0,
            "EVIDENCE_UNAVAILABLE_AT_CUTOFF": 0,
            "FEATURE_SNAPSHOT_UNAVAILABLE": 0,
            "DATA_CLASS_INCOMPATIBLE": 0,
            "MINIMUM_SAMPLE_FAILURE": 0,
            "TARGET_LEAKAGE_GUARD": 0,
            "TIMESTAMP_AMBIGUITY": 0,
            "IDENTITY_ISSUE": 0,
            "OTHER": 0,
        }
        raw_reasons: dict[str, int] = defaultdict(int)
        for sample in samples:
            if sample.eligible:
                continue
            exclusions[research_exclusion_reason(sample.reason)] += 1
            raw_reasons[sample.reason] += 1
        return {
            "research_samples": len(samples),
            "eligible_samples": sum(sample.eligible for sample in samples),
            "excluded_samples": sum(not sample.eligible for sample in samples),
            "exclusion_counts": exclusions,
            "exact_reasons": dict(sorted(raw_reasons.items())),
        }

    def temporal_traces(
        self, samples: Sequence[ResearchSample], *, limit: int = 10
    ) -> list[dict[str, Any]]:
        traces: list[dict[str, Any]] = []
        for sample in samples[:limit]:
            history = self.feature_engine.evidence.completed_matches(sample.prediction_cutoff)
            relevant = [
                match
                for match in history
                if match.kickoff_at < sample.kickoff
                and {match.home_team_id, match.away_team_id}
                & {sample.home_team_id, sample.away_team_id}
            ]
            prior = max(
                relevant,
                key=lambda match: (match.kickoff_at, str(match.fixture_id)),
                default=None,
            )
            traces.append(
                {
                    "fixture_id": str(sample.fixture_id),
                    "kickoff": sample.kickoff.isoformat(),
                    "prediction_cutoff": sample.prediction_cutoff.isoformat(),
                    "eligible": sample.eligible,
                    "exclusion_reason": (
                        None if sample.eligible else research_exclusion_reason(sample.reason)
                    ),
                    "exact_reason": sample.reason,
                    "prior_fixture_id": str(prior.fixture_id) if prior else None,
                    "prior_fixture_kickoff": prior.kickoff_at.isoformat() if prior else None,
                    "prior_ingested_at": prior.observed_at.isoformat() if prior else None,
                    "prior_model_available_at": (
                        prior.model_available_at.isoformat() if prior else None
                    ),
                    "prior_availability_basis": prior.availability_basis if prior else None,
                }
            )
        return traces


def build_walk_forward_plan(
    samples: Sequence[ResearchSample],
    configuration: WalkForwardConfiguration = WalkForwardConfiguration(),
) -> WalkForwardPlan:
    eligible = tuple(
        sorted(
            (sample for sample in samples if sample.eligible),
            key=lambda value: (value.kickoff, str(value.fixture_id)),
        )
    )
    required = (
        configuration.minimum_training_samples
        + configuration.validation_samples
        + configuration.final_holdout_samples
    )
    empty_development = DevelopmentDataset((), ())
    if len(eligible) < required:
        return WalkForwardPlan(
            ResearchStatus.INSUFFICIENT_EVIDENCE,
            f"{len(eligible)} eligible samples; at least {required} are required",
            empty_development,
            FinalHoldout(()),
        )
    holdout_start = len(eligible) - configuration.final_holdout_samples
    while (
        holdout_start > 0 and eligible[holdout_start - 1].kickoff == eligible[holdout_start].kickoff
    ):
        holdout_start -= 1
    development_samples = eligible[:holdout_start]
    holdout = eligible[holdout_start:]
    folds: list[WalkForwardFold] = []
    train_end = configuration.minimum_training_samples
    while train_end + configuration.validation_samples <= len(development_samples):
        while (
            train_end < len(development_samples)
            and development_samples[train_end - 1].kickoff == development_samples[train_end].kickoff
        ):
            train_end += 1
        validation_end = min(train_end + configuration.validation_samples, len(development_samples))
        while (
            validation_end < len(development_samples)
            and development_samples[validation_end - 1].kickoff
            == development_samples[validation_end].kickoff
        ):
            validation_end += 1
        training = development_samples[:train_end]
        validation = development_samples[train_end:validation_end]
        if validation and training[-1].kickoff < validation[0].kickoff:
            folds.append(WalkForwardFold(f"development-{len(folds) + 1}", training, validation))
        train_end += configuration.step_samples
    if not folds:
        return WalkForwardPlan(
            ResearchStatus.INSUFFICIENT_EVIDENCE,
            "no valid chronological development fold can be formed",
            empty_development,
            FinalHoldout(()),
        )
    return WalkForwardPlan(
        ResearchStatus.OK,
        "chronological expanding-window development and isolated final holdout",
        DevelopmentDataset(development_samples, tuple(folds)),
        FinalHoldout(holdout),
    )


def _sample_weights(samples: Sequence[ResearchSample], half_life_days: float) -> list[float]:
    if half_life_days <= 0:
        raise ValueError("half-life must be positive")
    cutoff = max(sample.kickoff for sample in samples)
    return [
        math.exp(-math.log(2) * (cutoff - sample.kickoff).total_seconds() / 86400 / half_life_days)
        for sample in samples
    ]


def _fit_goal_parameters_from_samples(
    eligible: Sequence[ResearchSample],
    candidate: GoalHyperparameterCandidate,
    *,
    iterations: int = 600,
    learning_rate: float = 0.18,
    fit_dixon_coles_rho: bool = True,
    training_cutoff: datetime | None = None,
    checkpoint_iterations: frozenset[int] = frozenset(),
    checkpoint_callback: Callable[[FittedGoalParameters], None] | None = None,
) -> FittedGoalParameters:
    eligible = tuple(eligible)
    if not eligible:
        raise ValueError("goal fitting requires eligible historical samples")
    if iterations <= 0 or any(not 1 <= value <= iterations for value in checkpoint_iterations):
        raise ValueError("fitting iterations/checkpoints must be positive and bounded")
    competition_samples: dict[UUID, list[ResearchSample]] = defaultdict(list)
    teams: set[UUID] = set()
    for sample in eligible:
        competition_samples[sample.competition_id].append(sample)
        teams.update((sample.home_team_id, sample.away_team_id))
    intercepts: dict[UUID, float] = {}
    advantages: dict[UUID, float] = {}
    for competition_id, values in competition_samples.items():
        home_rate = max(0.1, sum(value.actual_home_goals for value in values) / len(values))
        away_rate = max(0.1, sum(value.actual_away_goals for value in values) / len(values))
        intercepts[competition_id] = math.log(away_rate)
        advantages[competition_id] = math.log(home_rate / away_rate)
    attack = {team: 0.0 for team in teams}
    defence = {team: 0.0 for team in teams}
    weights = _sample_weights(eligible, candidate.half_life_days)
    for iteration in range(iterations):
        gradient_intercept = defaultdict(float)
        gradient_advantage = defaultdict(float)
        gradient_attack = defaultdict(float)
        gradient_defence = defaultdict(float)
        competition_weight = defaultdict(float)
        team_weight = defaultdict(float)
        for sample, weight in zip(eligible, weights, strict=True):
            eta_home = (
                intercepts[sample.competition_id]
                + advantages[sample.competition_id]
                + attack[sample.home_team_id]
                - defence[sample.away_team_id]
            )
            eta_away = (
                intercepts[sample.competition_id]
                + attack[sample.away_team_id]
                - defence[sample.home_team_id]
            )
            lambda_home = math.exp(eta_home)
            lambda_away = math.exp(eta_away)
            residual_home = weight * (lambda_home - sample.actual_home_goals)
            residual_away = weight * (lambda_away - sample.actual_away_goals)
            competition_weight[sample.competition_id] += weight
            team_weight[sample.home_team_id] += weight
            team_weight[sample.away_team_id] += weight
            gradient_intercept[sample.competition_id] += residual_home + residual_away
            gradient_advantage[sample.competition_id] += residual_home
            gradient_attack[sample.home_team_id] += residual_home
            gradient_attack[sample.away_team_id] += residual_away
            gradient_defence[sample.away_team_id] -= residual_home
            gradient_defence[sample.home_team_id] -= residual_away
        step = learning_rate / math.sqrt(1 + iteration / 40)
        for competition_id in intercepts:
            scale = max(competition_weight[competition_id], 1e-12)
            intercepts[competition_id] -= step * gradient_intercept[competition_id] / scale
            advantages[competition_id] -= step * gradient_advantage[competition_id] / scale
        for team in teams:
            scale = max(team_weight[team] + candidate.l2_penalty, 1e-12)
            attack[team] -= (
                step * (gradient_attack[team] + candidate.l2_penalty * attack[team]) / scale
            )
            defence[team] -= (
                step * (gradient_defence[team] + candidate.l2_penalty * defence[team]) / scale
            )
        mean_attack = math.fsum(attack.values()) / len(attack)
        mean_defence = math.fsum(defence.values()) / len(defence)
        attack = {team: value - mean_attack for team, value in attack.items()}
        defence = {team: value - mean_defence for team, value in defence.items()}
        for competition_id in intercepts:
            intercepts[competition_id] += mean_attack - mean_defence
        if checkpoint_callback is not None and iteration + 1 in checkpoint_iterations:
            checkpoint_rho = (
                _fit_rho(eligible, intercepts, advantages, attack, defence, weights)
                if fit_dixon_coles_rho
                else 0.0
            )
            checkpoint_callback(
                FittedGoalParameters(
                    dict(intercepts),
                    dict(advantages),
                    dict(attack),
                    dict(defence),
                    checkpoint_rho,
                    candidate.half_life_days,
                    candidate.l2_penalty,
                    training_cutoff or max(sample.kickoff for sample in eligible),
                    iteration + 1,
                )
            )
    rho = (
        _fit_rho(eligible, intercepts, advantages, attack, defence, weights)
        if fit_dixon_coles_rho
        else 0.0
    )
    return FittedGoalParameters(
        competition_intercepts=dict(intercepts),
        home_advantages=dict(advantages),
        attack=dict(attack),
        defence=dict(defence),
        rho=rho,
        half_life_days=candidate.half_life_days,
        l2_penalty=candidate.l2_penalty,
        training_cutoff=training_cutoff or max(sample.kickoff for sample in eligible),
        iterations=iterations,
    )


def fit_goal_parameters(
    samples: Sequence[ResearchSample],
    candidate: GoalHyperparameterCandidate,
    *,
    iterations: int = 600,
    learning_rate: float = 0.18,
) -> FittedGoalParameters:
    return _fit_goal_parameters_from_samples(
        tuple(
            sorted(
                (sample for sample in samples if sample.eligible),
                key=lambda sample: (sample.kickoff, str(sample.fixture_id)),
            )
        ),
        candidate,
        iterations=iterations,
        learning_rate=learning_rate,
    )


def provisional_shadow_fit_samples(
    samples: Sequence[ResearchSample],
) -> tuple[ResearchSample, ...]:
    """Return the legitimate M6 rows usable by the provisional shadow baseline."""

    result = tuple(
        sorted(
            (
                sample
                for sample in samples
                if sample.eligible and sample.target_observed_at > sample.kickoff
            ),
            key=lambda sample: (sample.kickoff, str(sample.fixture_id)),
        )
    )
    if not result:
        raise ValueError("provisional shadow fitting requires eligible completed fixtures")
    return result


def fit_provisional_shadow_goal_parameters(
    samples: Sequence[ResearchSample],
    candidate: GoalHyperparameterCandidate = GoalHyperparameterCandidate(
        SHADOW_BASELINE_HALF_LIFE_DAYS,
        SHADOW_BASELINE_L2_PENALTY,
    ),
    *,
    iterations: int = 600,
) -> FittedGoalParameters:
    """Fit the simplest raw shadow benchmark without claiming M6 selection."""

    fit_samples = provisional_shadow_fit_samples(samples)
    return _fit_goal_parameters_from_samples(
        fit_samples,
        candidate,
        iterations=iterations,
        fit_dixon_coles_rho=False,
        training_cutoff=max(sample.target_observed_at for sample in fit_samples),
    )


def fit_selected_shadow_goal_parameters(
    samples: Sequence[ResearchSample],
    candidate: GoalHyperparameterCandidate,
    *,
    iterations: int = 600,
) -> FittedGoalParameters:
    """Refit a frozen M6-selected B3 candidate on all admissible completed rows.

    Hyperparameter selection remains an earlier development-fold operation.  This
    deployment refit may use every currently available leakage-safe completed row,
    including the isolated evaluation period after its metrics have been reported,
    because the resulting artifact is prospective-only and cannot rewrite that
    historical evaluation.
    """

    fit_samples = provisional_shadow_fit_samples(samples)
    return _fit_goal_parameters_from_samples(
        fit_samples,
        candidate,
        iterations=iterations,
        fit_dixon_coles_rho=True,
        training_cutoff=max(sample.target_observed_at for sample in fit_samples),
    )


def _dc_tau(home: int, away: int, lambda_home: float, lambda_away: float, rho: float) -> float:
    if (home, away) == (0, 0):
        return 1 - lambda_home * lambda_away * rho
    if (home, away) == (0, 1):
        return 1 + lambda_home * rho
    if (home, away) == (1, 0):
        return 1 + lambda_away * rho
    if (home, away) == (1, 1):
        return 1 - rho
    return 1.0


def _fit_rho(
    samples: Sequence[ResearchSample],
    intercepts: dict[UUID, float],
    advantages: dict[UUID, float],
    attack: dict[UUID, float],
    defence: dict[UUID, float],
    weights: Sequence[float],
) -> float:
    candidates = tuple(index / 100 for index in range(-30, 31))
    scored: list[tuple[float, float]] = []
    for rho in candidates:
        loss = 0.0
        valid = True
        for sample, weight in zip(samples, weights, strict=True):
            lambda_home = math.exp(
                intercepts[sample.competition_id]
                + advantages[sample.competition_id]
                + attack[sample.home_team_id]
                - defence[sample.away_team_id]
            )
            lambda_away = math.exp(
                intercepts[sample.competition_id]
                + attack[sample.away_team_id]
                - defence[sample.home_team_id]
            )
            tau = _dc_tau(
                sample.actual_home_goals,
                sample.actual_away_goals,
                lambda_home,
                lambda_away,
                rho,
            )
            if tau <= 0 or not math.isfinite(tau):
                valid = False
                break
            log_probability = (
                -lambda_home
                + sample.actual_home_goals * math.log(lambda_home)
                - math.lgamma(sample.actual_home_goals + 1)
                - lambda_away
                + sample.actual_away_goals * math.log(lambda_away)
                - math.lgamma(sample.actual_away_goals + 1)
                + math.log(tau)
            )
            loss -= weight * log_probability
        if valid:
            scored.append((loss, rho))
    if not scored:
        raise ValueError("no valid Dixon-Coles rho candidate")
    return min(scored, key=lambda item: (round(item[0], 12), abs(item[1]), item[1]))[1]


def predict_goal_model(
    sample: ResearchSample,
    parameters: FittedGoalParameters,
    variant: GoalModelVariant,
    *,
    strict_team_scope: bool = False,
) -> GoalModelResult | None:
    if sample.competition_id not in parameters.competition_intercepts:
        return None
    # Legacy replay remains available to explain immutable historical reports.
    # Strict research must reject missing parameters before constructing an input.
    if strict_team_scope and (
        sample.competition_id not in parameters.home_advantages
        or any(
            team not in parameters.attack or team not in parameters.defence
            for team in (sample.home_team_id, sample.away_team_id)
        )
    ):
        return None
    model_input = GoalModelInput(
        competition_scoring_intercept=parameters.competition_intercepts[sample.competition_id],
        home_advantage_log=parameters.home_advantages[sample.competition_id],
        home_attack_log_strength=parameters.attack.get(sample.home_team_id, 0.0),
        home_defence_log_strength=parameters.defence.get(sample.home_team_id, 0.0),
        away_attack_log_strength=parameters.attack.get(sample.away_team_id, 0.0),
        away_defence_log_strength=parameters.defence.get(sample.away_team_id, 0.0),
        data_class=sample.data_class,
        dixon_coles_rho=parameters.rho if variant is GoalModelVariant.DIXON_COLES else 0.0,
    )
    inference = infer_goal_model(model_input, variant=variant)
    return inference.result


def fit_competition_priors(samples: Sequence[ResearchSample]) -> dict[UUID, CompetitionPrior]:
    grouped: dict[UUID, list[ResearchSample]] = defaultdict(list)
    for sample in samples:
        grouped[sample.competition_id].append(sample)
    priors: dict[UUID, CompetitionPrior] = {}
    for competition_id, values in grouped.items():
        count = len(values)
        outcomes = [
            sum(sample.actual_outcome is outcome for sample in values) + 1
            for outcome in (ActualOutcome.HOME, ActualOutcome.DRAW, ActualOutcome.AWAY)
        ]
        priors[competition_id] = CompetitionPrior(
            one_x_two=tuple(value / (count + 3) for value in outcomes),  # type: ignore[arg-type]
            btts=(sum(sample.actual_btts for sample in values) + 1) / (count + 2),
            over_2_5=(sum(sample.actual_over_2_5 for sample in values) + 1) / (count + 2),
        )
    return priors


def fit_elo(
    samples: Sequence[ResearchSample],
    *,
    k_factor: float = 20.0,
    home_advantage_points: float = 65.0,
) -> FittedElo:
    ratings: dict[UUID, float] = defaultdict(lambda: 1500.0)
    ordered = sorted(samples, key=lambda sample: (sample.kickoff, str(sample.fixture_id)))
    for sample in ordered:
        expected_home = 1 / (
            1
            + 10
            ** (
                -(
                    ratings[sample.home_team_id]
                    - ratings[sample.away_team_id]
                    + home_advantage_points
                )
                / 400
            )
        )
        actual_home = (
            1.0
            if sample.actual_outcome is ActualOutcome.HOME
            else 0.5
            if sample.actual_outcome is ActualOutcome.DRAW
            else 0.0
        )
        update = k_factor * (actual_home - expected_home)
        ratings[sample.home_team_id] += update
        ratings[sample.away_team_id] -= update
    return FittedElo(
        dict(ratings), fit_competition_priors(samples), k_factor, home_advantage_points
    )


def _scoreline_probability(result: GoalModelResult, home_goals: int, away_goals: int) -> float:
    if home_goals > result.score_grid_max or away_goals > result.score_grid_max:
        return METRIC_EPSILON
    return result.joint_score_probabilities[home_goals][away_goals]


def benchmark_predictions(
    training: Sequence[ResearchSample],
    evaluation: Sequence[ResearchSample],
    candidate: GoalHyperparameterCandidate,
    *,
    strict_team_scope: bool = False,
    fitted_parameters: FittedGoalParameters | None = None,
) -> tuple[BenchmarkPrediction, ...]:
    priors = fit_competition_priors(training)
    elo = fit_elo(training)
    parameters = fitted_parameters or fit_goal_parameters(training, candidate)
    predictions: list[BenchmarkPrediction] = []
    for sample in evaluation:
        prior = priors.get(sample.competition_id)
        if prior is None:
            continue
        base = dict(
            fixture_id=sample.fixture_id,
            actual_outcome=sample.actual_outcome,
            actual_btts=sample.actual_btts,
            actual_over_2_5=sample.actual_over_2_5,
            actual_home_goals=sample.actual_home_goals,
            actual_away_goals=sample.actual_away_goals,
            data_class=sample.data_class,
            competition_id=sample.competition_id,
        )
        predictions.append(
            BenchmarkPrediction(
                model=BenchmarkModel.B0_COMPETITION_PRIOR,
                one_x_two=prior.one_x_two,
                btts=prior.btts,
                over_2_5=prior.over_2_5,
                **base,
            )
        )
        expected_home = 1 / (
            1
            + 10
            ** (
                -(
                    elo.ratings.get(sample.home_team_id, 1500.0)
                    - elo.ratings.get(sample.away_team_id, 1500.0)
                    + elo.home_advantage_points
                )
                / 400
            )
        )
        draw = prior.one_x_two[1]
        predictions.append(
            BenchmarkPrediction(
                model=BenchmarkModel.B1_ELO,
                one_x_two=((1 - draw) * expected_home, draw, (1 - draw) * (1 - expected_home)),
                btts=prior.btts,
                over_2_5=prior.over_2_5,
                **base,
            )
        )
        for variant, model in (
            (GoalModelVariant.INDEPENDENT_POISSON, BenchmarkModel.B2_INDEPENDENT_POISSON),
            (GoalModelVariant.DIXON_COLES, BenchmarkModel.B3_DIXON_COLES),
        ):
            result = predict_goal_model(
                sample, parameters, variant, strict_team_scope=strict_team_scope
            )
            if result is None:
                continue
            predictions.append(
                BenchmarkPrediction(
                    model=model,
                    one_x_two=(result.one_x_two.home, result.one_x_two.draw, result.one_x_two.away),
                    btts=result.btts.yes,
                    over_2_5=result.over_under_2_5.yes,
                    scoreline_probability=_scoreline_probability(
                        result, sample.actual_home_goals, sample.actual_away_goals
                    ),
                    **base,
                )
            )
    return tuple(predictions)


def multiclass_log_loss(
    probabilities: Sequence[tuple[float, float, float]], outcomes: Sequence[ActualOutcome]
) -> float:
    indices = {ActualOutcome.HOME: 0, ActualOutcome.DRAW: 1, ActualOutcome.AWAY: 2}
    return -math.fsum(
        math.log(_clip_metric(probability[indices[outcome]]))
        for probability, outcome in zip(probabilities, outcomes, strict=True)
    ) / len(outcomes)


def multiclass_brier(
    probabilities: Sequence[tuple[float, float, float]], outcomes: Sequence[ActualOutcome]
) -> float:
    indices = {ActualOutcome.HOME: 0, ActualOutcome.DRAW: 1, ActualOutcome.AWAY: 2}
    return math.fsum(
        math.fsum(
            (value - float(index == indices[outcome])) ** 2
            for index, value in enumerate(probability)
        )
        for probability, outcome in zip(probabilities, outcomes, strict=True)
    ) / len(outcomes)


def ranked_probability_score(
    probabilities: Sequence[tuple[float, float, float]], outcomes: Sequence[ActualOutcome]
) -> float:
    indices = {ActualOutcome.HOME: 0, ActualOutcome.DRAW: 1, ActualOutcome.AWAY: 2}
    total = 0.0
    for probability, outcome in zip(probabilities, outcomes, strict=True):
        actual = tuple(float(index == indices[outcome]) for index in range(3))
        total += (probability[0] - actual[0]) ** 2
        total += (probability[0] + probability[1] - actual[0] - actual[1]) ** 2
    return total / len(outcomes)


def binary_log_loss(probabilities: Sequence[float], outcomes: Sequence[bool]) -> float:
    return -math.fsum(
        math.log(_clip_metric(probability if outcome else 1 - probability))
        for probability, outcome in zip(probabilities, outcomes, strict=True)
    ) / len(outcomes)


def binary_brier(probabilities: Sequence[float], outcomes: Sequence[bool]) -> float:
    return math.fsum(
        (probability - float(outcome)) ** 2
        for probability, outcome in zip(probabilities, outcomes, strict=True)
    ) / len(outcomes)


def evaluate_predictions(
    predictions: Sequence[BenchmarkPrediction], *, minimum_samples: int = 1
) -> MetricSummary:
    if len(predictions) < minimum_samples:
        return MetricSummary(ResearchStatus.INSUFFICIENT_EVIDENCE, len(predictions), *(None,) * 8)
    probabilities = [prediction.one_x_two for prediction in predictions]
    outcomes = [prediction.actual_outcome for prediction in predictions]
    btts = [prediction.btts for prediction in predictions]
    btts_actual = [prediction.actual_btts for prediction in predictions]
    over = [prediction.over_2_5 for prediction in predictions]
    over_actual = [prediction.actual_over_2_5 for prediction in predictions]
    score_probabilities = [
        prediction.scoreline_probability
        for prediction in predictions
        if prediction.scoreline_probability is not None
    ]
    return MetricSummary(
        ResearchStatus.OK,
        len(predictions),
        multiclass_log_loss(probabilities, outcomes),
        multiclass_brier(probabilities, outcomes),
        ranked_probability_score(probabilities, outcomes),
        binary_log_loss(btts, btts_actual),
        binary_brier(btts, btts_actual),
        binary_log_loss(over, over_actual),
        binary_brier(over, over_actual),
        -math.fsum(math.log(_clip_metric(value)) for value in score_probabilities)
        / len(score_probabilities)
        if score_probabilities
        else None,
    )


def _weighted_scoreline_nll(
    samples: Sequence[ResearchSample],
    parameters: FittedGoalParameters,
    variant: GoalModelVariant,
) -> tuple[float, bool]:
    eligible = tuple(
        sorted(
            (sample for sample in samples if sample.eligible),
            key=lambda sample: (sample.kickoff, str(sample.fixture_id)),
        )
    )
    weights = _sample_weights(eligible, parameters.half_life_days)
    losses: list[float] = []
    valid = True
    for sample in eligible:
        result = predict_goal_model(sample, parameters, variant)
        if result is None:
            valid = False
            losses.append(-math.log(METRIC_EPSILON))
            continue
        probability = _scoreline_probability(
            result, sample.actual_home_goals, sample.actual_away_goals
        )
        losses.append(-math.log(_clip_metric(probability)))
        valid = valid and all(
            math.isfinite(value) and value > 0 for value in (result.lambda_home, result.lambda_away)
        )
        valid = valid and math.isclose(
            math.fsum((result.one_x_two.home, result.one_x_two.draw, result.one_x_two.away)),
            1.0,
            abs_tol=1e-10,
        )
    denominator = math.fsum(weights)
    return (
        math.fsum(weight * loss for weight, loss in zip(weights, losses, strict=True))
        / denominator,
        valid,
    )


def candidate_grid_diagnostics(
    samples: Sequence[ResearchSample],
    *,
    candidates: Sequence[GoalHyperparameterCandidate] | None = None,
    iterations: int = 600,
) -> tuple[CandidateGridDiagnostic, ...]:
    """Fit the bounded canonical grid for descriptive, non-promotional diagnostics."""

    eligible = tuple(
        sorted(
            (sample for sample in samples if sample.eligible),
            key=lambda sample: (sample.kickoff, str(sample.fixture_id)),
        )
    )
    if not eligible:
        raise ValueError("candidate diagnostics require eligible samples")
    grid = tuple(candidates or canonical_shadow_candidate_grid())
    if any(candidate not in canonical_shadow_candidate_grid() for candidate in grid):
        raise ValueError("candidate diagnostics may use only the canonical M13.5 grid")
    diagnostics: list[CandidateGridDiagnostic] = []
    for candidate in sorted(grid):
        parameters = fit_goal_parameters(eligible, candidate, iterations=iterations)
        forecasts: list[ForecastDiagnostic] = []
        numerical_validity: list[bool] = []
        for sample in eligible:
            result = predict_goal_model(sample, parameters, GoalModelVariant.INDEPENDENT_POISSON)
            if result is None:
                numerical_validity.append(False)
                continue
            effects = (
                parameters.attack.get(sample.home_team_id, 0.0),
                parameters.defence.get(sample.home_team_id, 0.0),
                parameters.attack.get(sample.away_team_id, 0.0),
                parameters.defence.get(sample.away_team_id, 0.0),
            )
            forecasts.append(
                ForecastDiagnostic(
                    fixture_id=sample.fixture_id,
                    one_x_two=(
                        result.one_x_two.home,
                        result.one_x_two.draw,
                        result.one_x_two.away,
                    ),
                    lambdas=(result.lambda_home, result.lambda_away),
                    uses_nonzero_team_effect=any(
                        abs(value) > TEAM_EFFECT_ZERO_TOLERANCE for value in effects
                    ),
                    uses_pooled_fallback=False,
                )
            )
            numerical_validity.append(True)
        independent_nll, independent_valid = _weighted_scoreline_nll(
            eligible, parameters, GoalModelVariant.INDEPENDENT_POISSON
        )
        dixon_coles_nll, dixon_coles_valid = _weighted_scoreline_nll(
            eligible, parameters, GoalModelVariant.DIXON_COLES
        )
        diagnostics.append(
            CandidateGridDiagnostic(
                candidate=candidate,
                team_effects=team_effect_diagnostics(parameters),
                rho=parameters.rho,
                independent_scoreline_nll=independent_nll,
                dixon_coles_scoreline_nll=dixon_coles_nll,
                differentiation=forecast_differentiation(forecasts),
                numerically_valid=(
                    bool(numerical_validity)
                    and all(numerical_validity)
                    and independent_valid
                    and dixon_coles_valid
                ),
            )
        )
    return tuple(diagnostics)


def reliability_diagnostics(
    probabilities: Sequence[float], outcomes: Sequence[bool], *, bins: int = RELIABILITY_BIN_COUNT
) -> CalibrationDiagnostics:
    if bins <= 1:
        raise ValueError("reliability diagnostics require at least two bins")
    grouped: list[list[tuple[float, bool]]] = [[] for _ in range(bins)]
    for probability, outcome in zip(probabilities, outcomes, strict=True):
        index = min(bins - 1, int(probability * bins))
        grouped[index].append((probability, outcome))
    result: list[ReliabilityBin] = []
    ece = 0.0
    for index, values in enumerate(grouped):
        mean_probability = math.fsum(value[0] for value in values) / len(values) if values else None
        observed = math.fsum(value[1] for value in values) / len(values) if values else None
        if values and mean_probability is not None and observed is not None:
            ece += len(values) / len(probabilities) * abs(mean_probability - observed)
        result.append(
            ReliabilityBin(
                index / bins,
                (index + 1) / bins,
                len(values),
                mean_probability,
                observed,
            )
        )
    return CalibrationDiagnostics(len(probabilities), ece, tuple(result))


def multiclass_reliability_diagnostics(
    probabilities: Sequence[tuple[float, float, float]], outcomes: Sequence[ActualOutcome]
) -> CalibrationDiagnostics:
    indices = {ActualOutcome.HOME: 0, ActualOutcome.DRAW: 1, ActualOutcome.AWAY: 2}
    flattened_probabilities: list[float] = []
    flattened_outcomes: list[bool] = []
    for probability, outcome in zip(probabilities, outcomes, strict=True):
        for index, value in enumerate(probability):
            flattened_probabilities.append(value)
            flattened_outcomes.append(index == indices[outcome])
    return reliability_diagnostics(flattened_probabilities, flattened_outcomes)


def fit_platt_calibrator(
    probabilities: Sequence[float], outcomes: Sequence[bool], *, iterations: int = 80
) -> PlattCalibrator:
    if len(probabilities) != len(outcomes) or not probabilities:
        raise ValueError("Platt calibration requires matching non-empty OOF data")
    x_values = [
        math.log(_clip_metric(value) / (1 - _clip_metric(value))) for value in probabilities
    ]
    intercept = 0.0
    slope = 1.0
    for _ in range(iterations):
        gradient_0 = gradient_1 = 0.0
        hessian_00 = hessian_01 = hessian_11 = 0.0
        for x_value, outcome in zip(x_values, outcomes, strict=True):
            predicted = _sigmoid(intercept + slope * x_value)
            residual = predicted - float(outcome)
            variance = max(predicted * (1 - predicted), 1e-9)
            gradient_0 += residual
            gradient_1 += residual * x_value
            hessian_00 += variance
            hessian_01 += variance * x_value
            hessian_11 += variance * x_value * x_value
        hessian_00 += 1e-6
        hessian_11 += 1e-6
        determinant = hessian_00 * hessian_11 - hessian_01 * hessian_01
        if determinant <= 1e-12:
            break
        delta_0 = (gradient_0 * hessian_11 - gradient_1 * hessian_01) / determinant
        delta_1 = (gradient_1 * hessian_00 - gradient_0 * hessian_01) / determinant
        intercept -= delta_0
        slope -= delta_1
        if max(abs(delta_0), abs(delta_1)) < 1e-10:
            break
    if not math.isfinite(intercept) or not math.isfinite(slope):
        raise ValueError("Platt calibration did not produce finite parameters")
    return PlattCalibrator(intercept, slope, len(probabilities))


def fit_temperature_calibrator(
    probabilities: Sequence[tuple[float, float, float]], outcomes: Sequence[ActualOutcome]
) -> TemperatureCalibrator:
    if len(probabilities) != len(outcomes) or not probabilities:
        raise ValueError("temperature calibration requires matching non-empty OOF data")
    candidates = tuple(0.5 + index * 0.025 for index in range(101))
    scored = []
    for temperature in candidates:
        calibrator = TemperatureCalibrator(temperature, len(probabilities))
        calibrated = [calibrator.apply(value) for value in probabilities]
        scored.append((multiclass_log_loss(calibrated, outcomes), temperature))
    selected = min(scored, key=lambda value: (round(value[0], 12), abs(value[1] - 1), value[1]))[1]
    return TemperatureCalibrator(selected, len(probabilities))


def isotonic_candidate_status(sample_count: int) -> ResearchStatus:
    return (
        ResearchStatus.OK
        if sample_count >= ISOTONIC_MINIMUM_SAMPLES
        else ResearchStatus.INSUFFICIENT_EVIDENCE
    )


def select_hyperparameters(
    development: DevelopmentDataset,
    candidates: Sequence[GoalHyperparameterCandidate],
) -> HyperparameterSelection:
    if not development.folds:
        raise ValueError("hyperparameter selection requires development folds")
    evaluations: list[CandidateEvaluation] = []
    for candidate in sorted(candidates):
        fold_losses: list[float] = []
        prediction_count = 0
        for fold in development.folds:
            predictions = benchmark_predictions(
                fold.training_samples, fold.validation_samples, candidate
            )
            dc = [
                prediction
                for prediction in predictions
                if prediction.model is BenchmarkModel.B3_DIXON_COLES
            ]
            if not dc:
                fold_losses.append(math.inf)
                continue
            fold_losses.append(evaluate_predictions(dc).one_x_two_log_loss or math.inf)
            prediction_count += len(dc)
        mean = math.fsum(fold_losses) / len(fold_losses)
        evaluations.append(
            CandidateEvaluation(candidate, tuple(fold_losses), mean, prediction_count)
        )
    selected_evaluation = min(
        evaluations,
        key=lambda value: (
            round(value.mean_log_loss, 12),
            value.candidate.half_life_days,
            value.candidate.l2_penalty,
        ),
    )
    return HyperparameterSelection(selected_evaluation.candidate, tuple(evaluations))


def development_oof_predictions(
    development: DevelopmentDataset, candidate: GoalHyperparameterCandidate
) -> tuple[BenchmarkPrediction, ...]:
    predictions: list[BenchmarkPrediction] = []
    for fold in development.folds:
        predictions.extend(
            benchmark_predictions(fold.training_samples, fold.validation_samples, candidate)
        )
    return tuple(predictions)


def matched_development_comparison(
    development: DevelopmentDataset,
    candidate: GoalHyperparameterCandidate,
) -> dict[str, Any]:
    """Compare B0-B3 only on fixture IDs forecast by every canonical family."""

    models = (
        BenchmarkModel.B0_COMPETITION_PRIOR,
        BenchmarkModel.B1_ELO,
        BenchmarkModel.B2_INDEPENDENT_POISSON,
        BenchmarkModel.B3_DIXON_COLES,
    )
    if not development.folds:
        return {
            "status": ResearchStatus.INSUFFICIENT_EVIDENCE.value,
            "reason": "no legitimate M6 development folds are available",
            "matched_sample_count": 0,
            "metrics": {},
        }
    predictions = development_oof_predictions(development, candidate)
    fixture_ids_by_model = {
        model: {prediction.fixture_id for prediction in predictions if prediction.model is model}
        for model in models
    }
    matched_ids = set.intersection(*(fixture_ids_by_model[model] for model in models))
    metrics = {}
    for model in models:
        values = tuple(
            prediction
            for prediction in predictions
            if prediction.model is model and prediction.fixture_id in matched_ids
        )
        metrics[model.value] = _metric_dict(evaluate_predictions(values))
    return {
        "status": ResearchStatus.OK.value,
        "reason": "matched chronological development predictions only",
        "matched_sample_count": len(matched_ids),
        "metrics": metrics,
    }


def apply_calibration(
    predictions: Sequence[BenchmarkPrediction],
    temperature: TemperatureCalibrator,
    btts_platt: PlattCalibrator,
    over_platt: PlattCalibrator,
) -> tuple[BenchmarkPrediction, ...]:
    return tuple(
        BenchmarkPrediction(
            fixture_id=prediction.fixture_id,
            model=BenchmarkModel.B3_DIXON_COLES_CALIBRATED,
            one_x_two=temperature.apply(prediction.one_x_two),
            btts=btts_platt.apply(prediction.btts),
            over_2_5=over_platt.apply(prediction.over_2_5),
            actual_outcome=prediction.actual_outcome,
            actual_btts=prediction.actual_btts,
            actual_over_2_5=prediction.actual_over_2_5,
            actual_home_goals=prediction.actual_home_goals,
            actual_away_goals=prediction.actual_away_goals,
            data_class=prediction.data_class,
            competition_id=prediction.competition_id,
            scoreline_probability=prediction.scoreline_probability,
        )
        for prediction in predictions
    )


def dataset_fingerprint(samples: Sequence[ResearchSample]) -> str:
    return _hash(
        [
            {
                "fixture_id": str(sample.fixture_id),
                "kickoff": sample.kickoff.isoformat(),
                "prediction_cutoff": sample.prediction_cutoff.isoformat(),
                "feature_snapshot_hash": sample.feature_snapshot_hash,
                "target": [sample.actual_home_goals, sample.actual_away_goals],
                "target_observed_at": sample.target_observed_at.isoformat(),
                "status": sample.status.value,
            }
            for sample in samples
        ]
    )


def calibration_fitting_sample_fingerprint(
    predictions: Sequence[BenchmarkPrediction],
) -> str:
    """Fingerprint the exact OOF raw predictions and targets used to fit calibration."""

    return _hash(
        [
            {
                "fixture_id": str(prediction.fixture_id),
                "model": prediction.model.value,
                "one_x_two": prediction.one_x_two,
                "btts": prediction.btts,
                "over_2_5": prediction.over_2_5,
                "actual_outcome": prediction.actual_outcome.value,
                "actual_btts": prediction.actual_btts,
                "actual_over_2_5": prediction.actual_over_2_5,
            }
            for prediction in predictions
        ]
    )


def _metric_dict(summary: MetricSummary) -> dict[str, object]:
    result = asdict(summary)
    result["status"] = summary.status.value
    return result


def build_evaluation_report(
    *,
    samples: Sequence[ResearchSample],
    plan: WalkForwardPlan,
    code_commit: str,
    candidates: Sequence[GoalHyperparameterCandidate],
    created_at: datetime | None = None,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "evaluation_schema_version": EVALUATION_SCHEMA_VERSION,
        "research_protocol_version": RESEARCH_PROTOCOL_VERSION,
        "cutoff_policy_version": RESEARCH_CUTOFF_POLICY_VERSION,
        "fold_policy_version": FOLD_POLICY_VERSION,
        "calibration_research_schema_version": CALIBRATION_RESEARCH_SCHEMA_VERSION,
        "data_contract_version": DATA_CONTRACT_VERSION,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "model_specification_version": GOAL_MODEL_SPECIFICATION_VERSION,
        "code_commit": code_commit,
        "dataset_fingerprint": dataset_fingerprint(samples),
        "dataset_sample_count": len(samples),
        "eligible_sample_count": sum(sample.eligible for sample in samples),
        "dataset_range": {
            "first_kickoff": min((sample.kickoff.isoformat() for sample in samples), default=None),
            "last_kickoff": max((sample.kickoff.isoformat() for sample in samples), default=None),
            "latest_prediction_cutoff": max(
                (sample.prediction_cutoff.isoformat() for sample in samples), default=None
            ),
        },
        "deterministic": True,
        "random_seed": None,
        "status": plan.status.value,
        "warnings": [] if plan.status is ResearchStatus.OK else [plan.reason],
        "folds": [fold.serializable() for fold in plan.development.folds],
        "final_holdout": {
            "sample_count": len(plan.final_holdout.samples),
            "start": plan.final_holdout.samples[0].kickoff.isoformat()
            if plan.final_holdout.samples
            else None,
            "end": plan.final_holdout.samples[-1].kickoff.isoformat()
            if plan.final_holdout.samples
            else None,
        },
        "hyperparameter_candidates": [asdict(candidate) for candidate in candidates],
        "selected_candidate": None,
        "candidate_results": [],
        "calibration_candidates": {},
        "metrics": {},
        "model_comparison": {},
        "subgroup_metrics": {},
        "sample_sufficiency_status": "INSUFFICIENT_REAL_HISTORY_FOR_MODEL_SELECTION"
        if plan.status is not ResearchStatus.OK
        else "EVALUATED",
        "cost_compute_summary": {
            "provider_calls": 0,
            "network_calls": 0,
            "ai_calls": 0,
            "external_cost_gbp": 0.0,
            "compute": "local_cpu",
        },
    }
    if plan.status is ResearchStatus.OK:
        selection = select_hyperparameters(plan.development, candidates)
        oof = development_oof_predictions(plan.development, selection.selected)
        oof_dc = [value for value in oof if value.model is BenchmarkModel.B3_DIXON_COLES]
        calibration_sample_fingerprint = calibration_fitting_sample_fingerprint(oof_dc)
        temperature = fit_temperature_calibrator(
            [value.one_x_two for value in oof_dc], [value.actual_outcome for value in oof_dc]
        )
        btts_platt = fit_platt_calibrator(
            [value.btts for value in oof_dc], [value.actual_btts for value in oof_dc]
        )
        over_platt = fit_platt_calibrator(
            [value.over_2_5 for value in oof_dc], [value.actual_over_2_5 for value in oof_dc]
        )
        raw_1x2 = [value.one_x_two for value in oof_dc]
        actual_1x2 = [value.actual_outcome for value in oof_dc]
        calibrated_1x2 = [temperature.apply(value) for value in raw_1x2]
        raw_btts = [value.btts for value in oof_dc]
        actual_btts = [value.actual_btts for value in oof_dc]
        calibrated_btts = [btts_platt.apply(value) for value in raw_btts]
        raw_over = [value.over_2_5 for value in oof_dc]
        actual_over = [value.actual_over_2_5 for value in oof_dc]
        calibrated_over = [over_platt.apply(value) for value in raw_over]
        raw_1x2_ece = multiclass_reliability_diagnostics(raw_1x2, actual_1x2)
        calibrated_1x2_ece = multiclass_reliability_diagnostics(calibrated_1x2, actual_1x2)
        raw_btts_ece = reliability_diagnostics(raw_btts, actual_btts)
        calibrated_btts_ece = reliability_diagnostics(calibrated_btts, actual_btts)
        raw_over_ece = reliability_diagnostics(raw_over, actual_over)
        calibrated_over_ece = reliability_diagnostics(calibrated_over, actual_over)
        temperature_selected = (
            multiclass_log_loss(calibrated_1x2, actual_1x2)
            < multiclass_log_loss(raw_1x2, actual_1x2) - 1e-9
            and calibrated_1x2_ece.expected_calibration_error
            <= raw_1x2_ece.expected_calibration_error + 0.01
        )
        btts_platt_selected = (
            binary_log_loss(calibrated_btts, actual_btts)
            < binary_log_loss(raw_btts, actual_btts) - 1e-9
            and calibrated_btts_ece.expected_calibration_error
            <= raw_btts_ece.expected_calibration_error + 0.01
        )
        over_platt_selected = (
            binary_log_loss(calibrated_over, actual_over)
            < binary_log_loss(raw_over, actual_over) - 1e-9
            and calibrated_over_ece.expected_calibration_error
            <= raw_over_ece.expected_calibration_error + 0.01
        )
        selected_temperature = (
            temperature if temperature_selected else TemperatureCalibrator(1.0, len(oof_dc))
        )
        selected_btts = (
            btts_platt if btts_platt_selected else PlattCalibrator(0.0, 1.0, len(oof_dc))
        )
        selected_over = (
            over_platt if over_platt_selected else PlattCalibrator(0.0, 1.0, len(oof_dc))
        )
        holdout_predictions = benchmark_predictions(
            plan.development.samples, plan.final_holdout.samples, selection.selected
        )
        holdout_dc = [
            value for value in holdout_predictions if value.model is BenchmarkModel.B3_DIXON_COLES
        ]
        calibrated = apply_calibration(
            holdout_dc, selected_temperature, selected_btts, selected_over
        )
        all_predictions = tuple(holdout_predictions) + calibrated
        by_model: dict[BenchmarkModel, list[BenchmarkPrediction]] = defaultdict(list)
        for prediction in all_predictions:
            by_model[prediction.model].append(prediction)
        base["selected_candidate"] = asdict(selection.selected)
        base["candidate_results"] = [
            {
                "candidate": asdict(value.candidate),
                "fold_log_losses": value.fold_log_losses,
                "mean_log_loss": value.mean_log_loss,
                "prediction_count": value.prediction_count,
            }
            for value in selection.evaluations
        ]
        base["calibration_candidates"] = {
            "1x2_temperature": {
                **asdict(temperature),
                "fitting_sample_fingerprint": calibration_sample_fingerprint,
                "raw_log_loss": multiclass_log_loss(raw_1x2, actual_1x2),
                "candidate_log_loss": multiclass_log_loss(calibrated_1x2, actual_1x2),
                "raw_ece": raw_1x2_ece.expected_calibration_error,
                "candidate_ece": calibrated_1x2_ece.expected_calibration_error,
                "selected": temperature_selected,
            },
            "btts_platt": {
                **asdict(btts_platt),
                "fitting_sample_fingerprint": calibration_sample_fingerprint,
                "raw_log_loss": binary_log_loss(raw_btts, actual_btts),
                "candidate_log_loss": binary_log_loss(calibrated_btts, actual_btts),
                "raw_ece": raw_btts_ece.expected_calibration_error,
                "candidate_ece": calibrated_btts_ece.expected_calibration_error,
                "selected": btts_platt_selected,
            },
            "over_2_5_platt": {
                **asdict(over_platt),
                "fitting_sample_fingerprint": calibration_sample_fingerprint,
                "raw_log_loss": binary_log_loss(raw_over, actual_over),
                "candidate_log_loss": binary_log_loss(calibrated_over, actual_over),
                "raw_ece": raw_over_ece.expected_calibration_error,
                "candidate_ece": calibrated_over_ece.expected_calibration_error,
                "selected": over_platt_selected,
            },
            "isotonic": {
                "status": isotonic_candidate_status(len(oof_dc)).value,
                "minimum_samples": ISOTONIC_MINIMUM_SAMPLES,
            },
            "fit_source": "OOF_DEVELOPMENT_ONLY",
        }
        base["metrics"] = {
            model.value: _metric_dict(evaluate_predictions(values))
            for model, values in sorted(by_model.items(), key=lambda item: item[0].value)
        }
        baseline_log_loss = base["metrics"][BenchmarkModel.B0_COMPETITION_PRIOR.value][
            "one_x_two_log_loss"
        ]
        complexity = {
            BenchmarkModel.B0_COMPETITION_PRIOR: "constant_competition_prior",
            BenchmarkModel.B1_ELO: "single_state_update",
            BenchmarkModel.B2_INDEPENDENT_POISSON: "penalized_goal_model",
            BenchmarkModel.B3_DIXON_COLES: "penalized_goal_model_plus_rho",
            BenchmarkModel.B3_DIXON_COLES_CALIBRATED: "goal_model_plus_oof_calibration",
        }
        base["model_comparison"] = {
            model.value: {
                "delta_1x2_log_loss_vs_b0": summary["one_x_two_log_loss"] - baseline_log_loss,
                "operational_complexity": complexity[model],
                "external_cost_dependency": "none",
            }
            for model, summary in ((model, base["metrics"][model.value]) for model in by_model)
        }
        subgroup_metrics: dict[str, object] = {}
        for data_class in DataClass:
            values = [value for value in holdout_dc if value.data_class is data_class]
            subgroup_metrics[f"data_class:{data_class.value}"] = _metric_dict(
                evaluate_predictions(values, minimum_samples=30)
            )
        for competition_id in sorted({value.competition_id for value in holdout_dc}, key=str):
            values = [value for value in holdout_dc if value.competition_id == competition_id]
            subgroup_metrics[f"competition:{competition_id}"] = _metric_dict(
                evaluate_predictions(values, minimum_samples=30)
            )
        base["subgroup_metrics"] = subgroup_metrics
        base["calibration_diagnostics"] = {
            "1x2": asdict(
                multiclass_reliability_diagnostics(
                    [value.one_x_two for value in holdout_dc],
                    [value.actual_outcome for value in holdout_dc],
                )
            ),
            "btts": asdict(
                reliability_diagnostics(
                    [value.btts for value in holdout_dc],
                    [value.actual_btts for value in holdout_dc],
                )
            ),
            "over_2_5": asdict(
                reliability_diagnostics(
                    [value.over_2_5 for value in holdout_dc],
                    [value.actual_over_2_5 for value in holdout_dc],
                )
            ),
        }
    report_id = _hash(base)
    return {
        "report_id": report_id,
        "created_at": (created_at or datetime.now(UTC)).isoformat(),
        **base,
    }


def build_shadow_activation_report(
    *,
    samples: Sequence[ResearchSample],
    code_commit: str,
    data_class: DataClass = DataClass.MODEL_BASIC,
    candidate: GoalHyperparameterCandidate = GoalHyperparameterCandidate(
        SHADOW_BASELINE_HALF_LIFE_DAYS,
        SHADOW_BASELINE_L2_PENALTY,
    ),
    inference_scope: dict[str, Any] | None = None,
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Build an immutable M6 report for a provisional shadow-only baseline."""

    plan = build_walk_forward_plan(samples)
    if plan.status is ResearchStatus.OK:
        raise ValueError("shadow activation is only for insufficient-evidence datasets")
    fit_samples = provisional_shadow_fit_samples(samples)
    report = build_evaluation_report(
        samples=samples,
        plan=plan,
        code_commit=code_commit,
        candidates=(candidate,),
        created_at=created_at,
    )
    payload = {
        key: value for key, value in report.items() if key not in {"report_id", "created_at"}
    }
    payload["shadow_activation"] = {
        "permission": "SHADOW_ONLY",
        "evidence_classification": "INSUFFICIENT_EVIDENCE_FOR_PRODUCTION",
        "canonical_sufficiency_state": report["sample_sufficiency_status"],
        "model_variant": GoalModelVariant.INDEPENDENT_POISSON.value,
        "prediction_stage": PredictionStage.EARLY.value,
        "data_class": data_class.value,
        "fit_source": "M6_ELIGIBLE_SAMPLES_POOLED_B2_PROVISIONAL",
        "fit_sample_count": len(fit_samples),
        "m6_eligible_sample_count": report["eligible_sample_count"],
        "fit_dataset_fingerprint": dataset_fingerprint(fit_samples),
        "fit_sample_data_classes": sorted({sample.data_class.value for sample in fit_samples}),
        "competition_ids": sorted({str(sample.competition_id) for sample in fit_samples}),
        "competitions": sorted({sample.competition_name for sample in fit_samples}),
        "inference_scope": inference_scope or {},
        "training_cutoff": max(sample.target_observed_at for sample in fit_samples).isoformat(),
        "provisional_hyperparameters": asdict(candidate),
        "selection_basis": "CANONICAL_CONSERVATIVE_FIXED_CONFIG_NOT_PERFORMANCE_SELECTED",
        "calibration_state": "UNAVAILABLE",
        "unseen_fixture_scope_policy": "POOLED_B2_COMPLETE_SHRINKAGE_WITHIN_ACTIVE_SCOPE",
        "production_promotion_allowed": False,
        "performance_claimed": False,
        "provider_calls": 0,
        "network_calls": 0,
        "external_cost_gbp": 0.0,
    }
    report_id = _hash(payload)
    return {
        "report_id": report_id,
        "created_at": (created_at or datetime.now(UTC)).isoformat(),
        **payload,
    }


def write_evaluation_report(report: dict[str, Any], output_directory: Path) -> tuple[Path, Path]:
    output_directory.mkdir(parents=True, exist_ok=True)
    json_path = output_directory / f"{report['report_id']}.json"
    markdown_path = output_directory / f"{report['report_id']}.md"
    json_payload = json.dumps(report, indent=2, sort_keys=True) + "\n"
    markdown_payload = (
        f"# ElevenVector M6 Evaluation {report['report_id']}\n\n"
        f"- Status: `{report['status']}`\n"
        f"- Samples: `{report['dataset_sample_count']}` total, "
        f"`{report['eligible_sample_count']}` eligible\n"
        f"- Model selection evidence: `{report['sample_sufficiency_status']}`\n"
        "- External cost: `£0.00`\n"
    )
    for path, payload in ((json_path, json_payload), (markdown_path, markdown_payload)):
        if path.exists():
            if path.suffix == ".json":
                existing = json.loads(path.read_text(encoding="utf-8"))
                if existing.get("report_id") == report["report_id"]:
                    continue
            if path.read_text(encoding="utf-8") != payload:
                raise FileExistsError(
                    f"immutable report artifact already exists with different content: {path}"
                )
            continue
        with path.open("x", encoding="utf-8") as handle:
            handle.write(payload)
    return json_path, markdown_path


def _parse_datetime(value: str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _git_commit() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ElevenVector local M6 research harness")
    parser.add_argument("--database-url", default=os.environ.get("ELEVENVECTOR_DATABASE_URL"))
    parser.add_argument(
        "--snapshot",
        type=Path,
        help="run M6 entirely from an immutable local research snapshot",
    )
    parser.add_argument(
        "--export-snapshot",
        type=Path,
        help="write one bounded local snapshot after a database read",
    )
    parser.add_argument(
        "--base-snapshot",
        type=Path,
        help="merge only newly exported samples into an existing immutable snapshot",
    )
    parser.add_argument(
        "--allow-production-read",
        action="store_true",
        help="explicitly permit one bounded export from a hosted database",
    )
    parser.add_argument("--competition-id", type=UUID)
    parser.add_argument("--from-date")
    parser.add_argument("--to-date")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--persist-snapshots-only",
        action="store_true",
        help=(
            "refresh immutable M4 cache entries for the active temporal contract "
            "without model research"
        ),
    )
    parser.add_argument("--output-directory", type=Path, default=Path("data/research/reports"))
    parser.add_argument("--minimum-training-samples", type=int, default=60)
    parser.add_argument("--validation-samples", type=int, default=20)
    parser.add_argument("--final-holdout-samples", type=int, default=40)
    args = parser.parse_args(argv)
    if args.dry_run and args.persist_snapshots_only:
        parser.error("--dry-run and --persist-snapshots-only are mutually exclusive")
    if args.snapshot and (args.competition_id or args.from_date or args.to_date):
        parser.error("snapshot runs cannot apply database cohort filters")
    if args.snapshot and (args.export_snapshot or args.base_snapshot):
        parser.error("--snapshot cannot be combined with snapshot export options")
    if args.base_snapshot and not args.export_snapshot:
        parser.error("--base-snapshot requires --export-snapshot")
    if not args.snapshot and not args.database_url:
        parser.error("--database-url or ELEVENVECTOR_DATABASE_URL is required")
    configuration = WalkForwardConfiguration(
        minimum_training_samples=args.minimum_training_samples,
        validation_samples=args.validation_samples,
        step_samples=args.validation_samples,
        final_holdout_samples=args.final_holdout_samples,
    )
    snapshot_fingerprint = None
    if args.snapshot:
        from .research_snapshot import load_research_snapshot

        snapshot = load_research_snapshot(args.snapshot)
        samples = snapshot.samples
        snapshot_fingerprint = snapshot.fingerprint
        audit = ResearchDatasetBuilder.eligibility_audit(samples)
        traces = {
            "mode": "LOCAL_IMMUTABLE_SNAPSHOT",
            "snapshot_fingerprint": snapshot.fingerprint,
            "source_high_water": snapshot.source_high_water,
        }
    else:
        if not is_local_database(args.database_url):
            if not args.allow_production_read or not args.export_snapshot:
                parser.error(
                    "hosted database reads require one explicit --allow-production-read "
                    "--export-snapshot command"
                )
        with psycopg.connect(args.database_url, autocommit=True) as connection:
            samples = ResearchDatasetBuilder(
                connection, persist_feature_snapshots=args.persist_snapshots_only
            ).build(
                competition_id=args.competition_id,
                from_date=_parse_datetime(args.from_date),
                to_date=_parse_datetime(args.to_date),
            )
            audit = ResearchDatasetBuilder.eligibility_audit(samples)
            traces = ResearchDatasetBuilder(
                connection, persist_feature_snapshots=False
            ).temporal_traces(samples)
        if args.export_snapshot:
            from .research_snapshot import (
                build_research_snapshot,
                load_research_snapshot,
                merge_research_snapshots,
                write_research_snapshot,
            )

            snapshot = build_research_snapshot(samples)
            if args.base_snapshot:
                snapshot = merge_research_snapshots(
                    load_research_snapshot(args.base_snapshot), tuple(samples)
                )
            snapshot_path = write_research_snapshot(snapshot, args.export_snapshot)
            snapshot_fingerprint = snapshot.fingerprint
            traces = {
                "mode": "BOUNDED_DATABASE_EXPORT",
                "snapshot_path": str(snapshot_path),
                "snapshot_fingerprint": snapshot.fingerprint,
                "source_high_water": snapshot.source_high_water,
            }
    plan = build_walk_forward_plan(samples, configuration)
    candidates = canonical_shadow_candidate_grid()
    if args.dry_run:
        print(
            json.dumps(
                {
                    "status": plan.status.value,
                    "reason": plan.reason,
                    "sample_count": len(samples),
                    "eligible_sample_count": sum(sample.eligible for sample in samples),
                    "folds": [fold.serializable() for fold in plan.development.folds],
                    "holdout_count": len(plan.final_holdout.samples),
                    "models": [
                        model.value for model in BenchmarkModel if "CALIBRATED" not in model
                    ],
                    "estimated_external_cost_gbp": 0.0,
                    "provider_calls": 0,
                    "snapshot_fingerprint": snapshot_fingerprint,
                    "eligibility_audit": audit,
                    "temporal_traces": traces,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if args.persist_snapshots_only:
        print(
            json.dumps(
                {
                    "status": plan.status.value,
                    "reason": plan.reason,
                    "eligibility_audit": audit,
                    "temporal_traces": traces,
                    "provider_calls": 0,
                    "estimated_external_cost_gbp": 0.0,
                    "operation": "M4_SNAPSHOT_CACHE_REFRESH_ONLY",
                    "snapshot_fingerprint": snapshot_fingerprint,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    report = build_evaluation_report(
        samples=samples,
        plan=plan,
        code_commit=_git_commit(),
        candidates=candidates,
    )
    json_path, markdown_path = write_evaluation_report(report, args.output_directory)
    print(
        json.dumps(
            {
                "report_id": report["report_id"],
                "json": str(json_path),
                "markdown": str(markdown_path),
                "snapshot_fingerprint": snapshot_fingerprint,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
