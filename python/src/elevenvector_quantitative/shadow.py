"""M13 prospective shadow mode primitives and governed persistence.

This module is intentionally provider-neutral.  It plans cutoff-safe stages,
scores immutable M7 snapshots after outcomes are known, and records operational
evidence without changing prediction or registry rows.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .decision import (
    CandidateEvidence,
    DailyDecisionRun,
    DecisionService,
    PoolMode,
    RunMode,
    assess_baq,
    evaluate_candidate,
)
from .features import FeatureEngine, PredictionStage
from .goal_model import GoalModelVariant, reconstruct_scoreline_probability
from .market import (
    ComparisonScope,
    ComparisonState,
    CompletionState,
    EvidenceQualityState,
    FreshnessPolicy,
    FreshnessState,
    Market,
    MarketService,
    WilliamHillEvidenceState,
    build_market_intelligence,
    compare_provider_snapshots,
    expected_outcomes,
)
from .registry import (
    ArtifactStatus,
    CalibrationBundle,
    CalibrationDomain,
    CompatibilityError,
    RegistryRole,
    RegistryService,
    apply_calibrators,
    build_prediction_snapshot,
    infer_with_artifact,
)
from .research import (
    ActualOutcome,
    binary_brier,
    binary_log_loss,
    multiclass_brier,
    multiclass_log_loss,
    multiclass_reliability_diagnostics,
    ranked_probability_score,
    reliability_diagnostics,
)

PROSPECTIVE_PROTOCOL_VERSION = "prospective-shadow-v1.0.0"
STAGE_SCHEDULER_POLICY_VERSION = "stage-scheduler-v1.0.0"
EVALUATION_SCHEMA_VERSION = "prospective-evaluation-v1.0.0"
OUTCOME_JOIN_POLICY_VERSION = "outcome-join-v1.0.0"
SHADOW_COMPARISON_POLICY_VERSION = "shadow-comparison-v1.0.0"
MARKET_FREEZE_POLICY_VERSION = "prospective-market-freeze-v1.0.0"
METRIC_EPSILON = 1e-15


class ShadowStatus(StrEnum):
    DUE = "DUE"
    NOT_DUE = "NOT_DUE"
    CAPTURED = "CAPTURED"
    SKIPPED = "SKIPPED"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"


class ProspectiveValidity(StrEnum):
    VALID = "VALID"
    INVALID = "INVALID"


@dataclass(frozen=True)
class StageSchedulePolicy:
    """Central, versioned stage timing policy.

    The offsets are intentionally conservative.  ``safety_buffer`` is always
    enforced, so a late cron invocation cannot create a post-kickoff snapshot.
    """

    version: str = STAGE_SCHEDULER_POLICY_VERSION
    early_offset: timedelta = timedelta(hours=48)
    pre_xi_offset: timedelta = timedelta(hours=2)
    confirmed_xi_earliest: timedelta = timedelta(hours=2)
    final_offset: timedelta = timedelta(minutes=30)
    safety_buffer: timedelta = timedelta(minutes=10)

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError("stage policy version must be non-empty")
        for name in ("early_offset", "pre_xi_offset", "confirmed_xi_earliest", "final_offset"):
            if getattr(self, name) <= timedelta(0):
                raise ValueError(f"{name} must be positive")
        if self.safety_buffer <= timedelta(0):
            raise ValueError("safety_buffer must be positive")
        if self.final_offset <= self.safety_buffer:
            raise ValueError("final offset must leave a positive pre-kickoff window")

    def offsets(self) -> dict[PredictionStage, timedelta]:
        return {
            PredictionStage.EARLY: self.early_offset,
            PredictionStage.PRE_XI: self.pre_xi_offset,
            PredictionStage.CONFIRMED_XI: self.confirmed_xi_earliest,
            PredictionStage.FINAL_PRE_KICKOFF: self.final_offset,
        }

    def window(self, stage: PredictionStage, kickoff: datetime) -> tuple[datetime, datetime]:
        kickoff = _aware(kickoff)
        return kickoff - self.offsets()[stage], kickoff - self.safety_buffer

    def due(
        self,
        stage: PredictionStage,
        kickoff: datetime,
        now: datetime,
        *,
        confirmed_xi_evidence: bool = False,
    ) -> bool:
        now = _aware(now)
        start, end = self.window(stage, kickoff)
        if not start <= now < end:
            return False
        if stage is PredictionStage.CONFIRMED_XI and not confirmed_xi_evidence:
            return False
        return True

    def serializable(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "early_hours": self.early_offset.total_seconds() / 3600,
            "pre_xi_hours": self.pre_xi_offset.total_seconds() / 3600,
            "confirmed_xi_earliest_hours": self.confirmed_xi_earliest.total_seconds() / 3600,
            "final_minutes": self.final_offset.total_seconds() / 60,
            "safety_buffer_minutes": self.safety_buffer.total_seconds() / 60,
        }


@dataclass(frozen=True)
class StagePlan:
    fixture_id: UUID
    stage: PredictionStage
    kickoff: datetime
    due_at: datetime
    safety_cutoff: datetime
    status: ShadowStatus
    reason: str


@dataclass(frozen=True)
class CaptureOutcome:
    plan: StagePlan
    status: ShadowStatus
    reason: str
    funnel_step: str
    snapshot_ids: tuple[UUID, ...] = ()
    diagnostics: dict[str, Any] | None = None


@dataclass(frozen=True)
class MarketFreezeSelection:
    snapshot_ids: tuple[UUID, ...]
    diagnostics: dict[str, Any]


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(UTC)


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)


def _hash(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def plan_fixture(
    fixture_id: UUID,
    kickoff: datetime,
    now: datetime,
    *,
    policy: StageSchedulePolicy = StageSchedulePolicy(),
    confirmed_xi_evidence: bool = False,
) -> tuple[StagePlan, ...]:
    """Return all four stages in deterministic order, including absent stages."""

    kickoff = _aware(kickoff)
    now = _aware(now)
    plans: list[StagePlan] = []
    for stage in PredictionStage:
        due_at, safety_cutoff = policy.window(stage, kickoff)
        if now >= kickoff:
            status, reason = ShadowStatus.SKIPPED, "KICKOFF_PASSED"
        elif stage is PredictionStage.CONFIRMED_XI and not confirmed_xi_evidence:
            status, reason = ShadowStatus.NOT_DUE, "CONFIRMED_XI_EVIDENCE_ABSENT"
        elif now < due_at:
            status, reason = ShadowStatus.NOT_DUE, "STAGE_WINDOW_NOT_OPEN"
        elif now >= safety_cutoff:
            status, reason = ShadowStatus.SKIPPED, "SAFETY_CUTOFF_REACHED"
        else:
            status, reason = ShadowStatus.DUE, "STAGE_WINDOW_OPEN"
        plans.append(StagePlan(fixture_id, stage, kickoff, due_at, safety_cutoff, status, reason))
    return tuple(plans)


def validate_prospective_prediction(
    *,
    prediction_timestamp: datetime,
    kickoff: datetime,
    evidence_observed_at: Sequence[datetime] = (),
    feature_cutoff: datetime | None = None,
) -> tuple[ProspectiveValidity, str | None]:
    """Reject post-kickoff or future-evidence predictions without dropping them."""

    prediction_timestamp = _aware(prediction_timestamp)
    kickoff = _aware(kickoff)
    if prediction_timestamp >= kickoff:
        return ProspectiveValidity.INVALID, "PREDICTION_AT_OR_AFTER_KICKOFF"
    if feature_cutoff is not None and _aware(feature_cutoff) > prediction_timestamp:
        return ProspectiveValidity.INVALID, "FEATURE_CUTOFF_AFTER_PREDICTION"
    for observed_at in evidence_observed_at:
        if _aware(observed_at) > prediction_timestamp:
            return ProspectiveValidity.INVALID, "POST_PREDICTION_EVIDENCE_CONTAMINATION"
    return ProspectiveValidity.VALID, None


@dataclass(frozen=True)
class CostPreflight:
    provider: str
    operation: str
    request_count: int
    quota_units: float
    known_remaining: float | None
    reserve: float
    expected_cost_gbp: float
    status: str
    reason: str


def cost_preflight(
    *,
    provider: str,
    operation: str,
    request_count: int,
    quota_units: float,
    known_remaining: float | None,
    reserve: float,
    expected_cost_gbp: float = 0.0,
) -> CostPreflight:
    if min(request_count, quota_units, reserve, expected_cost_gbp) < 0:
        raise ValueError("cost preflight values cannot be negative")
    if expected_cost_gbp > 0:
        return CostPreflight(
            provider,
            operation,
            request_count,
            quota_units,
            known_remaining,
            reserve,
            expected_cost_gbp,
            "BLOCKED",
            "POSITIVE_MONETARY_COST",
        )
    if known_remaining is not None and known_remaining - quota_units < reserve:
        return CostPreflight(
            provider,
            operation,
            request_count,
            quota_units,
            known_remaining,
            reserve,
            expected_cost_gbp,
            "BLOCKED",
            "QUOTA_RESERVE_WOULD_BE_BREACHED",
        )
    return CostPreflight(
        provider,
        operation,
        request_count,
        quota_units,
        known_remaining,
        reserve,
        expected_cost_gbp,
        "ALLOWED",
        "FREE_ONLY_WITHIN_RESERVE",
    )


def _clip(value: float) -> float:
    return min(1 - METRIC_EPSILON, max(METRIC_EPSILON, value))


@dataclass(frozen=True)
class ProspectivePrediction:
    fixture_id: UUID
    stage: PredictionStage
    model_artifact_id: UUID
    registry_role: str
    data_class: str
    created_at: datetime
    prediction_timestamp: datetime
    kickoff: datetime
    one_x_two: tuple[float, float, float]
    btts_yes: float
    over_2_5_yes: float
    scoreline_probability: float | None = None
    market: dict[str, Any] | None = None
    decision: dict[str, Any] | None = None


@dataclass(frozen=True)
class ProspectiveOutcome:
    home_goals: int
    away_goals: int

    @property
    def outcome(self) -> ActualOutcome:
        if self.home_goals > self.away_goals:
            return ActualOutcome.HOME
        if self.home_goals < self.away_goals:
            return ActualOutcome.AWAY
        return ActualOutcome.DRAW

    @property
    def btts(self) -> bool:
        return self.home_goals > 0 and self.away_goals > 0

    @property
    def over_2_5(self) -> bool:
        return self.home_goals + self.away_goals >= 3


def score_prospective_prediction(
    prediction: ProspectivePrediction, outcome: ProspectiveOutcome
) -> dict[str, Any]:
    """Use the existing M6 definitions; no competing metric formulas are added."""

    one_x_two = prediction.one_x_two
    actual = outcome.outcome
    one_x_two_log_loss = multiclass_log_loss([one_x_two], [actual])
    one_x_two_brier = multiclass_brier([one_x_two], [actual])
    one_x_two_rps = ranked_probability_score([one_x_two], [actual])
    btts_log = binary_log_loss([prediction.btts_yes], [outcome.btts])
    btts_brier_value = binary_brier([prediction.btts_yes], [outcome.btts])
    over_log = binary_log_loss([prediction.over_2_5_yes], [outcome.over_2_5])
    over_brier_value = binary_brier([prediction.over_2_5_yes], [outcome.over_2_5])
    result: dict[str, Any] = {
        "sample_count": 1,
        "ONE_X_TWO": {
            "log_loss": one_x_two_log_loss,
            "brier": one_x_two_brier,
            "rps": one_x_two_rps,
        },
        "BTTS": {"log_loss": btts_log, "brier": btts_brier_value},
        "OVER_2_5": {"log_loss": over_log, "brier": over_brier_value},
        "scoreline_nll": None,
    }
    if prediction.scoreline_probability is not None:
        result["scoreline_nll"] = -__import__("math").log(_clip(prediction.scoreline_probability))
    return result


def calibration_summary(
    predictions: Sequence[ProspectivePrediction],
    outcomes: Sequence[ProspectiveOutcome],
    *,
    minimum_samples: int = 200,
) -> dict[str, Any]:
    if len(predictions) != len(outcomes):
        raise ValueError("predictions and outcomes must have equal length")
    if not predictions:
        return {"state": "NO_SAMPLES", "sample_count": 0, "ece": None, "bins": []}
    one_x_two = [item.one_x_two for item in predictions]
    actual_1x2 = [item.outcome for item in outcomes]
    btts = reliability_diagnostics(
        [item.btts_yes for item in predictions], [item.btts for item in outcomes]
    )
    over = reliability_diagnostics(
        [item.over_2_5_yes for item in predictions], [item.over_2_5 for item in outcomes]
    )
    multi = multiclass_reliability_diagnostics(one_x_two, actual_1x2)

    def serial(diag: Any) -> dict[str, Any]:
        return {
            "ece": diag.expected_calibration_error,
            "bins": [item.__dict__ for item in diag.bins],
        }

    state = "SUFFICIENT" if len(predictions) >= minimum_samples else "INSUFFICIENT_EVIDENCE"
    return {
        "state": state,
        "sample_count": len(predictions),
        "ONE_X_TWO": serial(multi),
        "BTTS": serial(btts),
        "OVER_2_5": serial(over),
    }


def matched_shadow_comparison(
    predictions: Sequence[ProspectivePrediction],
    outcomes: dict[UUID, ProspectiveOutcome],
    *,
    minimum_matches: int | None = None,
) -> dict[str, Any]:
    """Compare artifacts only on identical fixture/stage/data-class/cutoff cohorts."""

    groups: dict[tuple[UUID, PredictionStage, str, datetime], list[ProspectivePrediction]] = {}
    for prediction in predictions:
        groups.setdefault(
            (
                prediction.fixture_id,
                prediction.stage,
                prediction.data_class,
                prediction.prediction_timestamp,
            ),
            [],
        ).append(prediction)
    artifact_ids = sorted({str(item.model_artifact_id) for item in predictions})
    if len(artifact_ids) < 2:
        return {
            "state": "INSUFFICIENT_MATCHED_EVIDENCE",
            "matched_fixture_count": 0,
            "artifacts": artifact_ids,
        }
    matched = [
        values
        for values in groups.values()
        if len({str(value.model_artifact_id) for value in values}) >= 2
    ]
    by_artifact: dict[str, list[ProspectivePrediction]] = {
        artifact: [] for artifact in artifact_ids
    }
    for group in matched:
        for item in group:
            by_artifact[str(item.model_artifact_id)].append(item)
    count = len(matched)
    metrics: dict[str, Any] = {}
    for artifact, values in by_artifact.items():
        if not values:
            continue
        rows = [score_prospective_prediction(value, outcomes[value.fixture_id]) for value in values]
        metrics[artifact] = {
            "matched_fixture_count": len(values),
            "ONE_X_TWO_log_loss": sum(row["ONE_X_TWO"]["log_loss"] for row in rows) / len(rows),
            "ONE_X_TWO_brier": sum(row["ONE_X_TWO"]["brier"] for row in rows) / len(rows),
            "ONE_X_TWO_rps": sum(row["ONE_X_TWO"]["rps"] for row in rows) / len(rows),
            "BTTS_log_loss": sum(row["BTTS"]["log_loss"] for row in rows) / len(rows),
            "BTTS_brier": sum(row["BTTS"]["brier"] for row in rows) / len(rows),
            "OVER_2_5_log_loss": sum(row["OVER_2_5"]["log_loss"] for row in rows) / len(rows),
            "OVER_2_5_brier": sum(row["OVER_2_5"]["brier"] for row in rows) / len(rows),
            "scoreline_nll": (
                sum(row["scoreline_nll"] for row in rows if row["scoreline_nll"] is not None)
                / sum(row["scoreline_nll"] is not None for row in rows)
                if any(row["scoreline_nll"] is not None for row in rows)
                else None
            ),
        }
    return {
        "state": (
            "SUFFICIENT"
            if minimum_matches is not None and count >= minimum_matches
            else "INSUFFICIENT_MATCHED_EVIDENCE"
        ),
        "matched_fixture_count": count,
        "stage_match": True,
        "data_class_match": True,
        "cutoff_match": True,
        "artifacts": metrics,
    }


def stage_delta(previous: ProspectivePrediction, current: ProspectivePrediction) -> dict[str, Any]:
    compatible = (
        previous.fixture_id == current.fixture_id
        and previous.model_artifact_id == current.model_artifact_id
        and previous.data_class == current.data_class
    )
    if not compatible:
        return {
            "comparable": False,
            "incompatibility_reason": "FIXTURE_MODEL_OR_DATA_CLASS_MISMATCH",
        }
    return {
        "comparable": True,
        "incompatibility_reason": None,
        "fixture_id": str(current.fixture_id),
        "from_stage": previous.stage.value,
        "to_stage": current.stage.value,
        "delta_p_home": current.one_x_two[0] - previous.one_x_two[0],
        "delta_p_draw": current.one_x_two[1] - previous.one_x_two[1],
        "delta_p_away": current.one_x_two[2] - previous.one_x_two[2],
        "delta_p_btts": current.btts_yes - previous.btts_yes,
        "delta_p_ou25": current.over_2_5_yes - previous.over_2_5_yes,
        "decision_state_change": (previous.decision or {}).get("state")
        != (current.decision or {}).get("state"),
        "decision_from": (previous.decision or {}).get("state"),
        "decision_to": (current.decision or {}).get("state"),
    }


class ShadowService:
    """Small persistence boundary; acquisition remains outside this service."""

    def __init__(self, connection: psycopg.Connection[Any]):
        self.connection = connection

    @staticmethod
    def _product_feq(feq_inputs: dict[str, Any]) -> float | None:
        """Aggregate the M4 basic-route evidence without calling it confidence."""

        weights = {"history": 0.14, "team_process": 0.16, "schedule": 0.08}
        values: dict[str, float] = {}
        for dimension in weights:
            sides = [
                feq_inputs.get(side, {}).get(dimension, {}).get("value")
                for side in ("home", "away")
            ]
            numeric = [float(value) for value in sides if isinstance(value, (int, float))]
            if numeric:
                values[dimension] = math.fsum(numeric) / len(numeric)
        if not values:
            return None
        denominator = math.fsum(weights[key] for key in values)
        return round(math.fsum(weights[key] * values[key] for key in values) / denominator, 6)

    def materialize_product_evidence(
        self,
        *,
        as_of: datetime,
        model_artifact_id: UUID | None = None,
        horizon_days: int = 7,
        fixture_limit: int | None = None,
        exclude_decided_on: date | None = None,
    ) -> dict[str, Any]:
        """Persist zero-acquisition SHADOW evidence for every covered upcoming fixture.

        Fixture presence is independent from forecast and market availability.  A
        fixture without either analytical layer still receives explicit Shadow
        decision evidence rather than disappearing from the product read model.
        """

        now = _aware(as_of)
        if not 1 <= horizon_days <= 7:
            raise ValueError("product evidence horizon must be between one and seven days")
        if fixture_limit is not None and not 1 <= fixture_limit <= 16:
            raise ValueError("product evidence fixture limit must be between one and sixteen")
        bounded_limit = fixture_limit + 1 if fixture_limit is not None else None
        decision_filter = ""
        limit_clause = ""
        parameters: list[Any] = [now, now, horizon_days]
        if exclude_decided_on is not None:
            decision_filter = """
                     AND NOT EXISTS (
                       SELECT 1 FROM decision_snapshots AS prior
                       WHERE prior.fixture_id = fixture.id AND prior.mode = 'SHADOW'
                         AND (prior.decided_at AT TIME ZONE 'UTC')::date = %s
                         AND NOT EXISTS (
                           SELECT 1 FROM market_snapshots AS newer_market
                           WHERE newer_market.fixture_id = fixture.id
                             AND newer_market.created_at > prior.decided_at
                         )
                         AND NOT EXISTS (
                           SELECT 1 FROM prediction_snapshots AS newer_prediction
                           WHERE newer_prediction.fixture_id = fixture.id
                             AND newer_prediction.created_at > prior.decided_at
                         )
                     )"""
            parameters.append(exclude_decided_on)
        parameters.extend((now, now, now, now, model_artifact_id, model_artifact_id))
        if bounded_limit is not None:
            limit_clause = " LIMIT %s"
            parameters.append(bounded_limit)
        prediction_rows = self.connection.execute(
            f"""WITH upcoming AS (
                   SELECT fixture.id, fixture.kickoff_at
                   FROM fixtures AS fixture
                   JOIN competition_seasons AS season
                     ON season.id = fixture.competition_season_id
                   JOIN competitions AS competition ON competition.id = season.competition_id
                   WHERE fixture.fixture_status IN ('SCHEDULED', 'POSTPONED')
                     AND fixture.kickoff_at > %s
                     AND fixture.kickoff_at <= %s + %s * INTERVAL '1 day'
                     AND competition.coverage_status IN ('ACTIVE', 'SPECIAL_CASE')
                     AND competition.competition_type = 'DOMESTIC_LEAGUE'
                     {decision_filter}
               )
               SELECT upcoming.id, upcoming.kickoff_at, prediction.id,
                      EXISTS (SELECT 1 FROM market_snapshots market
                              WHERE market.fixture_id=upcoming.id
                                AND (market.provider_updated_at IS NULL
                                     OR market.provider_updated_at<=%s)
                                AND market.observed_at<=%s AND market.retrieved_at<=%s
                                AND market.created_at<=%s) AS has_market
               FROM upcoming
               LEFT JOIN LATERAL (
                 SELECT value.id
                 FROM prediction_snapshots AS value
                 JOIN model_artifacts AS artifact ON artifact.id = value.model_artifact_id
                 WHERE value.fixture_id = upcoming.id
                   AND value.registry_role = 'CHALLENGER'
                   AND (%s::uuid IS NULL OR value.model_artifact_id = %s::uuid)
                 ORDER BY CASE WHEN artifact.fitting_configuration->>'route_kind' =
                                    'DIXON_COLES_TEAM_SPECIFIC_STRICT' THEN 1 ELSE 0 END DESC,
                          value.prediction_timestamp DESC, value.created_at DESC, value.id DESC
                 LIMIT 1
               ) AS prediction ON TRUE
               LEFT JOIN LATERAL (
                 SELECT decided_at FROM decision_snapshots prior
                 WHERE prior.fixture_id=upcoming.id AND prior.mode='SHADOW'
                 ORDER BY decided_at DESC,id DESC LIMIT 1
               ) prior ON TRUE
               ORDER BY CASE
                 WHEN EXISTS (SELECT 1 FROM prediction_snapshots newer
                              WHERE newer.fixture_id=upcoming.id
                                AND newer.created_at>prior.decided_at)
                   OR EXISTS (SELECT 1 FROM market_snapshots newer
                              WHERE newer.fixture_id=upcoming.id
                                AND newer.created_at>prior.decided_at) THEN 0
                 WHEN prior.decided_at IS NULL THEN 1 ELSE 2 END,
                 upcoming.kickoff_at, upcoming.id{limit_clause}""",
            tuple(parameters),
        ).fetchall()
        continuation_required = fixture_limit is not None and len(prediction_rows) > fixture_limit
        if fixture_limit is not None:
            prediction_rows = prediction_rows[:fixture_limit]
        if fixture_limit is not None and not prediction_rows:
            return {
                "status": "NO_ELIGIBLE_FIXTURES",
                "eligible_fixtures": 0,
                "fixtures_attempted": 0,
                "decisions_evaluated": 0,
                "snapshots_inserted": 0,
                "snapshot_noops": 0,
                "component_aware_inserts": 0,
                "continuation_required": False,
                "provider_calls": 0,
                "network_calls": 0,
                "ai_calls": 0,
                "external_cost_gbp": 0.0,
            }
        registry = RegistryService(self.connection)
        market_service = MarketService(self.connection)
        decision_service = DecisionService(self.connection)
        decisions = []
        comparison_count = 0
        compared_fixtures: set[UUID] = set()
        forecast_count = 0
        for fixture_id, kickoff, prediction_id, has_market in prediction_rows:
            prediction = (
                registry.get_prediction_snapshot(prediction_id)
                if prediction_id is not None
                else None
            )
            if prediction is not None:
                forecast_count += 1
            feq = self._product_feq(prediction.feq_snapshot) if prediction is not None else None
            # Decisions use quotes known at decision time. Forecast features remain
            # frozen at prediction_timestamp; a later quote is independent evidence.
            market_cutoff = now
            snapshots = (
                market_service.latest_snapshots_for_fixture(fixture_id, available_by=market_cutoff)
                if has_market
                else ()
            )
            if not snapshots:
                unavailable_baq = assess_baq(
                    evidence_state=WilliamHillEvidenceState.UNAVAILABLE,
                    freshness_state=FreshnessState.UNKNOWN,
                    completion_state=CompletionState.INCOMPLETE,
                    identity_valid=False,
                    consistency_state=EvidenceQualityState.INCOMPLETE,
                    timestamp_integrity=True,
                    overround_valid=False,
                )
                for outcome in expected_outcomes(Market.MATCH_RESULT_1X2):
                    model_probability = None
                    if prediction is not None:
                        probabilities = (
                            prediction.calibrated_probabilities or prediction.raw_probabilities
                        )
                        model_probability = probabilities.get("ONE_X_TWO", {}).get(
                            outcome.value.lower()
                        )
                    decisions.append(
                        evaluate_candidate(
                            CandidateEvidence(
                                fixture_id=fixture_id,
                                kickoff_at=kickoff,
                                market=Market.MATCH_RESULT_1X2,
                                outcome=outcome,
                                prediction_snapshot_id=prediction.id if prediction else None,
                                market_intelligence_snapshot_id=None,
                                model_probability=model_probability,
                                market_fair_probability=None,
                                offered_odds=None,
                                edge=None,
                                expected_value=None,
                                feq=feq,
                                baq=unavailable_baq,
                                prediction_stage=(
                                    prediction.prediction_stage if prediction else None
                                ),
                                calibrated=bool(
                                    prediction and prediction.calibrated_probabilities is not None
                                ),
                                production_champion_available=False,
                            ),
                            mode=RunMode.SHADOW,
                            as_of=now,
                        )
                    )
                continue
            for stored_snapshot in snapshots:
                current_freshness = FreshnessPolicy().classify(
                    as_of=now,
                    kickoff_at=kickoff,
                    provider_updated_at=stored_snapshot.provider_updated_at,
                    retrieved_at=stored_snapshot.retrieved_at,
                )
                market_snapshot = replace(stored_snapshot, freshness_state=current_freshness)
                for outcome in expected_outcomes(market_snapshot.market):
                    intelligence = None
                    if prediction is not None:
                        intelligence = build_market_intelligence(
                            market_snapshot=market_snapshot,
                            outcome=outcome,
                            scope=ComparisonScope.SHADOW,
                            created_at=now,
                            prediction=prediction,
                            allow_raw_fallback=True,
                            consistency_state=market_snapshot.evidence_quality_state,
                        )
                        intelligence = market_service.persist_intelligence(intelligence)
                        comparison_count += 1
                        compared_fixtures.add(fixture_id)
                    baq = assess_baq(
                        evidence_state=market_snapshot.evidence_state,
                        freshness_state=market_snapshot.freshness_state,
                        completion_state=market_snapshot.completion_state,
                        identity_valid=True,
                        consistency_state=market_snapshot.evidence_quality_state,
                        timestamp_integrity=(
                            market_snapshot.observed_at <= market_cutoff
                            and market_snapshot.retrieved_at <= market_cutoff
                            and (
                                market_snapshot.provider_updated_at is None
                                or market_snapshot.provider_updated_at <= market_cutoff
                            )
                            and (prediction is None or prediction.prediction_timestamp < kickoff)
                        ),
                        overround_valid=market_snapshot.overround_state.value == "NORMAL",
                    )
                    available = bool(
                        intelligence and intelligence.comparison_state is ComparisonState.AVAILABLE
                    )
                    decisions.append(
                        evaluate_candidate(
                            CandidateEvidence(
                                fixture_id=fixture_id,
                                kickoff_at=kickoff,
                                market=market_snapshot.market,
                                outcome=outcome,
                                prediction_snapshot_id=(prediction.id if prediction else None),
                                market_intelligence_snapshot_id=(
                                    intelligence.id if available and intelligence else None
                                ),
                                model_probability=(
                                    intelligence.model_probability if intelligence else None
                                ),
                                market_fair_probability=(
                                    intelligence.market_fair_probability if intelligence else None
                                ),
                                offered_odds=(
                                    intelligence.offered_decimal_odds if intelligence else None
                                ),
                                edge=intelligence.edge if intelligence else None,
                                expected_value=(
                                    intelligence.expected_value if intelligence else None
                                ),
                                feq=feq,
                                baq=baq,
                                prediction_stage=(
                                    prediction.prediction_stage if prediction else None
                                ),
                                calibrated=bool(
                                    prediction and prediction.calibrated_probabilities is not None
                                ),
                                production_champion_available=False,
                            ),
                            mode=RunMode.SHADOW,
                            as_of=now,
                        )
                    )
        run = DailyDecisionRun.create(
            report_date=now.date(),
            as_of=now,
            mode=RunMode.SHADOW,
            pool_mode=PoolMode.AUTOMATIC,
            s0_count=len(prediction_rows),
            s1_retained_count=len(prediction_rows),
            s2_candidate_count=0,
            candidate_count=len(decisions),
            actionable_count=0,
            primary_count=0,
            production_status="NON_PRODUCTION",
        )
        _, run_inserted = decision_service.persist_run_with_status(run)
        if fixture_limit is not None:
            snapshots_inserted = decision_service.persist_decisions_with_status(run.id, decisions)
        else:
            snapshots_inserted = 0
            for decision in decisions:
                _, inserted = decision_service.persist_decision_with_status(run.id, decision)
                snapshots_inserted += int(inserted)
        return {
            "status": "SHADOW_PRODUCT_EVIDENCE_READY",
            "fixture_universe": len(prediction_rows),
            "forecast_fixtures": forecast_count,
            "comparison_fixtures": len(compared_fixtures),
            "comparisons": comparison_count,
            "decisions": len(decisions),
            "eligible_fixtures": len(prediction_rows),
            "fixtures_attempted": len(prediction_rows),
            "decisions_evaluated": len(decisions),
            "snapshots_inserted": snapshots_inserted,
            "snapshot_noops": len(decisions) - snapshots_inserted,
            "component_aware_inserts": snapshots_inserted,
            "daily_run_inserted": run_inserted,
            "continuation_required": continuation_required,
            "model_artifact_id": str(model_artifact_id) if model_artifact_id else None,
            "decision_states": dict(
                sorted(Counter(item.state.value for item in decisions).items())
            ),
            "provider_calls": 0,
            "network_calls": 0,
            "ai_calls": 0,
            "external_cost_gbp": 0.0,
        }

    def due_fixtures(
        self, now: datetime, policy: StageSchedulePolicy = StageSchedulePolicy()
    ) -> tuple[StagePlan, ...]:
        now = _aware(now)
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT fixture.id AS fixture_id, fixture.kickoff_at,
                       EXISTS (
                           SELECT 1 FROM expected_xi_snapshots AS xi
                           WHERE xi.fixture_id = fixture.id
                             AND xi.confirmation_state = 'CONFIRMED'
                             AND xi.evidence_observed_at <= %s
                       ) AS confirmed_xi_evidence,
                       ARRAY(
                           SELECT observation.stage
                           FROM prospective_observations AS observation
                           WHERE observation.fixture_id = fixture.id
                             AND observation.prospective_valid
                       ) AS captured_stages
                FROM fixtures AS fixture
                WHERE fixture_status IN ('SCHEDULED', 'POSTPONED') AND kickoff_at > %s
                ORDER BY kickoff_at, id
                """,
                (now, now),
            )
            rows = cursor.fetchall()
        result: list[StagePlan] = []
        for row in rows:
            for plan in plan_fixture(
                row["fixture_id"],
                row["kickoff_at"],
                now,
                policy=policy,
                confirmed_xi_evidence=bool(row["confirmed_xi_evidence"]),
            ):
                if (
                    plan.status is ShadowStatus.DUE
                    and plan.stage.value not in row["captured_stages"]
                ):
                    result.append(plan)
        return tuple(result)

    def select_market_freeze(
        self,
        *,
        fixture_id: UUID,
        cutoff: datetime,
        kickoff: datetime,
    ) -> MarketFreezeSelection:
        """Select immutable, reconciled WH snapshots known at the exact cutoff.

        This is deliberately persistence-only. It never invokes an adapter,
        cache acquisition, or provider request.
        """

        frozen_at = _aware(cutoff)
        kickoff_at = _aware(kickoff)
        markets = (
            Market.MATCH_RESULT_1X2,
            Market.BTTS,
            Market.TOTAL_GOALS_2_5,
        )
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """SELECT * FROM market_snapshots
                   WHERE fixture_id = %s AND bookmaker = 'WILLIAM_HILL'
                     AND market = ANY(%s)
                   ORDER BY market, source_provider,
                            COALESCE(provider_updated_at,retrieved_at) DESC,
                            observed_at DESC, retrieved_at DESC, created_at DESC, id DESC""",
                (fixture_id, [market.value for market in markets]),
            )
            rows = cursor.fetchall()
        by_market: dict[str, list[dict[str, Any]]] = {market.value: [] for market in markets}
        for row in rows:
            by_market[row["market"]].append(row)

        selected: list[UUID] = []
        details: dict[str, dict[str, Any]] = {}
        reasons: list[str] = []
        freshness_policy = FreshnessPolicy()
        for market in markets:
            candidates = by_market[market.value]
            temporal = [
                row
                for row in candidates
                if row["observed_at"] <= frozen_at
                and row["retrieved_at"] <= frozen_at
                and row["created_at"] <= frozen_at
                and (row["provider_updated_at"] is None or row["provider_updated_at"] <= frozen_at)
            ]
            if not temporal:
                reason = "MARKET_AFTER_CUTOFF" if candidates else "MARKET_NOT_AVAILABLE"
                reasons.append(reason)
                details[market.value] = {
                    "state": "UNAVAILABLE",
                    "reason": reason,
                    "candidate_snapshot_id": str(candidates[0]["id"]) if candidates else None,
                }
                continue
            latest_by_provider: dict[str, dict[str, Any]] = {}
            for row in temporal:
                latest_by_provider.setdefault(str(row["source_provider"]), row)
            candidate_rows = list(latest_by_provider.values())
            candidate_snapshots = tuple(
                MarketService(self.connection).get_market_snapshot(row["id"])
                for row in candidate_rows
            )
            consistency = compare_provider_snapshots(candidate_snapshots)
            candidate = next(
                (row for row in candidate_rows if row["id"] == consistency.selected_snapshot_id),
                candidate_rows[0],
            )
            freshness = freshness_policy.classify(
                as_of=frozen_at,
                kickoff_at=kickoff_at,
                provider_updated_at=candidate["provider_updated_at"],
                retrieved_at=candidate["retrieved_at"],
            )
            reason = None
            if consistency.state is EvidenceQualityState.CONFLICTED:
                reason = "MARKET_CONFLICTED"
            elif (
                candidate["completion_state"] != "COMPLETE"
                or candidate["evidence_state"] != "WH_CONFIRMED"
                or candidate["evidence_quality_state"] == "INCOMPLETE"
                or candidate["overround_state"] != "NORMAL"
            ):
                reason = "MARKET_SCOPE_INCOMPATIBLE"
            elif consistency.state not in {
                EvidenceQualityState.SINGLE_SOURCE,
                EvidenceQualityState.CONSISTENT,
            }:
                reason = "MARKET_SCOPE_INCOMPATIBLE"
            elif freshness not in {FreshnessState.FRESH, FreshnessState.AGING}:
                reason = "MARKET_STALE_POLICY_REJECTED"
            if reason:
                reasons.append(reason)
                details[market.value] = {
                    "state": "UNAVAILABLE",
                    "reason": reason,
                    "candidate_snapshot_id": str(candidate["id"]),
                    "observed_at": candidate["observed_at"].isoformat(),
                    "retrieved_at": candidate["retrieved_at"].isoformat(),
                    "freshness_at_cutoff": freshness.value,
                }
                continue
            selected.append(candidate["id"])
            details[market.value] = {
                "state": "FROZEN",
                "snapshot_id": str(candidate["id"]),
                "provider": candidate["source_provider"],
                "observed_at": candidate["observed_at"].isoformat(),
                "retrieved_at": candidate["retrieved_at"].isoformat(),
                "freshness_at_cutoff": freshness.value,
            }

        if len(selected) == len(markets):
            state = "FROZEN"
            overall_reason = None
        elif selected:
            state = "PARTIAL"
            overall_reason = "PARTIAL_MARKET_COVERAGE"
        else:
            state = "UNAVAILABLE"
            priority = (
                "MARKET_CONFLICTED",
                "MARKET_AFTER_CUTOFF",
                "MARKET_STALE_POLICY_REJECTED",
                "MARKET_SCOPE_INCOMPATIBLE",
                "MARKET_NOT_AVAILABLE",
            )
            overall_reason = next(reason for reason in priority if reason in reasons)
        diagnostics: dict[str, Any] = {
            "state": state,
            "policy_version": MARKET_FREEZE_POLICY_VERSION,
            "fixture_id": str(fixture_id),
            "cutoff": frozen_at.isoformat(),
            "snapshot_ids": [str(value) for value in selected],
            "markets": details,
            "provider_calls": 0,
        }
        if overall_reason:
            diagnostics["reason"] = overall_reason
        return MarketFreezeSelection(tuple(selected), diagnostics)

    def capture_plan(
        self,
        plan: StagePlan,
        *,
        now: datetime | None = None,
        code_commit: str | None = None,
    ) -> tuple[UUID, ...]:
        outcome = self.capture_plan_with_diagnostics(plan, now=now, code_commit=code_commit)
        if outcome.status is ShadowStatus.FAILED or outcome.reason == "STAGE_WINDOW_CLOSED":
            raise ValueError(outcome.reason)
        return outcome.snapshot_ids

    def capture_plan_with_diagnostics(
        self,
        plan: StagePlan,
        *,
        now: datetime | None = None,
        code_commit: str | None = None,
    ) -> CaptureOutcome:
        """Capture or return the exact terminal funnel reason without hiding evidence gaps."""

        capture_at = _aware(now or datetime.now(UTC))
        if plan.status is not ShadowStatus.DUE:
            return CaptureOutcome(
                plan, ShadowStatus.SKIPPED, plan.reason, "SCHEDULER_WINDOW", diagnostics={}
            )
        if capture_at >= plan.safety_cutoff or capture_at >= plan.kickoff:
            return CaptureOutcome(
                plan,
                ShadowStatus.SKIPPED,
                "STAGE_WINDOW_CLOSED",
                "PROSPECTIVE_SAFETY",
                diagnostics={"capture_at": capture_at.isoformat()},
            )
        try:
            snapshots = self._capture_plan_snapshots(plan, now=capture_at, code_commit=code_commit)
        except (ValueError, psycopg.Error) as error:
            message = str(error)
            scope_reason, scope_detail = self._artifact_scope_diagnostic(plan, capture_at)
            reason = scope_reason or "PREDICTION_CAPTURE_FAILED"
            return CaptureOutcome(
                plan,
                (ShadowStatus.SKIPPED if scope_reason is not None else ShadowStatus.FAILED),
                reason,
                ("ARTIFACT_COMPATIBILITY" if scope_reason is not None else "PREDICTION"),
                diagnostics={"detail": message, **scope_detail},
            )
        if snapshots:
            freeze_rows = self.connection.execute(
                """SELECT market_snapshot_ids, market_freeze_diagnostics
                   FROM prospective_observations
                   WHERE prediction_snapshot_id = ANY(%s)
                   ORDER BY prediction_snapshot_id""",
                (list(snapshots),),
            ).fetchall()
            return CaptureOutcome(
                plan,
                ShadowStatus.CAPTURED,
                "PROSPECTIVE_OBSERVATION_CAPTURED",
                "PROSPECTIVE_OBSERVATION",
                snapshots,
                {
                    "prediction_count": len(snapshots),
                    "market_snapshot_ids": freeze_rows[0][0] if freeze_rows else [],
                    "market_freeze": freeze_rows[0][1] if freeze_rows else {},
                    "market_reference_parity": len(
                        {json.dumps(row[0], sort_keys=True) for row in freeze_rows}
                    )
                    <= 1,
                },
            )
        row = self.connection.execute(
            """SELECT data_class, missingness_metadata, feq_inputs
               FROM feature_snapshots
               WHERE fixture_id = %s AND prediction_timestamp = %s AND prediction_stage = %s
               ORDER BY created_at DESC LIMIT 1""",
            (plan.fixture_id, capture_at, plan.stage.value),
        ).fetchone()
        data_class = str(row[0]) if row else None
        artifact_classes = [
            str(item[0])
            for item in self.connection.execute(
                """SELECT DISTINCT data_class FROM model_artifacts
                   WHERE prediction_stage = %s
                     AND status IN ('SHADOW_ELIGIBLE','PRODUCTION_ELIGIBLE')
                   ORDER BY data_class""",
                (plan.stage.value,),
            ).fetchall()
        ]
        diagnostics = {
            "feature_data_class": data_class,
            "artifact_data_classes": artifact_classes,
            "missingness": row[1] if row else {},
            "feq": row[2] if row else {},
        }
        reason = (
            "ARTIFACT_DATA_CLASS_INCOMPATIBLE"
            if artifact_classes and data_class not in artifact_classes
            else "NO_COMPATIBLE_SHADOW_ARTIFACT"
        )
        funnel = (
            "HISTORICAL_EVIDENCE" if data_class == "MODEL_DEGRADED" else "ARTIFACT_COMPATIBILITY"
        )
        return CaptureOutcome(plan, ShadowStatus.SKIPPED, reason, funnel, diagnostics=diagnostics)

    def _artifact_scope_diagnostic(
        self, plan: StagePlan, capture_at: datetime
    ) -> tuple[str | None, dict[str, Any]]:
        row = self.connection.execute(
            """SELECT season.competition_id, fixture.home_team_id, fixture.away_team_id,
                      feature.data_class
               FROM fixtures AS fixture
               JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
               LEFT JOIN feature_snapshots AS feature
                 ON feature.fixture_id = fixture.id
                AND feature.prediction_timestamp = %s AND feature.prediction_stage = %s
               WHERE fixture.id = %s
               ORDER BY feature.created_at DESC LIMIT 1""",
            (capture_at, plan.stage.value, plan.fixture_id),
        ).fetchone()
        if row is None or row[3] is None:
            return None, {}
        artifacts = self.connection.execute(
            """SELECT id, fitted_parameters FROM model_artifacts
               WHERE prediction_stage = %s AND data_class = %s
                 AND status IN ('SHADOW_ELIGIBLE','PRODUCTION_ELIGIBLE')
               ORDER BY created_at, id""",
            (plan.stage.value, row[3]),
        ).fetchall()
        for artifact_id, fitted in artifacts:
            intercepts = set((fitted or {}).get("competition_intercepts", {}))
            advantages = set((fitted or {}).get("home_advantages", {}))
            attacks = set((fitted or {}).get("attack", {}))
            defences = set((fitted or {}).get("defence", {}))
            competition_ok = str(row[0]) in intercepts & advantages
            home_ok = str(row[1]) in attacks & defences
            away_ok = str(row[2]) in attacks & defences
            detail = {
                "artifact_id": str(artifact_id),
                "competition_in_scope": competition_ok,
                "home_team_in_scope": home_ok,
                "away_team_in_scope": away_ok,
            }
            if not competition_ok:
                return "ARTIFACT_COMPETITION_UNSEEN", detail
            if not home_ok and not away_ok:
                return "ARTIFACT_BOTH_TEAMS_UNSEEN", detail
            if not home_ok:
                return "ARTIFACT_HOME_TEAM_UNSEEN", detail
            if not away_ok:
                return "ARTIFACT_AWAY_TEAM_UNSEEN", detail
        return None, {}

    def _capture_plan_snapshots(
        self,
        plan: StagePlan,
        *,
        now: datetime | None = None,
        code_commit: str | None = None,
        artifact_ids: Sequence[UUID] | None = None,
    ) -> tuple[UUID, ...]:
        """Create independent immutable predictions for every compatible shadow artifact.

        The method reads only canonical persisted evidence and M7 artifacts.  It
        intentionally does not acquire data; callers must perform any governed
        pre-kickoff enrichment before invoking it.
        """

        now = _aware(now or datetime.now(UTC))
        if plan.status is not ShadowStatus.DUE:
            return ()
        if now >= plan.safety_cutoff or now >= plan.kickoff:
            raise ValueError("STAGE_WINDOW_CLOSED")
        valid, reason = validate_prospective_prediction(
            prediction_timestamp=now,
            kickoff=plan.kickoff,
            feature_cutoff=now,
        )
        if valid is not ProspectiveValidity.VALID:
            raise ValueError(reason or "prospective validity failed")
        feature = FeatureEngine(self.connection).build_snapshot(
            fixture_id=plan.fixture_id,
            prediction_timestamp=now,
            prediction_stage=plan.stage,
        )
        feature = FeatureEngine(self.connection).persist(feature)
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """SELECT fixture.competition_season_id, season.competition_id,
                          fixture.home_team_id, fixture.away_team_id
                   FROM fixtures AS fixture
                   JOIN competition_seasons AS season ON season.id = fixture.competition_season_id
                   WHERE fixture.id = %s""",
                (plan.fixture_id,),
            )
            fixture_row = cursor.fetchone()
            if artifact_ids is None:
                cursor.execute(
                    """SELECT id FROM model_artifacts
                       WHERE prediction_stage = %s
                         AND (data_class = %s OR (
                           data_class = 'MODEL_BASIC' AND %s = 'MODEL_BROAD'
                           AND model_specification_version = 'goal-model-v1.0.0'
                         ))
                         AND status IN ('SHADOW_ELIGIBLE', 'PRODUCTION_ELIGIBLE')
                       ORDER BY created_at, id""",
                    (
                        plan.stage.value,
                        feature.data_class.value,
                        feature.data_class.value,
                    ),
                )
                selected_artifact_ids = [row["id"] for row in cursor.fetchall()]
            else:
                selected_artifact_ids = list(dict.fromkeys(artifact_ids))
        if fixture_row is None:
            raise ValueError("unknown canonical fixture")
        if not selected_artifact_ids:
            return ()
        market_freeze = self.select_market_freeze(
            fixture_id=plan.fixture_id,
            cutoff=now,
            kickoff=plan.kickoff,
        )
        registry = RegistryService(self.connection)
        commit = (
            code_commit
            or subprocess.run(
                ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
            ).stdout.strip()
        )
        created: list[UUID] = []
        for artifact_id in selected_artifact_ids:
            artifact = registry.get_model_artifact(artifact_id)
            if artifact.status not in (
                ArtifactStatus.SHADOW_ELIGIBLE,
                ArtifactStatus.PRODUCTION_ELIGIBLE,
            ):
                continue
            if artifact.prediction_stage is not plan.stage:
                continue
            try:
                result = infer_with_artifact(
                    artifact,
                    feature,
                    competition_id=fixture_row["competition_id"],
                    home_team_id=fixture_row["home_team_id"],
                    away_team_id=fixture_row["away_team_id"],
                )
            except CompatibilityError:
                continue
            calibrators = CalibrationBundle(
                one_x_two=_first_calibrator(registry, artifact.id, CalibrationDomain.ONE_X_TWO),
                btts=_first_calibrator(registry, artifact.id, CalibrationDomain.BTTS),
                over_2_5=_first_calibrator(registry, artifact.id, CalibrationDomain.OVER_2_5),
            )
            application = apply_calibrators(result, artifact, calibrators)
            role = RegistryRole.CHALLENGER
            snapshot = build_prediction_snapshot(
                feature_snapshot_id=_feature_id(self.connection, feature.content_hash),
                feature_snapshot=feature,
                model_artifact=artifact,
                result=result,
                calibration=application,
                calibrators=calibrators,
                registry_role=role,
                code_commit=commit,
                created_at=now,
            )
            snapshot = registry.persist_prediction_snapshot(snapshot)
            prospective_valid, invalidation = validate_prospective_prediction(
                prediction_timestamp=snapshot.prediction_timestamp,
                kickoff=plan.kickoff,
                feature_cutoff=feature.prediction_timestamp,
            )
            content = {
                "fixture_id": str(plan.fixture_id),
                "stage": plan.stage.value,
                "prediction_snapshot_id": str(snapshot.id),
                "model_artifact_id": str(artifact.id),
                "created_at": snapshot.created_at.isoformat() if snapshot.created_at else None,
                "prediction_cutoff": snapshot.prediction_timestamp.isoformat(),
                "kickoff": plan.kickoff.isoformat(),
                "prospective_valid": prospective_valid is ProspectiveValidity.VALID,
                "market_snapshot_ids": [str(value) for value in market_freeze.snapshot_ids],
                "market_freeze_diagnostics": market_freeze.diagnostics,
            }
            with self.connection.transaction():
                self.connection.execute(
                    """INSERT INTO prospective_observations
                    (fixture_id, stage, prediction_snapshot_id, model_artifact_id,
                     registry_role, data_class, created_at, prediction_cutoff, kickoff_at,
                     eligibility_state, prospective_valid, invalidation_reason,
                     evidence_cutoff_valid, market_snapshot_ids,
                     market_freeze_diagnostics, content_hash)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (content_hash) DO NOTHING""",
                    (
                        plan.fixture_id,
                        plan.stage.value,
                        snapshot.id,
                        artifact.id,
                        role.value,
                        feature.data_class.value,
                        snapshot.created_at or now,
                        snapshot.prediction_timestamp,
                        plan.kickoff,
                        "ELIGIBLE"
                        if prospective_valid is ProspectiveValidity.VALID
                        else "INELIGIBLE",
                        prospective_valid is ProspectiveValidity.VALID,
                        invalidation,
                        prospective_valid is ProspectiveValidity.VALID,
                        Jsonb([str(value) for value in market_freeze.snapshot_ids]),
                        Jsonb(market_freeze.diagnostics),
                        _hash(content),
                    ),
                )
            created.append(snapshot.id)
        return tuple(created)

    def capture_matched_artifact_cohort(
        self,
        *,
        fixture_ids: Sequence[UUID],
        artifact_ids: Sequence[UUID],
        now: datetime,
        code_commit: str,
        policy: StageSchedulePolicy = StageSchedulePolicy(),
    ) -> tuple[CaptureOutcome, ...]:
        """Capture exact-cutoff prospective rows for a governed artifact cohort.

        Existing observations are not reused or relabelled.  Every returned
        prediction is generated at ``now`` from one fixture/stage feature snapshot,
        so later matched evaluation can require fixture, stage, data class and
        cutoff identity.
        """

        capture_at = _aware(now)
        selected_artifacts = tuple(dict.fromkeys(artifact_ids))
        if len(selected_artifacts) < 2:
            raise ValueError("matched prospective capture requires at least two artifacts")
        registry = RegistryService(self.connection)
        artifacts = tuple(registry.get_model_artifact(value) for value in selected_artifacts)
        stages = {artifact.prediction_stage for artifact in artifacts}
        data_classes = {artifact.data_class for artifact in artifacts}
        if len(stages) != 1 or len(data_classes) != 1:
            raise ValueError("matched prospective artifacts must share stage and data class")
        stage = next(iter(stages))
        outcomes: list[CaptureOutcome] = []
        for fixture_id in dict.fromkeys(fixture_ids):
            row = self.connection.execute(
                """SELECT kickoff_at,
                          EXISTS (
                            SELECT 1 FROM expected_xi_snapshots AS xi
                            WHERE xi.fixture_id = fixtures.id
                              AND xi.confirmation_state = 'CONFIRMED'
                              AND xi.evidence_observed_at <= %s
                          ) AS confirmed_xi_evidence
                   FROM fixtures WHERE id = %s""",
                (capture_at, fixture_id),
            ).fetchone()
            if row is None:
                raise ValueError(f"unknown canonical fixture {fixture_id}")
            plan = next(
                item
                for item in plan_fixture(
                    fixture_id,
                    row[0],
                    capture_at,
                    policy=policy,
                    confirmed_xi_evidence=bool(row[1]),
                )
                if item.stage is stage
            )
            if plan.status is not ShadowStatus.DUE:
                outcomes.append(
                    CaptureOutcome(
                        plan,
                        ShadowStatus.SKIPPED,
                        "NO_STAGE_DUE",
                        "SCHEDULER_WINDOW",
                        diagnostics={"capture_at": capture_at.isoformat()},
                    )
                )
                continue
            snapshot_ids = self._capture_plan_snapshots(
                plan,
                now=capture_at,
                code_commit=code_commit,
                artifact_ids=selected_artifacts,
            )
            snapshot_artifacts = {
                row[0]
                for snapshot_id in snapshot_ids
                if (
                    row := self.connection.execute(
                        "SELECT model_artifact_id FROM prediction_snapshots WHERE id = %s",
                        (snapshot_id,),
                    ).fetchone()
                )
            }
            freeze_rows = self.connection.execute(
                """SELECT market_snapshot_ids, market_freeze_diagnostics
                   FROM prospective_observations
                   WHERE prediction_snapshot_id = ANY(%s)
                   ORDER BY prediction_snapshot_id""",
                (list(snapshot_ids),),
            ).fetchall()
            market_reference_parity = (
                len({json.dumps(row[0], sort_keys=True) for row in freeze_rows}) <= 1
            )
            status = (
                ShadowStatus.CAPTURED
                if snapshot_artifacts == set(selected_artifacts) and market_reference_parity
                else ShadowStatus.FAILED
            )
            outcomes.append(
                CaptureOutcome(
                    plan,
                    status,
                    (
                        "MATCHED_PROSPECTIVE_COHORT_CAPTURED"
                        if status is ShadowStatus.CAPTURED
                        else "MATCHED_ARTIFACT_COMPATIBILITY_FAILED"
                    ),
                    "PROSPECTIVE_OBSERVATION",
                    snapshot_ids,
                    {
                        "expected_artifact_ids": [str(value) for value in selected_artifacts],
                        "captured_artifact_ids": sorted(str(value) for value in snapshot_artifacts),
                        "cutoff": capture_at.isoformat(),
                        "matched_dimensions": [
                            "fixture",
                            "stage",
                            "data_class",
                            "cutoff",
                        ],
                        "market_snapshot_ids": freeze_rows[0][0] if freeze_rows else [],
                        "market_freeze": freeze_rows[0][1] if freeze_rows else {},
                        "market_reference_parity": market_reference_parity,
                    },
                )
            )
        return tuple(outcomes)

    def persist_run(
        self,
        *,
        run_kind: str,
        trigger_source: str,
        scheduled_at: datetime,
        started_at: datetime,
        ended_at: datetime,
        status: str,
        policy: StageSchedulePolicy,
        fixtures_considered: int,
        fixtures_eligible: int,
        snapshots_created: int,
        snapshots_skipped: int,
        acquisition_requests: int,
        cache_hits: int,
        failures: int,
        monetary_cost_gbp: float,
        warnings: Sequence[str] = (),
        error_detail: str | None = None,
        items: Sequence[StagePlan] = (),
        outcomes: Sequence[CaptureOutcome] = (),
    ) -> UUID:
        started_at, ended_at, scheduled_at = map(_aware, (started_at, ended_at, scheduled_at))
        content = {
            "run_kind": run_kind,
            "trigger_source": trigger_source,
            "scheduled_at": scheduled_at.isoformat(),
            "started_at": started_at.isoformat(),
            "ended_at": ended_at.isoformat(),
            "status": status,
            "policy": policy.serializable(),
            "fixtures_considered": fixtures_considered,
            "fixtures_eligible": fixtures_eligible,
            "snapshots_created": snapshots_created,
            "snapshots_skipped": snapshots_skipped,
            "acquisition_requests": acquisition_requests,
            "cache_hits": cache_hits,
            "failures": failures,
            "monetary_cost_gbp": monetary_cost_gbp,
            "warnings": list(warnings),
            "error_detail": error_detail,
        }
        run_id = uuid4()
        with self.connection.transaction():
            self.connection.execute(
                """INSERT INTO prospective_scheduler_runs
                (id, run_kind, trigger_source, scheduled_at, started_at, ended_at, status,
                 plan_version, stage_policy, fixtures_considered, fixtures_eligible,
                 snapshots_created, snapshots_skipped, acquisition_requests, cache_hits,
                 failures, monetary_cost_gbp, warnings, error_detail, content_hash)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    run_id,
                    run_kind,
                    trigger_source,
                    scheduled_at,
                    started_at,
                    ended_at,
                    status,
                    policy.version,
                    Jsonb(policy.serializable()),
                    fixtures_considered,
                    fixtures_eligible,
                    snapshots_created,
                    snapshots_skipped,
                    acquisition_requests,
                    cache_hits,
                    failures,
                    monetary_cost_gbp,
                    Jsonb(list(warnings)),
                    error_detail,
                    _hash(content),
                ),
            )
            persisted_items = (
                tuple(outcomes)
                if outcomes
                else tuple(
                    CaptureOutcome(
                        item,
                        item.status,
                        item.reason,
                        "SCHEDULER_WINDOW",
                        diagnostics={},
                    )
                    for item in items
                )
            )
            for outcome in persisted_items:
                item = outcome.plan
                self.connection.execute(
                    """INSERT INTO prospective_scheduler_run_items
                    (run_id, fixture_id, stage, kickoff_at, due_at, safety_cutoff, state, reason,
                     funnel_step, diagnostics, prediction_count)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        run_id,
                        item.fixture_id,
                        item.stage.value,
                        item.kickoff,
                        item.due_at,
                        item.safety_cutoff,
                        outcome.status.value,
                        outcome.reason,
                        outcome.funnel_step,
                        Jsonb(outcome.diagnostics or {}),
                        len(outcome.snapshot_ids),
                    ),
                )
        return run_id

    def join_outcomes(self, *, as_of: datetime | None = None) -> int:
        """Append outcome versions and never mutate prediction/evaluation rows."""

        cutoff = _aware(as_of or datetime.now(UTC))
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """WITH current_final AS (
                     SELECT result.*
                     FROM fixture_results AS result
                     JOIN fixtures AS fixture ON fixture.id = result.fixture_id
                     WHERE result.result_finality = 'FINAL'
                       AND fixture.fixture_status = 'COMPLETED'
                       AND result.home_score IS NOT NULL AND result.away_score IS NOT NULL
                       AND result.observed_at <= %s
                       AND EXISTS (SELECT 1 FROM prospective_observations AS observation
                                   WHERE observation.fixture_id = result.fixture_id)
                       AND NOT EXISTS (SELECT 1 FROM fixture_results AS newer
                                       WHERE newer.supersedes_result_id = result.id
                                         AND newer.observed_at <= %s)
                   ), uncontested AS (
                     SELECT fixture_id
                     FROM current_final
                     GROUP BY fixture_id
                     HAVING min(home_score) = max(home_score)
                        AND min(away_score) = max(away_score)
                   )
                 SELECT DISTINCT ON (result.fixture_id)
                        result.id AS result_id, result.fixture_id, result.home_score,
                        result.away_score, result.observed_at, result.provider_observed_at,
                        result.provider, result.provider_fixture_id, result.content_hash
                 FROM current_final AS result
                 JOIN uncontested USING (fixture_id)
                 ORDER BY result.fixture_id,
                          result.provider_observed_at DESC NULLS LAST,
                          result.observed_at DESC, result.id DESC""",
                (cutoff, cutoff),
            )
            results = cursor.fetchall()
        inserted = 0
        for row in results:
            with self.connection.cursor() as cursor:
                if cursor.execute(
                    "SELECT 1 FROM prospective_outcomes WHERE result_id = %s", (row["result_id"],)
                ).fetchone():
                    continue
                prior = cursor.execute(
                    """SELECT id, correction_version FROM prospective_outcomes
                       WHERE fixture_id = %s
                       ORDER BY correction_version DESC, created_at DESC LIMIT 1""",
                    (row["fixture_id"],),
                ).fetchone()
                home, away = int(row["home_score"]), int(row["away_score"])
                target = "HOME" if home > away else "AWAY" if home < away else "DRAW"
                content = {
                    "fixture_id": str(row["fixture_id"]),
                    "result_id": str(row["result_id"]),
                    "home": home,
                    "away": away,
                    "observed_at": row["observed_at"].isoformat(),
                }
                cursor.execute(
                    """INSERT INTO prospective_outcomes
                    (fixture_id, result_id, final_home_goals, final_away_goals, target_1x2,
                     target_btts, target_ou25, completed_at, result_provenance,
                     correction_version, supersedes_outcome_id, content_hash)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        row["fixture_id"],
                        row["result_id"],
                        home,
                        away,
                        target,
                        "YES" if home > 0 and away > 0 else "NO",
                        "OVER" if home + away >= 3 else "UNDER",
                        row["observed_at"],
                        Jsonb(
                            {
                                "provider": row["provider"],
                                "provider_fixture_id": row["provider_fixture_id"],
                                "provider_observed_at": (
                                    row["provider_observed_at"].isoformat()
                                    if row["provider_observed_at"]
                                    else None
                                ),
                                "effective_at": row["observed_at"].isoformat(),
                                "content_hash": row["content_hash"],
                                "policy_version": OUTCOME_JOIN_POLICY_VERSION,
                            }
                        ),
                        int(prior[1]) + 1 if prior else 1,
                        prior[0] if prior else None,
                        _hash(content),
                    ),
                )
                inserted += 1
        self.connection.commit()
        return inserted

    def evaluate_completed(self, *, as_of: datetime | None = None) -> int:
        """Persist one immutable evaluation version for each newly joined outcome."""

        cutoff = _aware(as_of or datetime.now(UTC))
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """WITH latest_outcome AS (
                     SELECT DISTINCT ON (fixture_id) *
                     FROM prospective_outcomes
                     ORDER BY fixture_id, correction_version DESC, created_at DESC
                   ), latest_evaluation AS (
                     SELECT prospective_observation_id, max(evaluation_version) AS version
                     FROM prospective_evaluations GROUP BY prospective_observation_id
                   )
                   SELECT observation.*, prediction.raw_probabilities,
                          prediction.calibrated_probabilities, prediction.raw_lambdas,
                          prediction.model_diagnostics, artifact.model_variant,
                          outcome.id AS outcome_id,
                          outcome.final_home_goals, outcome.final_away_goals,
                          COALESCE(latest_evaluation.version, 0) AS evaluation_version
                   FROM prospective_observations AS observation
                   JOIN prediction_snapshots AS prediction
                     ON prediction.id = observation.prediction_snapshot_id
                   JOIN model_artifacts AS artifact ON artifact.id = observation.model_artifact_id
                   JOIN latest_outcome AS outcome ON outcome.fixture_id = observation.fixture_id
                   LEFT JOIN latest_evaluation
                     ON latest_evaluation.prospective_observation_id = observation.id
                   WHERE observation.created_at <= %s
                     AND (latest_evaluation.version IS NULL
                          OR latest_evaluation.version < outcome.correction_version)""",
                (cutoff,),
            )
            rows = cursor.fetchall()
        inserted = 0
        for row in rows:
            probabilities = row["calibrated_probabilities"] or row["raw_probabilities"]
            outcome = ProspectiveOutcome(int(row["final_home_goals"]), int(row["final_away_goals"]))
            one_x_two = probabilities.get("ONE_X_TWO")
            btts = probabilities.get("BTTS")
            over = probabilities.get("OVER_2_5")
            if not (one_x_two and btts and over):
                proper_scores = {"state": "INVALID_PROBABILITY_PAYLOAD"}
                calibration_diagnostics = {
                    "state": "INVALID_PROBABILITY_PAYLOAD",
                    "sample_count": 0,
                }
                valid = False
                invalidation = "INVALID_PROBABILITY_PAYLOAD"
            else:
                prediction = ProspectivePrediction(
                    fixture_id=row["fixture_id"],
                    stage=PredictionStage(row["stage"]),
                    model_artifact_id=row["model_artifact_id"],
                    registry_role=row["registry_role"],
                    data_class=row["data_class"],
                    created_at=row["created_at"],
                    prediction_timestamp=row["prediction_cutoff"],
                    kickoff=row["kickoff_at"],
                    one_x_two=(
                        float(one_x_two["home"]),
                        float(one_x_two["draw"]),
                        float(one_x_two["away"]),
                    ),
                    btts_yes=float(btts["yes"]),
                    over_2_5_yes=float(over["yes"]),
                    scoreline_probability=self._scoreline_probability(row),
                )
                proper_scores = score_prospective_prediction(prediction, outcome)
                calibration_diagnostics = calibration_summary([prediction], [outcome])
                valid = bool(
                    row["prospective_valid"]
                    and row["evidence_cutoff_valid"]
                    and row["prediction_cutoff"] < row["kickoff_at"]
                )
                invalidation = (
                    None
                    if valid
                    else row["invalidation_reason"] or "INVALID_PROSPECTIVE_OBSERVATION"
                )
            evaluation_version = int(row["evaluation_version"]) + 1
            content = {
                "observation_id": str(row["id"]),
                "outcome_id": str(row["outcome_id"]),
                "evaluation_version": evaluation_version,
                "proper_scores": proper_scores,
                "valid": valid,
            }
            with self.connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO prospective_evaluations
                    (prospective_observation_id, outcome_id, evaluation_version,
                     valid_for_headline_metrics, invalidation_reason, proper_scores,
                     calibration_diagnostics, market_diagnostics, decision_diagnostics,
                     content_hash)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (content_hash) DO NOTHING""",
                    (
                        row["id"],
                        row["outcome_id"],
                        evaluation_version,
                        valid,
                        invalidation,
                        Jsonb(proper_scores),
                        Jsonb(calibration_diagnostics),
                        Jsonb(self._market_diagnostics(row, probabilities, outcome)),
                        Jsonb(
                            {"state": "UNAVAILABLE", "reason": "NO_PERSISTED_DECISION_REFERENCE"}
                        ),
                        _hash(content),
                    ),
                )
                inserted += cursor.rowcount
        self.connection.commit()
        return inserted

    @staticmethod
    def _scoreline_probability(row: dict[str, Any]) -> float | None:
        lambdas = row.get("raw_lambdas") or {}
        diagnostics = row.get("model_diagnostics") or {}
        try:
            return reconstruct_scoreline_probability(
                home_goals=int(row["final_home_goals"]),
                away_goals=int(row["final_away_goals"]),
                lambda_home=float(lambdas["home"]),
                lambda_away=float(lambdas["away"]),
                variant=GoalModelVariant(row["model_variant"]),
                dixon_coles_rho=float(diagnostics.get("dixon_coles_rho", 0.0)),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def _market_diagnostics(
        self,
        row: dict[str, Any],
        probabilities: dict[str, Any],
        outcome: ProspectiveOutcome,
    ) -> dict[str, Any]:
        identifiers = [str(value) for value in (row.get("market_snapshot_ids") or [])]
        if not identifiers:
            return {"state": "UNAVAILABLE", "reason": "NO_PERSISTED_MARKET_REFERENCE"}
        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """SELECT snapshot.*,
                          home.decimal_odds AS home_odds, draw.decimal_odds AS draw_odds,
                          away.decimal_odds AS away_odds, yes_quote.decimal_odds AS yes_odds,
                          no_quote.decimal_odds AS no_odds, over_quote.decimal_odds AS over_odds,
                          under_quote.decimal_odds AS under_odds
                   FROM market_snapshots AS snapshot
                   LEFT JOIN market_quote_observations home ON home.id = snapshot.home_quote_id
                   LEFT JOIN market_quote_observations draw ON draw.id = snapshot.draw_quote_id
                   LEFT JOIN market_quote_observations away ON away.id = snapshot.away_quote_id
                   LEFT JOIN market_quote_observations yes_quote
                     ON yes_quote.id = snapshot.yes_quote_id
                   LEFT JOIN market_quote_observations no_quote
                     ON no_quote.id = snapshot.no_quote_id
                   LEFT JOIN market_quote_observations over_quote
                     ON over_quote.id = snapshot.over_quote_id
                   LEFT JOIN market_quote_observations under_quote
                     ON under_quote.id = snapshot.under_quote_id
                   WHERE snapshot.id::text = ANY(%s)
                     AND snapshot.observed_at <= %s
                     AND snapshot.retrieved_at <= %s
                     AND snapshot.created_at <= %s
                     AND snapshot.observed_at < %s
                     AND snapshot.completion_state = 'COMPLETE'
                     AND snapshot.evidence_state = 'WH_CONFIRMED'
                     AND snapshot.evidence_quality_state IN ('SINGLE_SOURCE','CONSISTENT')
                     AND snapshot.overround_state = 'NORMAL'
                   ORDER BY snapshot.observed_at, snapshot.id""",
                (
                    identifiers,
                    row["prediction_cutoff"],
                    row["prediction_cutoff"],
                    row["prediction_cutoff"],
                    row["kickoff_at"],
                ),
            )
            snapshots = cursor.fetchall()
        if not snapshots:
            return {"state": "UNAVAILABLE", "reason": "NO_PRE_MATCH_MARKET_REFERENCE"}
        actual = {
            "MATCH_RESULT_1X2": outcome.outcome.value,
            "BTTS": "YES" if outcome.btts else "NO",
            "TOTAL_GOALS_2_5": "OVER" if outcome.over_2_5 else "UNDER",
        }
        domains = {
            "MATCH_RESULT_1X2": "ONE_X_TWO",
            "BTTS": "BTTS",
            "TOTAL_GOALS_2_5": "OVER_2_5",
        }
        odds_columns = {
            "HOME": "home_odds",
            "DRAW": "draw_odds",
            "AWAY": "away_odds",
            "YES": "yes_odds",
            "NO": "no_odds",
            "OVER": "over_odds",
            "UNDER": "under_odds",
        }
        comparisons: list[dict[str, Any]] = []
        freshness_policy = FreshnessPolicy()
        for snapshot in snapshots:
            market = snapshot["market"]
            model = probabilities.get(domains[market]) or {}
            freshness_at_cutoff = freshness_policy.classify(
                as_of=row["prediction_cutoff"],
                kickoff_at=row["kickoff_at"],
                provider_updated_at=snapshot["provider_updated_at"],
                retrieved_at=snapshot["retrieved_at"],
            ).value
            if freshness_at_cutoff not in {
                FreshnessState.FRESH.value,
                FreshnessState.AGING.value,
            }:
                continue
            for label, fair_probability in (snapshot["fair_probabilities"] or {}).items():
                upper = str(label).upper()
                model_probability = model.get(upper.lower(), model.get(upper))
                offered_odds = snapshot[odds_columns[upper]]
                if model_probability is None or offered_odds is None:
                    continue
                edge = float(model_probability) - float(fair_probability)
                absolute_pp = abs(edge) * 100
                edge_bin = (
                    "LT_5_PP"
                    if absolute_pp < 5
                    else "PP_5_TO_10"
                    if absolute_pp < 10
                    else "PP_10_TO_20"
                    if absolute_pp < 20
                    else "GT_20_PP"
                )
                comparisons.append(
                    {
                        "market": market,
                        "outcome": upper,
                        "model_probability": float(model_probability),
                        "wh_fair_probability": float(fair_probability),
                        "offered_odds": float(offered_odds),
                        "shadow_edge": edge,
                        "shadow_ev": float(model_probability) * float(offered_odds) - 1,
                        "market_freshness": freshness_at_cutoff,
                        "market_snapshot_id": str(snapshot["id"]),
                        "market_observed_at": snapshot["observed_at"].isoformat(),
                        "market_retrieved_at": snapshot["retrieved_at"].isoformat(),
                        "realized": upper == actual[market],
                        "absolute_edge_bin": edge_bin,
                    }
                )
        return {
            "state": "DESCRIPTIVE_ONLY" if comparisons else "UNAVAILABLE",
            "clv_state": "UNAVAILABLE_NOT_CANONICALLY_DEFINED",
            "pre_match_safe": True,
            "comparison_count": len(comparisons),
            "comparisons": comparisons,
        }


