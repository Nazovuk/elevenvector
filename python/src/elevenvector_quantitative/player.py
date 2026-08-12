"""M10 reduced player, availability, expected-XI and rotation engine.

The engine is deterministic and cutoff-safe.  It never fetches providers and it
never treats missing player evidence as a zero-valued observation.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid5

import psycopg
from psycopg.types.json import Jsonb

from .features import FeatureObservation, FeatureSnapshot, FeatureState, PredictionStage
from .goal_model import (
    GoalModelConfiguration,
    GoalModelInput,
    GoalModelVariant,
    ModelInference,
    infer_goal_model,
)

PLAYER_IMPACT_POLICY_VERSION = "player-impact-v1.0.0-reduced-provisional"
AVAILABILITY_POLICY_VERSION = "availability-v1.0.0-reduced"
START_POLICY_VERSION = "start-probability-v1.0.0-reduced"
EXPECTED_XI_POLICY_VERSION = "expected-xi-v1.0.0-reduced"
ROTATION_SCHEMA_VERSION = "rotation-features-v1.0.0"
DELTA_XI_ADJUSTMENT_VERSION = "delta-xi-adjustment-v1.0.0-provisional"
M10_FEATURE_SCHEMA_VERSION = "features-v1.1.0-m10"
PLAYER_NAMESPACE = UUID("e78bb559-a84a-59ff-95c7-af566683065b")


class PlayerModelError(ValueError):
    pass


class RoleGroup(StrEnum):
    GK = "GK"
    CB = "CB"
    FB_WB = "FB_WB"
    DM = "DM"
    CM = "CM"
    AM_W = "AM_W"
    ST = "ST"
    UNKNOWN = "UNKNOWN"


class AvailabilityState(StrEnum):
    AVAILABLE = "AVAILABLE"
    LIKELY_AVAILABLE = "LIKELY_AVAILABLE"
    QUESTIONABLE = "QUESTIONABLE"
    DOUBTFUL = "DOUBTFUL"
    RETURNING = "RETURNING"
    OUT_INJURY = "OUT_INJURY"
    OUT_SUSPENSION = "OUT_SUSPENSION"
    OUT_OTHER = "OUT_OTHER"
    UNREGISTERED = "UNREGISTERED"
    UNKNOWN = "UNKNOWN"


class EvidenceState(StrEnum):
    OBSERVED = "OBSERVED"
    ESTIMATED = "ESTIMATED"
    CONFLICTED = "CONFLICTED"
    STALE = "STALE"
    MISSING_NOT_YET_AVAILABLE = "MISSING_NOT_YET_AVAILABLE"
    UNRESOLVED_IDENTITY = "UNRESOLVED_IDENTITY"


class XiConfirmationState(StrEnum):
    PROJECTED = "PROJECTED"
    LIKELY = "LIKELY"
    CONFIRMED = "CONFIRMED"
    UNAVAILABLE = "UNAVAILABLE"


class QualityState(StrEnum):
    HIGH = "HIGH"
    MODERATE = "MODERATE"
    LOW = "LOW"
    UNAVAILABLE = "UNAVAILABLE"


class ShrinkageState(StrEnum):
    STRONG = "STRONG"
    PARTIAL = "PARTIAL"
    LIGHT = "LIGHT"
    UNAVAILABLE = "UNAVAILABLE"


class SourceStage(StrEnum):
    HISTORICAL_BASELINE = "HISTORICAL_BASELINE"
    PROJECTED = "PROJECTED"
    LIKELY = "LIKELY"
    CONFIRMED = "CONFIRMED"
    UNAVAILABLE = "UNAVAILABLE"


class AblationState(StrEnum):
    ELIGIBLE = "ELIGIBLE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    TIMESTAMP_INELIGIBLE = "TIMESTAMP_INELIGIBLE"


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise PlayerModelError("timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _identity(kind: str, content: object) -> tuple[UUID, str]:
    digest = hashlib.sha256(_canonical(content).encode()).hexdigest()
    return uuid5(PLAYER_NAMESPACE, f"{kind}:{digest}"), digest


def _probability(value: float | None, label: str) -> float | None:
    if value is not None and (not math.isfinite(value) or not 0 <= value <= 1):
        raise PlayerModelError(f"{label} must be within [0, 1]")
    return value


@dataclass(frozen=True)
class PlayerImpactSnapshot:
    id: UUID
    player_id: UUID
    team_id: UUID
    as_of: datetime
    role_group: RoleGroup
    attack_impact: float | None
    defence_impact: float | None
    goalkeeper_impact: float | None
    sample_count: int
    effective_minutes: float
    effective_sample_size: float
    shrinkage_weight: float
    shrinkage_state: ShrinkageState
    quality_state: QualityState
    uncertainty: float | None
    provenance: dict[str, Any]
    content_hash: str
    impact_policy_version: str = PLAYER_IMPACT_POLICY_VERSION


def estimate_player_impact(
    *,
    player_id: UUID,
    team_id: UUID,
    as_of: datetime,
    role_group: RoleGroup,
    attack_signal: float | None,
    defence_signal: float | None,
    goalkeeper_signal: float | None,
    sample_count: int,
    effective_minutes: float,
    effective_sample_size: float,
    prior_minutes: float = 1_800.0,
    provenance: dict[str, Any] | None = None,
) -> PlayerImpactSnapshot:
    """Shrink standardized, role-centred evidence towards the zero role prior."""
    as_of = _utc(as_of)
    numbers = (attack_signal, defence_signal, goalkeeper_signal)
    if sample_count < 0 or effective_minutes < 0 or effective_sample_size < 0:
        raise PlayerModelError("sample and minute measures cannot be negative")
    if prior_minutes <= 0:
        raise PlayerModelError("prior_minutes must be positive")
    if any(value is not None and not math.isfinite(value) for value in numbers):
        raise PlayerModelError("impact signals must be finite when present")
    available = any(value is not None for value in numbers) and effective_minutes > 0
    weight = effective_minutes / (effective_minutes + prior_minutes) if available else 0.0
    shrinkage = (
        ShrinkageState.UNAVAILABLE
        if not available
        else ShrinkageState.STRONG
        if weight < 0.35
        else ShrinkageState.PARTIAL
        if weight < 0.75
        else ShrinkageState.LIGHT
    )
    quality = (
        QualityState.UNAVAILABLE
        if not available
        else QualityState.LOW
        if effective_sample_size < 3
        else QualityState.MODERATE
        if effective_sample_size < 8
        else QualityState.HIGH
    )
    uncertainty = None if not available else 1 / math.sqrt(max(effective_sample_size, 1e-12))
    content = {
        "player_id": str(player_id),
        "team_id": str(team_id),
        "as_of": as_of.isoformat(),
        "role_group": role_group.value,
        "signals": numbers,
        "sample_count": sample_count,
        "effective_minutes": effective_minutes,
        "effective_sample_size": effective_sample_size,
        "prior_minutes": prior_minutes,
        "policy": PLAYER_IMPACT_POLICY_VERSION,
        "provenance": provenance or {},
    }
    identity, digest = _identity("impact", content)
    return PlayerImpactSnapshot(
        identity,
        player_id,
        team_id,
        as_of,
        role_group,
        attack_signal * weight if attack_signal is not None and available else None,
        defence_signal * weight if defence_signal is not None and available else None,
        goalkeeper_signal * weight if goalkeeper_signal is not None and available else None,
        sample_count,
        effective_minutes,
        effective_sample_size,
        weight,
        shrinkage,
        quality,
        uncertainty,
        provenance or {},
        digest,
    )


@dataclass(frozen=True)
class AvailabilityEvidence:
    state: AvailabilityState
    probability_available: float | None
    evidence_state: EvidenceState
    observed_at: datetime
    fixture_confirmed: bool = False
    reason: str | None = None

    def __post_init__(self) -> None:
        _utc(self.observed_at)
        _probability(self.probability_available, "probability_available")
        if (
            self.state
            in {
                AvailabilityState.OUT_INJURY,
                AvailabilityState.OUT_SUSPENSION,
                AvailabilityState.OUT_OTHER,
                AvailabilityState.UNREGISTERED,
            }
            and self.probability_available != 0
        ):
            raise PlayerModelError("deterministic out states require probability zero")
        if self.state is AvailabilityState.UNKNOWN and self.probability_available is not None:
            raise PlayerModelError("UNKNOWN availability cannot invent a probability")


@dataclass(frozen=True)
class HistoricalParticipation:
    observed_at: datetime
    started: bool
    minutes: float
    recency_weight: float = 1.0

    def __post_init__(self) -> None:
        _utc(self.observed_at)
        if not 0 <= self.minutes <= 120 or self.recency_weight < 0:
            raise PlayerModelError("historical minutes/weights are invalid")


@dataclass(frozen=True)
class StartEstimate:
    probability_start_given_available: float | None
    probability_start: float | None
    probability_bench_appearance: float | None
    expected_minutes: float | None
    sample_count: int
    source_stage: SourceStage


def estimate_start_and_minutes(
    history: tuple[HistoricalParticipation, ...],
    *,
    cutoff: datetime,
    availability: AvailabilityEvidence,
    team_role_start_prior: float,
    prior_weight: float = 4.0,
    confirmed_starter: bool | None = None,
) -> StartEstimate:
    cutoff = _utc(cutoff)
    _probability(team_role_start_prior, "team_role_start_prior")
    if prior_weight <= 0:
        raise PlayerModelError("prior_weight must be positive")
    safe = tuple(item for item in history if _utc(item.observed_at) <= cutoff)
    if len(safe) != len(history):
        raise PlayerModelError("post-cutoff player history would leak into prediction")
    if availability.observed_at > cutoff:
        raise PlayerModelError("availability evidence is after prediction cutoff")
    if confirmed_starter is not None and not availability.fixture_confirmed:
        raise PlayerModelError("confirmed lineup state requires fixture-confirmed evidence")
    if confirmed_starter is True and availability.probability_available != 1:
        raise PlayerModelError("confirmed starter must be confirmed available")
    if availability.probability_available is None:
        return StartEstimate(None, None, None, None, len(safe), SourceStage.UNAVAILABLE)
    total_weight = math.fsum(item.recency_weight for item in safe)
    starter_weight = math.fsum(item.recency_weight for item in safe if item.started)
    p_given = (starter_weight + prior_weight * team_role_start_prior) / (
        total_weight + prior_weight
    )
    starter_minutes = [item.minutes for item in safe if item.started]
    bench_minutes = [item.minutes for item in safe if not item.started and item.minutes > 0]
    minutes_if_start = (
        math.fsum(starter_minutes) / len(starter_minutes) if starter_minutes else 75.0
    )
    bench_appearance_rate = len(bench_minutes) / max(1, sum(not item.started for item in safe))
    minutes_if_bench = math.fsum(bench_minutes) / len(bench_minutes) if bench_minutes else 20.0
    if confirmed_starter is True:
        p_given, p_start, p_bench, stage = 1.0, 1.0, 0.0, SourceStage.CONFIRMED
    elif confirmed_starter is False:
        p_given, p_start, p_bench, stage = (
            0.0,
            0.0,
            availability.probability_available * bench_appearance_rate,
            SourceStage.CONFIRMED,
        )
    else:
        p_start = availability.probability_available * p_given
        p_bench = availability.probability_available * (1 - p_given) * bench_appearance_rate
        stage = SourceStage.PROJECTED
    expected = p_start * minutes_if_start + p_bench * minutes_if_bench
    return StartEstimate(p_given, p_start, p_bench, expected, len(safe), stage)


@dataclass(frozen=True)
class ExpectedXiPlayer:
    player_id: UUID
    role_group: RoleGroup
    availability_state: AvailabilityState
    probability_available: float | None
    probability_start_given_available: float | None
    probability_start: float | None
    probability_bench_appearance: float | None
    expected_minutes: float | None
    baseline_start_share: float | None
    baseline_minutes: float | None
    attack_impact: float | None
    defence_impact: float | None
    goalkeeper_impact: float | None
    sample_count: int
    quality_state: QualityState
    source_stage: SourceStage
    player_impact_snapshot_id: UUID | None = None
    provenance: dict[str, Any] | None = None


@dataclass(frozen=True)
class ExpectedXiSnapshot:
    id: UUID
    fixture_id: UUID
    team_id: UUID
    prediction_timestamp: datetime
    prediction_stage: PredictionStage
    confirmation_state: XiConfirmationState
    players: tuple[ExpectedXiPlayer, ...]
    expected_strength_attack: float | None
    expected_strength_defence: float | None
    expected_strength_gk: float | None
    baseline_strength_attack: float | None
    baseline_strength_defence: float | None
    baseline_strength_gk: float | None
    delta_xi_attack: float | None
    delta_xi_defence: float | None
    delta_xi_gk: float | None
    expected_starter_changes: float | None
    xi_continuity: float | None
    expected_minutes_retained: float | None
    lineup_entropy: float | None
    quality_state: QualityState
    missingness: dict[str, Any]
    provenance: dict[str, Any]
    content_hash: str
    evidence_observed_at: datetime | None = None


def _weighted_strength(
    players: tuple[ExpectedXiPlayer, ...], key: str, baseline: bool
) -> float | None:
    contributions: list[float] = []
    for player in players:
        impact = getattr(player, key)
        minutes = player.baseline_minutes if baseline else player.expected_minutes
        if impact is not None and minutes is not None:
            contributions.append(impact * minutes / 90)
    return math.fsum(contributions) if contributions else None


def build_expected_xi_snapshot(
    *,
    fixture_id: UUID,
    team_id: UUID,
    prediction_timestamp: datetime,
    prediction_stage: PredictionStage,
    confirmation_state: XiConfirmationState,
    players: tuple[ExpectedXiPlayer, ...],
    evidence_observed_at: datetime | None,
    provenance: dict[str, Any] | None = None,
) -> ExpectedXiSnapshot:
    timestamp = _utc(prediction_timestamp)
    if evidence_observed_at is not None and _utc(evidence_observed_at) > timestamp:
        raise PlayerModelError("XI evidence is after prediction cutoff")
    if len({player.player_id for player in players}) != len(players):
        raise PlayerModelError("expected XI contains a duplicate player")
    if confirmation_state is XiConfirmationState.CONFIRMED:
        if prediction_stage not in {
            PredictionStage.CONFIRMED_XI,
            PredictionStage.FINAL_PRE_KICKOFF,
        }:
            raise PlayerModelError("confirmed XI requires a confirmed prediction stage")
        if sum(player.probability_start == 1 for player in players) != 11:
            raise PlayerModelError("confirmed XI must contain exactly eleven locked starters")
        if (
            sum(
                player.probability_start == 1 and player.role_group is RoleGroup.GK
                for player in players
            )
            != 1
        ):
            raise PlayerModelError("confirmed XI must contain exactly one starting goalkeeper")
    for player in players:
        _probability(player.probability_available, "probability_available")
        _probability(player.probability_start_given_available, "probability_start_given_available")
        _probability(player.probability_start, "probability_start")
        _probability(player.probability_bench_appearance, "probability_bench_appearance")
        if player.expected_minutes is not None and not 0 <= player.expected_minutes <= 120:
            raise PlayerModelError("expected minutes must be within [0, 120]")
    attack = _weighted_strength(players, "attack_impact", False)
    defence = _weighted_strength(players, "defence_impact", False)
    gk = _weighted_strength(players, "goalkeeper_impact", False)
    base_attack = _weighted_strength(players, "attack_impact", True)
    base_defence = _weighted_strength(players, "defence_impact", True)
    base_gk = _weighted_strength(players, "goalkeeper_impact", True)
    start_pairs = [
        (player.probability_start, player.baseline_start_share)
        for player in players
        if player.probability_start is not None and player.baseline_start_share is not None
    ]
    expected_changes = (
        math.fsum(abs(current - baseline) for current, baseline in start_pairs) / 2
        if start_pairs
        else None
    )
    continuity = None if expected_changes is None else max(0.0, 1 - expected_changes / 11)
    baseline_minutes_total = math.fsum(
        player.baseline_minutes or 0 for player in players if player.baseline_minutes is not None
    )
    retained = (
        math.fsum(
            min(player.expected_minutes or 0, player.baseline_minutes or 0) for player in players
        )
        / baseline_minutes_total
        if baseline_minutes_total > 0
        else None
    )
    probabilities = [
        player.probability_start for player in players if player.probability_start is not None
    ]
    entropy = (
        math.fsum(
            -(p * math.log(p) + (1 - p) * math.log(1 - p)) if 0 < p < 1 else 0
            for p in probabilities
        )
        / (len(probabilities) * math.log(2))
        if probabilities
        else None
    )
    missing = {
        "player_probabilities_missing": sum(player.probability_start is None for player in players),
        "impact_channels_missing": sum(
            player.attack_impact is None
            and player.defence_impact is None
            and player.goalkeeper_impact is None
            for player in players
        ),
    }
    quality = (
        QualityState.UNAVAILABLE
        if not players or not probabilities
        else QualityState.HIGH
        if confirmation_state is XiConfirmationState.CONFIRMED
        and missing["impact_channels_missing"] == 0
        else QualityState.MODERATE
        if missing["impact_channels_missing"] <= len(players) / 3
        else QualityState.LOW
    )
    content = {
        "fixture_id": str(fixture_id),
        "team_id": str(team_id),
        "prediction_timestamp": timestamp.isoformat(),
        "prediction_stage": prediction_stage.value,
        "confirmation_state": confirmation_state.value,
        "evidence_observed_at": evidence_observed_at.isoformat() if evidence_observed_at else None,
        "players": [asdict(player) for player in players],
        "policy_versions": [
            PLAYER_IMPACT_POLICY_VERSION,
            AVAILABILITY_POLICY_VERSION,
            EXPECTED_XI_POLICY_VERSION,
            ROTATION_SCHEMA_VERSION,
        ],
        "provenance": provenance or {},
    }
    identity, digest = _identity("xi", content)

    def delta(current: float | None, baseline: float | None) -> float | None:
        return current - baseline if current is not None and baseline is not None else None

    return ExpectedXiSnapshot(
        identity,
        fixture_id,
        team_id,
        timestamp,
        prediction_stage,
        confirmation_state,
        players,
        attack,
        defence,
        gk,
        base_attack,
        base_defence,
        base_gk,
        delta(attack, base_attack),
        delta(defence, base_defence),
        delta(gk, base_gk),
        expected_changes,
        continuity,
        retained,
        entropy,
        quality,
        missing,
        provenance or {},
        digest,
        _utc(evidence_observed_at) if evidence_observed_at else None,
    )


@dataclass(frozen=True)
class XiAdjustmentConfiguration:
    beta_attack: float = 0.05
    beta_defence: float = 0.05
    beta_goalkeeper: float = 0.05
    maximum_absolute_log_adjustment: float = 0.15
    version: str = DELTA_XI_ADJUSTMENT_VERSION


@dataclass(frozen=True)
class AdjustedGoalModelInput:
    baseline_input: GoalModelInput
    adjusted_input: GoalModelInput
    home_xi_snapshot_id: UUID
    away_xi_snapshot_id: UUID
    delta_xi: dict[str, dict[str, float | None]]
    home_log_intensity_adjustment: float
    away_log_intensity_adjustment: float
    policy_version: str


def _channel(value: float | None) -> float:
    return value if value is not None else 0.0


def apply_xi_adjustment(
    baseline: GoalModelInput,
    *,
    home_xi: ExpectedXiSnapshot,
    away_xi: ExpectedXiSnapshot,
    configuration: XiAdjustmentConfiguration = XiAdjustmentConfiguration(),
) -> AdjustedGoalModelInput:
    """Apply DeltaXI exactly once to latent log strengths, never to probabilities."""
    if home_xi.fixture_id != away_xi.fixture_id:
        raise PlayerModelError("home and away XI snapshots must share a fixture")
    if home_xi.prediction_timestamp != away_xi.prediction_timestamp:
        raise PlayerModelError("home and away XI snapshots must share a cutoff")
    if configuration.maximum_absolute_log_adjustment <= 0:
        raise PlayerModelError("adjustment cap must be positive")
    coefficients = (
        configuration.beta_attack,
        configuration.beta_defence,
        configuration.beta_goalkeeper,
        configuration.maximum_absolute_log_adjustment,
    )
    if any(not math.isfinite(value) or value < 0 for value in coefficients):
        raise PlayerModelError("XI adjustment coefficients must be finite and non-negative")
    home = (
        configuration.beta_attack * _channel(home_xi.delta_xi_attack)
        - configuration.beta_defence * _channel(away_xi.delta_xi_defence)
        - configuration.beta_goalkeeper * _channel(away_xi.delta_xi_gk)
    )
    away = (
        configuration.beta_attack * _channel(away_xi.delta_xi_attack)
        - configuration.beta_defence * _channel(home_xi.delta_xi_defence)
        - configuration.beta_goalkeeper * _channel(home_xi.delta_xi_gk)
    )
    cap = configuration.maximum_absolute_log_adjustment
    home, away = max(-cap, min(cap, home)), max(-cap, min(cap, away))
    adjusted = replace(
        baseline,
        home_attack_log_strength=baseline.home_attack_log_strength + home,
        away_attack_log_strength=baseline.away_attack_log_strength + away,
    )
    return AdjustedGoalModelInput(
        baseline,
        adjusted,
        home_xi.id,
        away_xi.id,
        {
            "home": {
                "attack": home_xi.delta_xi_attack,
                "defence": home_xi.delta_xi_defence,
                "goalkeeper": home_xi.delta_xi_gk,
            },
            "away": {
                "attack": away_xi.delta_xi_attack,
                "defence": away_xi.delta_xi_defence,
                "goalkeeper": away_xi.delta_xi_gk,
            },
        },
        home,
        away,
        configuration.version,
    )


def infer_with_xi_adjustment(
    adjusted: AdjustedGoalModelInput,
    *,
    variant: GoalModelVariant = GoalModelVariant.DIXON_COLES,
    configuration: GoalModelConfiguration = GoalModelConfiguration(),
) -> ModelInference:
    return infer_goal_model(adjusted.adjusted_input, variant=variant, configuration=configuration)


def build_m10_feature_snapshot(
    baseline: FeatureSnapshot,
    *,
    home_xi: ExpectedXiSnapshot,
    away_xi: ExpectedXiSnapshot,
) -> FeatureSnapshot:
    if {home_xi.fixture_id, away_xi.fixture_id} != {baseline.fixture_id}:
        raise PlayerModelError("XI and feature snapshot fixture mismatch")
    features = {scope: dict(values) for scope, values in baseline.features.items()}
    for scope, xi in (("home", home_xi), ("away", away_xi)):
        scope_features = features.setdefault(scope, {})
        values = {
            "xi.delta_attack": xi.delta_xi_attack,
            "xi.delta_defence": xi.delta_xi_defence,
            "xi.delta_gk": xi.delta_xi_gk,
            "xi.expected_starter_changes": xi.expected_starter_changes,
            "xi.continuity": xi.xi_continuity,
            "xi.expected_minutes_retained": xi.expected_minutes_retained,
            "xi.lineup_entropy": xi.lineup_entropy,
        }
        for key, value in values.items():
            scope_features[key] = FeatureObservation(
                value,
                FeatureState.DERIVED if value is not None else FeatureState.MISSING_PROVIDER_GAP,
                "ratio" if key != "xi.expected_starter_changes" else "players",
                "M10_PLAYER_XI",
                len(xi.players),
                methodology_version=ROTATION_SCHEMA_VERSION,
            )
    content = baseline.content() | {
        "feature_schema_version": M10_FEATURE_SCHEMA_VERSION,
        "features": {
            scope: {key: observation.serializable() for key, observation in values.items()}
            for scope, values in features.items()
        },
    }
    _, digest = _identity("feature", content)
    return replace(
        baseline,
        feature_schema_version=M10_FEATURE_SCHEMA_VERSION,
        features=features,
        content_hash=digest,
        provenance_summary=baseline.provenance_summary
        | {"m10_xi_snapshot_ids": [str(home_xi.id), str(away_xi.id)]},
    )


@dataclass(frozen=True)
class AblationResult:
    state: AblationState
    timestamp_safe_sample_count: int
    required_sample_count: int
    reason: str


def assess_m10_ablation(
    *, total_samples: int, timestamp_safe_confirmed_samples: int, required_samples: int = 200
) -> AblationResult:
    if min(total_samples, timestamp_safe_confirmed_samples, required_samples) < 0:
        raise PlayerModelError("ablation sample counts cannot be negative")
    if timestamp_safe_confirmed_samples > total_samples:
        raise PlayerModelError("timestamp-safe samples cannot exceed total samples")
    if timestamp_safe_confirmed_samples == 0 and total_samples > 0:
        return AblationResult(
            AblationState.TIMESTAMP_INELIGIBLE,
            0,
            required_samples,
            "confirmed XI evidence is not available at historical prediction cutoffs",
        )
    if timestamp_safe_confirmed_samples < required_samples:
        return AblationResult(
            AblationState.INSUFFICIENT_EVIDENCE,
            timestamp_safe_confirmed_samples,
            required_samples,
            "insufficient timestamp-safe player/XI history for M6 ablation",
        )
    return AblationResult(
        AblationState.ELIGIBLE,
        timestamp_safe_confirmed_samples,
        required_samples,
        "M10 ablation may run under the existing M6 holdout policy",
    )


class PlayerXiService:
    """Append-only M10 persistence boundary over canonical PostgreSQL."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self.connection = connection

    def persist_impact(self, snapshot: PlayerImpactSnapshot) -> PlayerImpactSnapshot:
        self.connection.execute(
            """
            INSERT INTO player_impact_snapshots (
                id, player_id, team_id, as_of, role_group, attack_impact, defence_impact,
                goalkeeper_impact, sample_count, effective_minutes, effective_sample_size,
                shrinkage_weight, shrinkage_state, quality_state, uncertainty,
                impact_policy_version, provenance, content_hash
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            ) ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                snapshot.id,
                snapshot.player_id,
                snapshot.team_id,
                snapshot.as_of,
                snapshot.role_group.value,
                snapshot.attack_impact,
                snapshot.defence_impact,
                snapshot.goalkeeper_impact,
                snapshot.sample_count,
                snapshot.effective_minutes,
                snapshot.effective_sample_size,
                snapshot.shrinkage_weight,
                snapshot.shrinkage_state.value,
                snapshot.quality_state.value,
                snapshot.uncertainty,
                snapshot.impact_policy_version,
                Jsonb(snapshot.provenance),
                snapshot.content_hash,
            ),
        )
        return snapshot

    def persist_availability(
        self,
        *,
        fixture_id: UUID,
        team_id: UUID,
        player_id: UUID,
        evidence: AvailabilityEvidence,
        source_tier: str,
        source_provider: str,
        source_record_id: str | None = None,
        expires_at: datetime | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> UUID:
        content = {
            "fixture_id": str(fixture_id),
            "team_id": str(team_id),
            "player_id": str(player_id),
            "state": evidence.state.value,
            "probability_available": evidence.probability_available,
            "evidence_state": evidence.evidence_state.value,
            "source_tier": source_tier,
            "source_provider": source_provider,
            "source_record_id": source_record_id,
            "observed_at": evidence.observed_at.isoformat(),
            "expires_at": expires_at.isoformat() if expires_at else None,
            "reason": evidence.reason,
            "fixture_confirmed": evidence.fixture_confirmed,
            "policy": AVAILABILITY_POLICY_VERSION,
            "provenance": provenance or {},
        }
        identity, digest = _identity("availability", content)
        self.connection.execute(
            """
            INSERT INTO player_availability_observations (
                id, fixture_id, team_id, player_id, availability_state,
                probability_available, evidence_state, source_tier, source_provider,
                source_record_id, observed_at, expires_at, reason, is_fixture_confirmed,
                availability_policy_version, provenance, content_hash
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            ) ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                identity,
                fixture_id,
                team_id,
                player_id,
                evidence.state.value,
                evidence.probability_available,
                evidence.evidence_state.value,
                source_tier,
                source_provider,
                source_record_id,
                evidence.observed_at,
                expires_at,
                evidence.reason,
                evidence.fixture_confirmed,
                AVAILABILITY_POLICY_VERSION,
                Jsonb(provenance or {}),
                digest,
            ),
        )
        return identity

    def persist_expected_xi(self, snapshot: ExpectedXiSnapshot) -> ExpectedXiSnapshot:
        self.connection.execute(
            """
            INSERT INTO expected_xi_snapshots (
                id, fixture_id, team_id, prediction_timestamp, prediction_stage,
                confirmation_state, evidence_observed_at, expected_strength_attack,
                expected_strength_defence, expected_strength_gk, baseline_strength_attack,
                baseline_strength_defence, baseline_strength_gk, delta_xi_attack,
                delta_xi_defence, delta_xi_gk, expected_starter_changes, xi_continuity,
                expected_minutes_retained, lineup_entropy, quality_state, missingness,
                provenance, player_impact_policy_version, availability_policy_version,
                expected_xi_policy_version, rotation_schema_version, content_hash
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            ) ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                snapshot.id,
                snapshot.fixture_id,
                snapshot.team_id,
                snapshot.prediction_timestamp,
                snapshot.prediction_stage.value,
                snapshot.confirmation_state.value,
                snapshot.evidence_observed_at,
                snapshot.expected_strength_attack,
                snapshot.expected_strength_defence,
                snapshot.expected_strength_gk,
                snapshot.baseline_strength_attack,
                snapshot.baseline_strength_defence,
                snapshot.baseline_strength_gk,
                snapshot.delta_xi_attack,
                snapshot.delta_xi_defence,
                snapshot.delta_xi_gk,
                snapshot.expected_starter_changes,
                snapshot.xi_continuity,
                snapshot.expected_minutes_retained,
                snapshot.lineup_entropy,
                snapshot.quality_state.value,
                Jsonb(snapshot.missingness),
                Jsonb(snapshot.provenance),
                PLAYER_IMPACT_POLICY_VERSION,
                AVAILABILITY_POLICY_VERSION,
                EXPECTED_XI_POLICY_VERSION,
                ROTATION_SCHEMA_VERSION,
                snapshot.content_hash,
            ),
        )
        for player in snapshot.players:
            content = {
                "xi_snapshot_id": str(snapshot.id),
                "player": asdict(player),
            }
            player_id, digest = _identity("xi-player", content)
            self.connection.execute(
                """
                INSERT INTO expected_xi_players (
                    id, xi_snapshot_id, player_id, player_impact_snapshot_id, role_group,
                    availability_state, probability_available,
                    probability_start_given_available, probability_start,
                    probability_bench_appearance, expected_minutes, baseline_start_share,
                    baseline_minutes, attack_impact, defence_impact, goalkeeper_impact,
                    sample_count, quality_state, source_stage, provenance, content_hash
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s
                ) ON CONFLICT (xi_snapshot_id, player_id) DO NOTHING
                """,
                (
                    player_id,
                    snapshot.id,
                    player.player_id,
                    player.player_impact_snapshot_id,
                    player.role_group.value,
                    player.availability_state.value,
                    player.probability_available,
                    player.probability_start_given_available,
                    player.probability_start,
                    player.probability_bench_appearance,
                    player.expected_minutes,
                    player.baseline_start_share,
                    player.baseline_minutes,
                    player.attack_impact,
                    player.defence_impact,
                    player.goalkeeper_impact,
                    player.sample_count,
                    player.quality_state.value,
                    player.source_stage.value,
                    Jsonb(player.provenance or {}),
                    digest,
                ),
            )
        return snapshot

    def persist_prediction_link(
        self,
        *,
        prediction_snapshot_id: UUID,
        baseline_prediction_snapshot_id: UUID | None,
        home_xi_snapshot_id: UUID,
        away_xi_snapshot_id: UUID,
        baseline_lambdas: dict[str, float],
        adjusted_lambdas: dict[str, float],
        log_intensity_adjustments: dict[str, float],
        ablation_state: AblationState,
    ) -> UUID:
        content = {
            "prediction_snapshot_id": str(prediction_snapshot_id),
            "baseline_prediction_snapshot_id": (
                str(baseline_prediction_snapshot_id) if baseline_prediction_snapshot_id else None
            ),
            "home_xi_snapshot_id": str(home_xi_snapshot_id),
            "away_xi_snapshot_id": str(away_xi_snapshot_id),
            "baseline_lambdas": baseline_lambdas,
            "adjusted_lambdas": adjusted_lambdas,
            "log_intensity_adjustments": log_intensity_adjustments,
            "ablation_state": ablation_state.value,
            "policy_version": DELTA_XI_ADJUSTMENT_VERSION,
        }
        identity, digest = _identity("prediction-xi", content)
        self.connection.execute(
            """
            INSERT INTO prediction_xi_adjustments (
                id, prediction_snapshot_id, baseline_prediction_snapshot_id,
                home_xi_snapshot_id, away_xi_snapshot_id, adjustment_policy_version,
                baseline_lambdas, adjusted_lambdas, log_intensity_adjustments,
                ablation_eligibility, content_hash
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                identity,
                prediction_snapshot_id,
                baseline_prediction_snapshot_id,
                home_xi_snapshot_id,
                away_xi_snapshot_id,
                DELTA_XI_ADJUSTMENT_VERSION,
                Jsonb(baseline_lambdas),
                Jsonb(adjusted_lambdas),
                Jsonb(log_intensity_adjustments),
                ablation_state.value,
                digest,
            ),
        )
        return identity