def _feature_id(connection: psycopg.Connection[Any], content_hash: str) -> UUID:
    row = connection.execute(
        "SELECT id FROM feature_snapshots WHERE content_hash = %s ORDER BY created_at DESC LIMIT 1",
        (content_hash,),
    ).fetchone()
    if row is None:
        raise ValueError("persisted feature snapshot was not found")
    return row[0]


def _first_calibrator(
    registry: RegistryService, artifact_id: UUID, domain: CalibrationDomain
) -> Any:
    values = registry.list_compatible_calibrators(artifact_id, domain)
    return next((item for item in values if item.status is not ArtifactStatus.RETIRED), None)


def _database_url() -> str | None:
    return (
        os.environ.get("ELEVENVECTOR_DATABASE_URL")
        or os.environ.get("DATABASE_URL_UNPOOLED")
        or os.environ.get("DATABASE_URL")
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ElevenVector M13 prospective shadow dispatcher")
    parser.add_argument("command", choices=("plan", "run", "outcomes", "product"))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--as-of")
    args = parser.parse_args(argv)
    now = datetime.fromisoformat(args.as_of).astimezone(UTC) if args.as_of else datetime.now(UTC)
    policy = StageSchedulePolicy()
    url = _database_url()
    if not url:
        print(
            json.dumps(
                {"status": "DATABASE_NOT_CONFIGURED", "provider_calls": 0, "monetary_cost_gbp": 0.0}
            )
        )
        return 0
    with psycopg.connect(url) as connection:
        service = ShadowService(connection)
        if args.command == "product":
            result = service.materialize_product_evidence(as_of=now)
            if args.dry_run or not args.live:
                connection.rollback()
                result["persisted"] = False
            else:
                connection.commit()
                result["persisted"] = True
            print(json.dumps(result, sort_keys=True))
            return 0
        if args.command == "outcomes":
            from .outcome_collection import ProspectiveOutcomeCollector

            collector = ProspectiveOutcomeCollector(connection)
            if args.dry_run or not args.live:
                print(
                    json.dumps(
                        {
                            "status": "PLAN_READY",
                            "plan": collector.plan(as_of=now).serializable(),
                            "provider_calls": 0,
                            "monetary_cost_gbp": "0.00",
                        },
                        sort_keys=True,
                    )
                )
            else:
                print(
                    json.dumps(
                        collector.run(
                            api_key=os.environ.get("HIGHLIGHTLY_API_KEY"),
                            as_of=now,
                            trigger_source="CLI",
                        ),
                        sort_keys=True,
                    )
                )
            return 0
        due = service.due_fixtures(now, policy)
        if args.command == "plan" or args.dry_run or not args.live:
            print(
                json.dumps(
                    {
                        "status": "NO_STAGE_DUE" if not due else "PLAN_READY",
                        "stage_policy": policy.serializable(),
                        "due": [
                            {
                                "fixture_id": str(item.fixture_id),
                                "stage": item.stage.value,
                                "kickoff": item.kickoff.isoformat(),
                            }
                            for item in due
                        ],
                        "provider_calls": 0,
                        "monetary_cost_gbp": 0.0,
                    }
                )
            )
            return 0
        started = datetime.now(UTC)
        created = 0
        warnings: list[str] = []
        outcomes: list[CaptureOutcome] = []
        for item in due:
            try:
                outcome = service.capture_plan_with_diagnostics(item, now=started)
                connection.commit()
                outcomes.append(outcome)
                created += len(outcome.snapshot_ids)
                if outcome.status in {ShadowStatus.FAILED, ShadowStatus.BLOCKED}:
                    warnings.append(f"{item.fixture_id}:{item.stage.value}:{outcome.reason}")
            except (ValueError, psycopg.Error) as error:
                connection.rollback()
                warnings.append(f"{item.fixture_id}:{item.stage.value}:{error}")
        run_id = service.persist_run(
            run_kind="MANUAL",
            trigger_source="CLI",
            scheduled_at=now,
            started_at=started,
            ended_at=datetime.now(UTC),
            status="COMPLETED" if due else "NO_STAGE_DUE",
            policy=policy,
            fixtures_considered=len(due),
            fixtures_eligible=sum(outcome.status is ShadowStatus.CAPTURED for outcome in outcomes),
            snapshots_created=created,
            snapshots_skipped=sum(
                outcome.status is not ShadowStatus.CAPTURED for outcome in outcomes
            ),
            acquisition_requests=0,
            cache_hits=0,
            failures=len(warnings),
            monetary_cost_gbp=0.0,
            warnings=warnings,
            outcomes=outcomes,
        )
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": "COMPLETED",
                    "snapshots_created": created,
                    "provider_calls": 0,
                    "monetary_cost_gbp": 0.0,
                    "warnings": warnings,
                }
            )
        )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
