"""M9 local-first daily funnel and deterministic decision engine.

The module consumes immutable upstream identifiers and M8 assessment values.  It
does not import a transport, read credentials, recompute probabilities, or
execute enrichment.  All time-dependent decisions receive an explicit ``as_of``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid5

import psycopg
from psycopg.types.json import Jsonb

from .features import PredictionStage
from .market import (
    CompletionState,
    EvidenceQualityState,
    FreshnessState,
    Market,
    Outcome,
    WilliamHillEvidenceState,
)

DAILY_FUNNEL_POLICY_VERSION = "daily-funnel-v1.0.0-provisional"
DECISION_POLICY_VERSION = "decision-v1.0.0-provisional-research"
RANKING_POLICY_VERSION = "decision-ranking-v1.0.0-lexicographic"
BAQ_POLICY_VERSION = "baq-v1.0.0"
BAQ_COMPONENT_SCHEMA_VERSION = "baq-components-v1.0.0"
DECISION_SNAPSHOT_SCHEMA_VERSION = "decision-snapshot-v1.1.0"
COST_PLANNING_POLICY_VERSION = "cost-planning-v1.0.0-free-only"
DECISION_RUN_SCHEMA_VERSION = "decision-run-v1.0.0"
DECISION_NAMESPACE = UUID("192f5f35-af76-53a3-b130-d266a2d5eb50")
MAX_PRIMARY_SELECTIONS = 5
BAQ_COMPONENT_KEYS = (
    "bookmaker_confirmation",
    "quote_freshness",
    "market_completeness",
    "market_identity",
    "provider_consistency",
    "prediction_quote_timestamp_integrity",
)
BAQ_COMPONENT_WEIGHTS = {
    "bookmaker_confirmation": 0.20,
    "quote_freshness": 0.25,
    "market_completeness": 0.15,
    "market_identity": 0.20,
    "provider_consistency": 0.10,
    "prediction_quote_timestamp_integrity": 0.10,
}


class DecisionError(ValueError):
    pass


class RunMode(StrEnum):
    PRODUCTION = "PRODUCTION"
    RESEARCH = "RESEARCH"
    SHADOW = "SHADOW"


class PoolMode(StrEnum):
    AUTOMATIC = "AUTOMATIC"
    USER_SELECTED = "USER_SELECTED"


class FunnelStage(StrEnum):
    S0 = "S0"
    S1 = "S1"
    S2 = "S2"
    S3 = "S3"
    S4 = "S4"


class DecisionState(StrEnum):
    PASS_DATA = "PASS_DATA"
    PASS_MARKET = "PASS_MARKET"
    PASS_NO_EDGE = "PASS_NO_EDGE"
    PASS_UNCERTAINTY = "PASS_UNCERTAINTY"
    WATCH = "WATCH"
    CANDIDATE = "CANDIDATE"
    ACTIONABLE = "ACTIONABLE"
    WITHDRAWN = "WITHDRAWN"
    EXPIRED = "EXPIRED"


class ReasonCode(StrEnum):
    ELIGIBLE = "ELIGIBLE"
    COMPETITION_EXCLUDED = "COMPETITION_EXCLUDED"
    IDENTITY_CONFLICT = "IDENTITY_CONFLICT"
    FIXTURE_STATUS_INVALID = "FIXTURE_STATUS_INVALID"
    FEATURE_QUALITY_LOW = "FEATURE_QUALITY_LOW"
    MARKET_QUALITY_LOW = "MARKET_QUALITY_LOW"
    WH_NOT_CONFIRMED = "WH_NOT_CONFIRMED"
    MARKET_STALE = "MARKET_STALE"
    MARKET_CONFLICTED = "MARKET_CONFLICTED"
    MARKET_INCOMPLETE = "MARKET_INCOMPLETE"
    MARKET_MAPPING_UNRESOLVED = "MARKET_MAPPING_UNRESOLVED"
    INVALID_PROBABILITY = "INVALID_PROBABILITY"
    UNSUPPORTED_MODEL_ROUTE = "UNSUPPORTED_MODEL_ROUTE"
    NO_PRODUCTION_CHAMPION = "NO_PRODUCTION_CHAMPION"
    PREDICTION_INCOMPATIBLE = "PREDICTION_INCOMPATIBLE"
    TIMESTAMP_INTEGRITY_FAILURE = "TIMESTAMP_INTEGRITY_FAILURE"
    BLOCKING_DATA_WARNING = "BLOCKING_DATA_WARNING"
    NO_POSITIVE_EDGE = "NO_POSITIVE_EDGE"
    EDGE_BELOW_POLICY = "EDGE_BELOW_POLICY"
    EV_BELOW_POLICY = "EV_BELOW_POLICY"
    INSUFFICIENT_UNCERTAINTY_EVIDENCE = "INSUFFICIENT_UNCERTAINTY_EVIDENCE"
    ENRICHMENT_REQUIRED = "ENRICHMENT_REQUIRED"
    QUOTA_BLOCKED = "QUOTA_BLOCKED"
    PAID_OPERATION_BLOCKED = "PAID_OPERATION_BLOCKED"
    CACHE_HIT = "CACHE_HIT"
    FIXTURE_EXPIRED = "FIXTURE_EXPIRED"
    PRICE_BELOW_POLICY = "PRICE_BELOW_POLICY"
    EDGE_DISAPPEARED = "EDGE_DISAPPEARED"
    UNVALIDATED_HIGH_RECALL_POLICY = "UNVALIDATED_HIGH_RECALL_POLICY"
    SAME_FIXTURE_SECONDARY = "SAME_FIXTURE_SECONDARY"
    NEAR_TIE = "NEAR_TIE"
    LINEUP_EVIDENCE_REQUIRED = "LINEUP_EVIDENCE_REQUIRED"
    LINEUP_UNCERTAINTY_HIGH = "LINEUP_UNCERTAINTY_HIGH"
    CONTEXT_EVIDENCE_REQUIRED = "CONTEXT_EVIDENCE_REQUIRED"
    CONTEXT_INTEGRITY_FAILURE = "CONTEXT_INTEGRITY_FAILURE"
    CONTEXT_UNCERTAINTY_HIGH = "CONTEXT_UNCERTAINTY_HIGH"
    SHADOW_OBSERVATIONAL_ONLY = "SHADOW_OBSERVATIONAL_ONLY"


class RobustnessTier(StrEnum):
    R0 = "R0"
    R1 = "R1"
    R2 = "R2"
    R3 = "R3"


class EnrichmentProvider(StrEnum):
    LOCAL = "LOCAL"
    ODDS_API_IO = "ODDS_API_IO"
    THE_ODDS_API = "THE_ODDS_API"
    HIGHLIGHTLY = "HIGHLIGHTLY"


class PlanStatus(StrEnum):
    CACHE_HIT = "CACHE_HIT"
    PLANNED_FREE = "PLANNED_FREE"
    BLOCKED_QUOTA = "BLOCKED_QUOTA"
    BLOCKED_COST = "BLOCKED_COST"
    NOT_NEEDED = "NOT_NEEDED"


class CostStatus(StrEnum):
    OK = "OK"
    RESERVE_PRESSURE = "RESERVE_PRESSURE"
    BLOCKED = "BLOCKED"
    UNKNOWN_QUOTA = "UNKNOWN_QUOTA"


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise DecisionError("timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _hash(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode()).hexdigest()


def _id(kind: str, digest: str) -> UUID:
    return uuid5(DECISION_NAMESPACE, f"{kind}:{digest}")


@dataclass(frozen=True)
class CompetitionIdentity:
    id: UUID
    canonical_name: str
    association_code: str | None
    tier: int | None
    competition_type: str
    coverage_status: str
    exact_mapping: bool = True


LOWER_TIER_EXCEPTIONS = frozenset(
    {
        ("GB-ENG", "Championship", 2),
        ("FR", "Ligue 2", 2),
        ("DE", "2. Bundesliga", 2),
    }
)


def competition_is_allowed(competition: CompetitionIdentity) -> bool:
    if not competition.exact_mapping or competition.competition_type != "DOMESTIC_LEAGUE":
        return False
    if competition.coverage_status not in {"ACTIVE", "SPECIAL_CASE"}:
        return False
    if competition.tier == 1:
        return True
    return (
        competition.association_code,
        competition.canonical_name,
        competition.tier,
    ) in LOWER_TIER_EXCEPTIONS


@dataclass(frozen=True)
class FixtureUniverseInput:
    fixture_id: UUID
    competition: CompetitionIdentity
    home_team_id: UUID
    away_team_id: UUID
    kickoff_at: datetime
    fixture_status: str
    home_team_class: str = "SENIOR_MEN"
    away_team_class: str = "SENIOR_MEN"
    identity_resolved: bool = True
    william_hill_state: WilliamHillEvidenceState = WilliamHillEvidenceState.ASSUMED


@dataclass(frozen=True)
class UniverseFixture:
    fixture: FixtureUniverseInput
    eligible: bool
    reasons: tuple[ReasonCode, ...]


def build_s0_universe(
    fixtures: Iterable[FixtureUniverseInput], *, report_date: date
) -> tuple[UniverseFixture, ...]:
    output: list[UniverseFixture] = []
    for fixture in sorted(fixtures, key=lambda item: (item.kickoff_at, str(item.fixture_id))):
        reasons: list[ReasonCode] = []
        if _utc(fixture.kickoff_at).date() != report_date:
            reasons.append(ReasonCode.FIXTURE_STATUS_INVALID)
        if fixture.fixture_status != "SCHEDULED":
            reasons.append(ReasonCode.FIXTURE_STATUS_INVALID)
        if not competition_is_allowed(fixture.competition):
            reasons.append(ReasonCode.COMPETITION_EXCLUDED)
        if (
            not fixture.identity_resolved
            or fixture.home_team_class != "SENIOR_MEN"
            or fixture.away_team_class != "SENIOR_MEN"
        ):
            reasons.append(ReasonCode.IDENTITY_CONFLICT)
        output.append(
            UniverseFixture(
                fixture=fixture,
                eligible=not reasons,
                reasons=tuple(dict.fromkeys(reasons)) or (ReasonCode.ELIGIBLE,),
            )
        )
    return tuple(output)


@dataclass(frozen=True)
class ScreenEvidence:
    fixture: UniverseFixture
    feq: float | None
    prediction_available: bool
    best_cached_edge: float | None = None
    best_cached_ev: float | None = None
    market_complete: bool = False
    blocking_warning: bool = False


@dataclass(frozen=True)
class ScreenResult:
    fixture_id: UUID
    retained: bool
    state: DecisionState
    reasons: tuple[ReasonCode, ...]
    estimated_enrichment_units: int = 0
    policy_status: str = "UNVALIDATED_HIGH_RECALL_POLICY"


@dataclass(frozen=True)
class ScreeningPolicy:
    minimum_feq: float = 40.0
    version: str = DAILY_FUNNEL_POLICY_VERSION
    validation_status: str = "UNVALIDATED_HIGH_RECALL_POLICY"


def screen_s1(
    evidence: ScreenEvidence,
    *,
    pool_mode: PoolMode = PoolMode.AUTOMATIC,
    policy: ScreeningPolicy = ScreeningPolicy(),
) -> ScreenResult:
    fixture_id = evidence.fixture.fixture.fixture_id
    if not evidence.fixture.eligible:
        return ScreenResult(fixture_id, False, DecisionState.PASS_DATA, evidence.fixture.reasons)
    if pool_mode is PoolMode.USER_SELECTED:
        return ScreenResult(
            fixture_id,
            True,
            DecisionState.WATCH,
            (ReasonCode.UNVALIDATED_HIGH_RECALL_POLICY,),
        )
    if evidence.blocking_warning or evidence.feq is None or evidence.feq < policy.minimum_feq:
        return ScreenResult(
            fixture_id,
            False,
            DecisionState.PASS_DATA,
            (ReasonCode.FEATURE_QUALITY_LOW,),
        )
    if not evidence.prediction_available:
        return ScreenResult(
            fixture_id,
            True,
            DecisionState.WATCH,
            (ReasonCode.ENRICHMENT_REQUIRED, ReasonCode.UNVALIDATED_HIGH_RECALL_POLICY),
        )
    if (
        evidence.market_complete
        and evidence.best_cached_edge is not None
        and evidence.best_cached_ev is not None
        and evidence.best_cached_edge <= 0
        and evidence.best_cached_ev <= 0
    ):
        return ScreenResult(
            fixture_id, False, DecisionState.PASS_NO_EDGE, (ReasonCode.NO_POSITIVE_EDGE,)
        )
    return ScreenResult(
        fixture_id,
        True,
        DecisionState.WATCH,
        (ReasonCode.UNVALIDATED_HIGH_RECALL_POLICY,),
    )


def screen_recall(retained_ids: set[UUID], final_candidate_ids: set[UUID]) -> float | None:
    if not final_candidate_ids:
        return None
    return len(retained_ids & final_candidate_ids) / len(final_candidate_ids)


@dataclass(frozen=True)
class ProviderBudget:
    provider: EnrichmentProvider
    used_today: int = 0
    known_remaining: int | None = None
    reserve: int = 0


@dataclass(frozen=True)
class EnrichmentNeed:
    fixture_id: UUID
    domain: str
    reason: str
    provider: EnrichmentProvider
    operation: str
    cached: bool
    estimated_units: int
    expected_monetary_cost_gbp: Decimal = Decimal("0.00")
    priority: int = 50


@dataclass(frozen=True)
class EnrichmentPlanItem:
    need: EnrichmentNeed
    status: PlanStatus
    allowed: bool
    reason_code: ReasonCode


def plan_s2_enrichment(
    survivors: set[UUID],
    needs: Iterable[EnrichmentNeed],
    budgets: dict[EnrichmentProvider, ProviderBudget],
    *,
    pool_mode: PoolMode = PoolMode.AUTOMATIC,
) -> tuple[EnrichmentPlanItem, ...]:
    planned_by_provider: dict[EnrichmentProvider, int] = {}
    output: list[EnrichmentPlanItem] = []
    for need in sorted(needs, key=lambda item: (-item.priority, str(item.fixture_id), item.domain)):
        selected = need.fixture_id in survivors or pool_mode is PoolMode.USER_SELECTED
        if not selected:
            continue
        if need.cached:
            output.append(
                EnrichmentPlanItem(need, PlanStatus.CACHE_HIT, True, ReasonCode.CACHE_HIT)
            )
            continue
        if need.expected_monetary_cost_gbp > Decimal("0.00"):
            output.append(
                EnrichmentPlanItem(
                    need, PlanStatus.BLOCKED_COST, False, ReasonCode.PAID_OPERATION_BLOCKED
                )
            )
            continue
        budget = budgets.get(need.provider)
        already = planned_by_provider.get(need.provider, 0)
        if (
            budget is not None
            and budget.known_remaining is not None
            and budget.known_remaining - already - need.estimated_units < budget.reserve
        ):
            output.append(
                EnrichmentPlanItem(need, PlanStatus.BLOCKED_QUOTA, False, ReasonCode.QUOTA_BLOCKED)
            )
            continue
        planned_by_provider[need.provider] = already + need.estimated_units
        output.append(
            EnrichmentPlanItem(need, PlanStatus.PLANNED_FREE, True, ReasonCode.ENRICHMENT_REQUIRED)
        )
    return tuple(output)


@dataclass(frozen=True)
class BAQAssessment:
    score: float
    components: dict[str, float]
    blockers: tuple[ReasonCode, ...]
    policy_version: str = BAQ_POLICY_VERSION
    weighted_score: float | None = None
    cap_reasons: tuple[ReasonCode, ...] = ()


def _validate_baq_components(components: dict[str, float]) -> None:
    if set(components) != set(BAQ_COMPONENT_KEYS):
        raise DecisionError("BAQ components must contain exactly the canonical six keys")
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or not 0 <= float(value) <= 100
        for value in components.values()
    ):
        raise DecisionError("BAQ component values must be finite numbers from 0 to 100")


def reconcile_baq(
    components: dict[str, float], blockers: tuple[ReasonCode, ...]
) -> tuple[float, float, tuple[ReasonCode, ...]]:
    """Apply the single canonical BAQ v1 aggregation and hard-cap policy."""

    _validate_baq_components(components)
    weighted = sum(
        float(components[key]) * BAQ_COMPONENT_WEIGHTS[key] for key in BAQ_COMPONENT_KEYS
    )
    score = weighted
    cap_reasons: list[ReasonCode] = []
    caps = (
        (ReasonCode.WH_NOT_CONFIRMED, 50.0),
        (ReasonCode.MARKET_STALE, 40.0),
        (ReasonCode.MARKET_MAPPING_UNRESOLVED, 0.0),
        (ReasonCode.MARKET_CONFLICTED, 60.0),
        (ReasonCode.TIMESTAMP_INTEGRITY_FAILURE, 0.0),
    )
    for reason, cap in caps:
        if reason in blockers:
            score = min(score, cap)
            cap_reasons.append(reason)
    return round(weighted, 6), round(score, 6), tuple(cap_reasons)


def assess_baq(
    *,
    evidence_state: WilliamHillEvidenceState,
    freshness_state: FreshnessState,
    completion_state: CompletionState,
    identity_valid: bool,
    consistency_state: EvidenceQualityState,
    timestamp_integrity: bool,
    overround_valid: bool,
) -> BAQAssessment:
    components = {
        "bookmaker_confirmation": 100.0
        if evidence_state is WilliamHillEvidenceState.CONFIRMED
        else 0.0,
        "quote_freshness": {FreshnessState.FRESH: 100.0, FreshnessState.AGING: 75.0}.get(
            freshness_state, 0.0
        ),
        "market_completeness": 100.0 if completion_state is CompletionState.COMPLETE else 0.0,
        "market_identity": 100.0 if identity_valid and overround_valid else 0.0,
        "provider_consistency": {
            EvidenceQualityState.CONSISTENT: 100.0,
            EvidenceQualityState.SINGLE_SOURCE: 90.0,
            EvidenceQualityState.CONFLICTED: 0.0,
            EvidenceQualityState.INCOMPLETE: 0.0,
        }[consistency_state],
        "prediction_quote_timestamp_integrity": 100.0 if timestamp_integrity else 0.0,
    }
    blockers: list[ReasonCode] = []
    if evidence_state is not WilliamHillEvidenceState.CONFIRMED:
        blockers.append(ReasonCode.WH_NOT_CONFIRMED)
    if freshness_state not in {FreshnessState.FRESH, FreshnessState.AGING}:
        blockers.append(ReasonCode.MARKET_STALE)
    if completion_state is not CompletionState.COMPLETE or not overround_valid:
        blockers.append(ReasonCode.MARKET_INCOMPLETE)
    if not identity_valid:
        blockers.append(ReasonCode.MARKET_MAPPING_UNRESOLVED)
    if consistency_state is EvidenceQualityState.CONFLICTED:
        blockers.append(ReasonCode.MARKET_CONFLICTED)
    if not timestamp_integrity:
        blockers.append(ReasonCode.TIMESTAMP_INTEGRITY_FAILURE)
    canonical_blockers = tuple(dict.fromkeys(blockers))
    weighted, score, cap_reasons = reconcile_baq(components, canonical_blockers)
    return BAQAssessment(
        score,
        components,
        canonical_blockers,
        weighted_score=weighted,
        cap_reasons=cap_reasons,
    )


@dataclass(frozen=True)
class MarketThreshold:
    minimum_feq: float = 70.0
    minimum_baq: float = 70.0
    minimum_edge: float = 0.03
    minimum_ev: float = 0.03


@dataclass(frozen=True)
class DecisionPolicy:
    thresholds: dict[Market, MarketThreshold] = field(
        default_factory=lambda: {market: MarketThreshold() for market in Market}
    )
    actionable_stages: tuple[PredictionStage, ...] = (
        PredictionStage.PRE_XI,
        PredictionStage.CONFIRMED_XI,
        PredictionStage.FINAL_PRE_KICKOFF,
    )
    status: str = "PROVISIONAL_RESEARCH_POLICY"
    version: str = DECISION_POLICY_VERSION


@dataclass(frozen=True)
class CandidateEvidence:
    fixture_id: UUID
    kickoff_at: datetime
    market: Market
    outcome: Outcome
    prediction_snapshot_id: UUID | None
    market_intelligence_snapshot_id: UUID | None
    model_probability: float | None
    market_fair_probability: float | None
    offered_odds: float | None
    edge: float | None
    expected_value: float | None
    feq: float | None
    baq: BAQAssessment
    prediction_stage: PredictionStage | None
    calibrated: bool
    production_champion_available: bool
    production_prediction_compatible: bool = True
    identity_valid: bool = True
    model_route_supported: bool = True
    blocking_warning: bool = False
    uncertainty_supported: bool = False
    model_disagreement: float | None = None
    previous_decision_id: UUID | None = None
    lineup_required: bool = False
    xi_evidence_available: bool = True
    lineup_uncertainty: float | None = None
    context_required: bool = False
    context_evidence_available: bool = True
    context_integrity_valid: bool = True
    context_uncertainty: float | None = None
    optional_weather_available: bool = False


@dataclass(frozen=True)
class DecisionSnapshot:
    id: UUID
    fixture_id: UUID
    market: Market
    outcome: Outcome
    prediction_snapshot_id: UUID | None
    market_intelligence_snapshot_id: UUID | None
    decision_policy_version: str
    mode: RunMode
    stage: FunnelStage
    prediction_stage: PredictionStage | None
    state: DecisionState
    reason_codes: tuple[ReasonCode, ...]
    robustness_tier: RobustnessTier
    feq: float | None
    baq: float
    model_probability: float | None
    market_fair_probability: float | None
    offered_odds: float | None
    edge: float | None
    expected_value: float | None
    odds_break_even: float | None
    odds_required: float | None
    primary: bool
    correlation_group: str
    rank: int | None
    rank_tier: str | None
    near_tie: bool
    previous_decision_id: UUID | None
    created_at: datetime
    content_hash: str
    baq_policy_version: str = BAQ_POLICY_VERSION
    baq_component_schema_version: str = BAQ_COMPONENT_SCHEMA_VERSION
    baq_components: dict[str, float] = field(default_factory=dict)
    baq_weighted_score: float | None = None
    baq_reason_codes: tuple[ReasonCode, ...] = ()
    baq_cap_reason_codes: tuple[ReasonCode, ...] = ()
    schema_version: str = DECISION_SNAPSHOT_SCHEMA_VERSION


def evaluate_candidate(
    evidence: CandidateEvidence,
    *,
    mode: RunMode,
    as_of: datetime,
    policy: DecisionPolicy = DecisionPolicy(),
) -> DecisionSnapshot:
    as_of = _utc(as_of)
    kickoff = _utc(evidence.kickoff_at)
    threshold = policy.thresholds[evidence.market]
    reasons: list[ReasonCode] = []
    state: DecisionState
    if as_of >= kickoff:
        state, reasons = DecisionState.EXPIRED, [ReasonCode.FIXTURE_EXPIRED]
    elif not evidence.identity_valid:
        state, reasons = DecisionState.PASS_DATA, [ReasonCode.IDENTITY_CONFLICT]
    elif not evidence.model_route_supported:
        state, reasons = DecisionState.PASS_DATA, [ReasonCode.UNSUPPORTED_MODEL_ROUTE]
    elif evidence.blocking_warning:
        state, reasons = DecisionState.PASS_DATA, [ReasonCode.BLOCKING_DATA_WARNING]
    elif not evidence.context_integrity_valid:
        state, reasons = DecisionState.PASS_DATA, [ReasonCode.CONTEXT_INTEGRITY_FAILURE]
    elif evidence.context_required and not evidence.context_evidence_available:
        state, reasons = DecisionState.WATCH, [ReasonCode.CONTEXT_EVIDENCE_REQUIRED]
    elif (
        evidence.context_required
        and evidence.context_uncertainty is not None
        and evidence.context_uncertainty > 0.5
    ):
        state, reasons = DecisionState.PASS_UNCERTAINTY, [ReasonCode.CONTEXT_UNCERTAINTY_HIGH]
    elif evidence.lineup_required and not evidence.xi_evidence_available:
        state, reasons = DecisionState.WATCH, [ReasonCode.LINEUP_EVIDENCE_REQUIRED]
    elif (
        evidence.lineup_required
        and evidence.lineup_uncertainty is not None
        and evidence.lineup_uncertainty > 0.5
    ):
        state, reasons = DecisionState.PASS_UNCERTAINTY, [ReasonCode.LINEUP_UNCERTAINTY_HIGH]
    elif evidence.model_probability is not None and not 0 < evidence.model_probability <= 1:
        state, reasons = DecisionState.PASS_DATA, [ReasonCode.INVALID_PROBABILITY]
    elif not evidence.production_prediction_compatible:
        state, reasons = DecisionState.PASS_DATA, [ReasonCode.PREDICTION_INCOMPATIBLE]
    elif evidence.prediction_snapshot_id is None:
        state, reasons = DecisionState.PASS_DATA, [ReasonCode.PREDICTION_INCOMPATIBLE]
    elif evidence.feq is None or evidence.feq < threshold.minimum_feq:
        state, reasons = DecisionState.PASS_DATA, [ReasonCode.FEATURE_QUALITY_LOW]
    elif evidence.market_intelligence_snapshot_id is None:
        state, reasons = DecisionState.PASS_MARKET, [ReasonCode.MARKET_INCOMPLETE]
    elif evidence.baq.blockers or evidence.baq.score < threshold.minimum_baq:
        state, reasons = (
            DecisionState.PASS_MARKET,
            list(evidence.baq.blockers) or [ReasonCode.MARKET_QUALITY_LOW],
        )
    elif evidence.edge is None or evidence.expected_value is None:
        state, reasons = DecisionState.WATCH, [ReasonCode.ENRICHMENT_REQUIRED]
    elif evidence.edge <= 0 or evidence.expected_value <= 0:
        state, reasons = DecisionState.PASS_NO_EDGE, [ReasonCode.NO_POSITIVE_EDGE]
    elif evidence.edge < threshold.minimum_edge:
        state, reasons = DecisionState.PASS_NO_EDGE, [ReasonCode.EDGE_BELOW_POLICY]
    elif evidence.expected_value < threshold.minimum_ev:
        state, reasons = DecisionState.PASS_NO_EDGE, [ReasonCode.EV_BELOW_POLICY]
    elif not evidence.calibrated:
        state, reasons = (
            DecisionState.PASS_UNCERTAINTY,
            [ReasonCode.INSUFFICIENT_UNCERTAINTY_EVIDENCE],
        )
    elif evidence.prediction_stage not in policy.actionable_stages:
        state, reasons = DecisionState.CANDIDATE, [ReasonCode.INSUFFICIENT_UNCERTAINTY_EVIDENCE]
    elif mode is RunMode.PRODUCTION and not evidence.production_champion_available:
        state, reasons = DecisionState.WATCH, [ReasonCode.NO_PRODUCTION_CHAMPION]
    elif mode is RunMode.SHADOW:
        state, reasons = DecisionState.CANDIDATE, [ReasonCode.SHADOW_OBSERVATIONAL_ONLY]
    else:
        state, reasons = DecisionState.ACTIONABLE, [ReasonCode.ELIGIBLE]
    robustness = RobustnessTier.R0
    if (
        evidence.edge is not None
        and evidence.expected_value is not None
        and evidence.edge > 0
        and evidence.expected_value > 0
    ):
        robustness = RobustnessTier.R1
    if (
        robustness is RobustnessTier.R1
        and evidence.calibrated
        and evidence.feq is not None
        and evidence.feq >= threshold.minimum_feq
        and evidence.baq.score >= threshold.minimum_baq
        and evidence.edge >= threshold.minimum_edge
        and evidence.expected_value >= threshold.minimum_ev
    ):
        robustness = RobustnessTier.R2
    # R3 is intentionally unavailable until rigorous predictive intervals exist.
    break_even = 1 / evidence.model_probability if evidence.model_probability else None
    required = (
        (1 + threshold.minimum_ev) / evidence.model_probability
        if evidence.model_probability
        else None
    )
    content = {
        "schema": DECISION_SNAPSHOT_SCHEMA_VERSION,
        "fixture_id": str(evidence.fixture_id),
        "market": evidence.market.value,
        "outcome": evidence.outcome.value,
        "prediction_snapshot_id": str(evidence.prediction_snapshot_id)
        if evidence.prediction_snapshot_id
        else None,
        "market_intelligence_snapshot_id": str(evidence.market_intelligence_snapshot_id)
        if evidence.market_intelligence_snapshot_id
        else None,
        "policy": policy.version,
        "mode": mode.value,
        "stage": FunnelStage.S4.value,
        "prediction_stage": evidence.prediction_stage.value if evidence.prediction_stage else None,
        "state": state.value,
        "reasons": [reason.value for reason in reasons],
        "robustness": robustness.value,
        "baq": {
            "aggregate": evidence.baq.score,
            "weighted": evidence.baq.weighted_score,
            "policy": evidence.baq.policy_version,
            "component_schema": BAQ_COMPONENT_SCHEMA_VERSION,
            "components": evidence.baq.components,
            "reasons": [reason.value for reason in evidence.baq.blockers],
            "cap_reasons": [reason.value for reason in evidence.baq.cap_reasons],
        },
        "as_of": as_of.isoformat(),
        "previous_decision_id": str(evidence.previous_decision_id)
        if evidence.previous_decision_id
        else None,
    }
    digest = _hash(content)
    return DecisionSnapshot(
        id=_id("decision", digest),
        fixture_id=evidence.fixture_id,
        market=evidence.market,
        outcome=evidence.outcome,
        prediction_snapshot_id=evidence.prediction_snapshot_id,
        market_intelligence_snapshot_id=evidence.market_intelligence_snapshot_id,
        decision_policy_version=policy.version,
        mode=mode,
        stage=FunnelStage.S4,
        prediction_stage=evidence.prediction_stage,
        state=state,
        reason_codes=tuple(dict.fromkeys(reasons)),
        robustness_tier=robustness,
        feq=evidence.feq,
        baq=evidence.baq.score,
        model_probability=evidence.model_probability,
        market_fair_probability=evidence.market_fair_probability,
        offered_odds=evidence.offered_odds,
        edge=evidence.edge,
        expected_value=evidence.expected_value,
        odds_break_even=break_even,
        odds_required=required,
        primary=False,
        correlation_group=f"fixture:{evidence.fixture_id}",
        rank=None,
        rank_tier=None,
        near_tie=False,
        previous_decision_id=evidence.previous_decision_id,
        created_at=as_of,
        content_hash=digest,
        baq_policy_version=evidence.baq.policy_version,
        baq_component_schema_version=BAQ_COMPONENT_SCHEMA_VERSION,
        baq_components=dict(evidence.baq.components),
        baq_weighted_score=evidence.baq.weighted_score,
        baq_reason_codes=evidence.baq.blockers,
        baq_cap_reason_codes=evidence.baq.cap_reasons,
    )


def withdraw_decision(
    previous: DecisionSnapshot, *, reason: ReasonCode, as_of: datetime
) -> DecisionSnapshot:
    if previous.state not in {DecisionState.CANDIDATE, DecisionState.ACTIONABLE}:
        raise DecisionError("only a candidate/actionable decision can be withdrawn")
    content = {
        "previous": str(previous.id),
        "state": "WITHDRAWN",
        "reason": reason.value,
        "as_of": _utc(as_of).isoformat(),
        "policy": previous.decision_policy_version,
    }
    digest = _hash(content)
    return replace(
        previous,
        id=_id("decision", digest),
        state=DecisionState.WITHDRAWN,
        reason_codes=(reason,),
        primary=False,
        rank=None,
        rank_tier=None,
        near_tie=False,
        previous_decision_id=previous.id,
        created_at=_utc(as_of),
        content_hash=digest,
    )


def _rank_key(item: DecisionSnapshot) -> tuple[object, ...]:
    robustness = {
        RobustnessTier.R3: 0,
        RobustnessTier.R2: 1,
        RobustnessTier.R1: 2,
        RobustnessTier.R0: 3,
    }
    stage = {
        PredictionStage.FINAL_PRE_KICKOFF.value: 0,
        PredictionStage.CONFIRMED_XI.value: 1,
        PredictionStage.PRE_XI.value: 2,
        PredictionStage.EARLY.value: 3,
    }
    return (
        robustness[item.robustness_tier],
        -item.feq if item.feq is not None else 1.0,
        -item.baq,
        -(item.expected_value or -1.0),
        -(item.edge or -1.0),
        item.market.value,
        item.outcome.value,
        str(item.fixture_id),
        stage.get(item.prediction_stage.value if item.prediction_stage else "", 4),
    )


@dataclass(frozen=True)
class RankedDecisions:
    primary: tuple[DecisionSnapshot, ...]
    secondary: tuple[DecisionSnapshot, ...]


def _with_rank_identity(item: DecisionSnapshot) -> DecisionSnapshot:
    digest = _hash(
        {
            "source_decision_hash": item.content_hash,
            "primary": item.primary,
            "rank": item.rank,
            "rank_tier": item.rank_tier,
            "near_tie": item.near_tie,
            "reason_codes": [reason.value for reason in item.reason_codes],
            "ranking_policy_version": RANKING_POLICY_VERSION,
        }
    )
    return replace(item, id=_id("ranked-decision", digest), content_hash=digest)


def rank_betting_opportunities(
    decisions: Iterable[DecisionSnapshot], *, maximum: int = MAX_PRIMARY_SELECTIONS
) -> RankedDecisions:
    if not 0 <= maximum <= MAX_PRIMARY_SELECTIONS:
        raise DecisionError("maximum must be between zero and five")
    eligible = sorted(
        (item for item in decisions if item.state is DecisionState.ACTIONABLE), key=_rank_key
    )
    primary: list[DecisionSnapshot] = []
    secondary: list[DecisionSnapshot] = []
    fixtures: set[UUID] = set()
    for item in eligible:
        if item.fixture_id in fixtures or len(primary) >= maximum:
            secondary.append(
                _with_rank_identity(
                    replace(
                        item,
                        reason_codes=item.reason_codes + (ReasonCode.SAME_FIXTURE_SECONDARY,),
                    )
                )
            )
            continue
        rank = len(primary) + 1
        near_tie = bool(primary and _rank_key(primary[-1])[:5] == _rank_key(item)[:5])
        ranked = replace(
            item,
            primary=True,
            rank=rank,
            rank_tier=f"T{1 + (rank - 1) // 2}",
            near_tie=near_tie,
            reason_codes=item.reason_codes + ((ReasonCode.NEAR_TIE,) if near_tie else ()),
        )
        primary.append(_with_rank_identity(ranked))
        fixtures.add(item.fixture_id)
    return RankedDecisions(tuple(primary), tuple(secondary))


def rank_forecast_confidence(decisions: Iterable[DecisionSnapshot]) -> tuple[DecisionSnapshot, ...]:
    return tuple(
        sorted(
            (
                item
                for item in decisions
                if item.model_probability is not None and item.feq is not None
            ),
            key=lambda item: (
                -item.feq,
                -item.baq,
                -item.model_probability,
                str(item.fixture_id),
                item.market.value,
            ),
        )
    )


@dataclass(frozen=True)
class ProviderCostSummary:
    provider: EnrichmentProvider
    used_today: int
    estimated_planned: int
    known_remaining: int | None
    reserve: int
    cache_hit_count: int
    real_request_count: int
    blocked_count: int
    monetary_cost_gbp: Decimal
    status: CostStatus


def summarize_costs(
    budgets: dict[EnrichmentProvider, ProviderBudget],
    plan: Iterable[EnrichmentPlanItem],
) -> tuple[ProviderCostSummary, ...]:
    items = tuple(plan)
    providers = sorted(set(budgets) | {item.need.provider for item in items}, key=lambda p: p.value)
    output = []
    for provider in providers:
        budget = budgets.get(provider, ProviderBudget(provider))
        provider_items = [item for item in items if item.need.provider is provider]
        planned = sum(
            item.need.estimated_units
            for item in provider_items
            if item.status is PlanStatus.PLANNED_FREE
        )
        blocked = sum(not item.allowed for item in provider_items)
        if blocked:
            status = CostStatus.BLOCKED
        elif budget.known_remaining is None:
            status = CostStatus.UNKNOWN_QUOTA
        elif budget.known_remaining - planned <= budget.reserve:
            status = CostStatus.RESERVE_PRESSURE
        else:
            status = CostStatus.OK
        output.append(
            ProviderCostSummary(
                provider,
                budget.used_today,
                planned,
                budget.known_remaining,
                budget.reserve,
                sum(item.status is PlanStatus.CACHE_HIT for item in provider_items),
                0,
                blocked,
                Decimal("0.00"),
                status,
            )
        )
    return tuple(output)


@dataclass(frozen=True)
class DailyDecisionRun:
    id: UUID
    report_date: date
    as_of: datetime
    mode: RunMode
    pool_mode: PoolMode
    s0_count: int
    s1_retained_count: int
    s2_candidate_count: int
    candidate_count: int
    actionable_count: int
    primary_count: int
    production_status: str
    content_hash: str
    schema_version: str = DECISION_RUN_SCHEMA_VERSION

    @classmethod
    def create(
        cls,
        *,
        report_date: date,
        as_of: datetime,
        mode: RunMode,
        pool_mode: PoolMode,
        s0_count: int,
        s1_retained_count: int,
        s2_candidate_count: int,
        candidate_count: int,
        actionable_count: int,
        primary_count: int,
        production_status: str,
    ) -> DailyDecisionRun:
        if primary_count > MAX_PRIMARY_SELECTIONS or primary_count > actionable_count:
            raise DecisionError("primary selection count violates maximum/actionable invariant")
        if not (
            0 <= s1_retained_count <= s0_count
            and 0 <= s2_candidate_count <= s1_retained_count
            and 0 <= candidate_count
            and 0 <= actionable_count <= candidate_count
        ):
            raise DecisionError("daily funnel counts are inconsistent")
        payload = {
            "schema": DECISION_RUN_SCHEMA_VERSION,
            "report_date": report_date.isoformat(),
            "as_of": _utc(as_of).isoformat(),
            "mode": mode.value,
            "pool_mode": pool_mode.value,
            "counts": [
                s0_count,
                s1_retained_count,
                s2_candidate_count,
                candidate_count,
                actionable_count,
                primary_count,
            ],
            "production_status": production_status,
            "versions": [
                DAILY_FUNNEL_POLICY_VERSION,
                DECISION_POLICY_VERSION,
                RANKING_POLICY_VERSION,
                COST_PLANNING_POLICY_VERSION,
            ],
        }
        digest = _hash(payload)
        return cls(
            _id("daily-run", digest),
            report_date,
            _utc(as_of),
            mode,
            pool_mode,
            s0_count,
            s1_retained_count,
            s2_candidate_count,
            candidate_count,
            actionable_count,
            primary_count,
            production_status,
            digest,
        )


@dataclass(frozen=True)
class DailyPipelineResult:
    run: DailyDecisionRun
    universe: tuple[UniverseFixture, ...]
    screens: tuple[ScreenResult, ...]
    enrichment_plan: tuple[EnrichmentPlanItem, ...]
    decisions: tuple[DecisionSnapshot, ...]
    betting_ranking: RankedDecisions
    forecast_ranking: tuple[DecisionSnapshot, ...]
    cost_summaries: tuple[ProviderCostSummary, ...]


def run_daily_pipeline(
    *,
    report_date: date,
    as_of: datetime,
    mode: RunMode,
    pool_mode: PoolMode,
    fixtures: Iterable[FixtureUniverseInput],
    screen_evidence: dict[UUID, ScreenEvidence],
    enrichment_needs: Iterable[EnrichmentNeed],
    candidate_evidence: Iterable[CandidateEvidence],
    budgets: dict[EnrichmentProvider, ProviderBudget],
    production_champion_available: bool = False,
) -> DailyPipelineResult:
    """Run S0-S4 without transport or hidden wall-clock state."""

    universe = build_s0_universe(fixtures, report_date=report_date)
    screens = tuple(
        screen_s1(screen_evidence[item.fixture.fixture_id], pool_mode=pool_mode)
        for item in universe
        if item.fixture.fixture_id in screen_evidence
    )
    survivor_ids = {item.fixture_id for item in screens if item.retained}
    plan = plan_s2_enrichment(survivor_ids, enrichment_needs, budgets, pool_mode=pool_mode)
    candidate_inputs = tuple(candidate_evidence)
    decisions = tuple(
        evaluate_candidate(
            replace(
                item,
                production_champion_available=production_champion_available,
            )
            if mode is RunMode.PRODUCTION
            else item,
            mode=mode,
            as_of=as_of,
        )
        for item in sorted(
            candidate_inputs,
            key=lambda evidence: (
                str(evidence.fixture_id),
                evidence.market.value,
                evidence.outcome.value,
            ),
        )
        if item.fixture_id in survivor_ids or pool_mode is PoolMode.USER_SELECTED
    )
    betting = rank_betting_opportunities(decisions)
    forecast = rank_forecast_confidence(decisions)
    actionable_count = sum(item.state is DecisionState.ACTIONABLE for item in decisions)
    production_status = (
        "NO_PRODUCTION_CHAMPION"
        if mode is RunMode.PRODUCTION and not production_champion_available
        else "CHAMPION_AVAILABLE"
        if mode is RunMode.PRODUCTION
        else "NON_PRODUCTION"
    )
    run = DailyDecisionRun.create(
        report_date=report_date,
        as_of=as_of,
        mode=mode,
        pool_mode=pool_mode,
        s0_count=sum(item.eligible for item in universe),
        s1_retained_count=len(survivor_ids),
        s2_candidate_count=len({item.need.fixture_id for item in plan}),
        candidate_count=len(decisions),
        actionable_count=actionable_count,
        primary_count=len(betting.primary),
        production_status=production_status,
    )
    return DailyPipelineResult(
        run,
        universe,
        screens,
        plan,
        decisions,
        betting,
        forecast,
        summarize_costs(budgets, plan),
    )


class DecisionService:
    """Append-only PostgreSQL persistence for M9 decisions and cost plans."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self.connection = connection

    def persist_run(self, run: DailyDecisionRun) -> DailyDecisionRun:
        persisted, _ = self.persist_run_with_status(run)
        return persisted

    def persist_run_with_status(self, run: DailyDecisionRun) -> tuple[DailyDecisionRun, bool]:
        """Persist one immutable daily run and report whether this call inserted it."""
        inserted = self.connection.execute(
            """INSERT INTO daily_decision_runs (
                id, schema_version, report_date, as_of, mode, pool_mode, s0_count,
                s1_retained_count, s2_candidate_count, candidate_count, actionable_count,
                primary_count, production_status, daily_funnel_policy_version,
                decision_policy_version, ranking_policy_version, cost_policy_version, content_hash
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (content_hash) DO NOTHING""",
            (
                run.id,
                run.schema_version,
                run.report_date,
                run.as_of,
                run.mode.value,
                run.pool_mode.value,
                run.s0_count,
                run.s1_retained_count,
                run.s2_candidate_count,
                run.candidate_count,
                run.actionable_count,
                run.primary_count,
                run.production_status,
                DAILY_FUNNEL_POLICY_VERSION,
                DECISION_POLICY_VERSION,
                RANKING_POLICY_VERSION,
                COST_PLANNING_POLICY_VERSION,
                run.content_hash,
            ),
        ).rowcount
        return run, inserted == 1

    def persist_decision(self, run_id: UUID, decision: DecisionSnapshot) -> DecisionSnapshot:
        persisted, _ = self.persist_decision_with_status(run_id, decision)
        return persisted

    def persist_decision_with_status(
        self, run_id: UUID, decision: DecisionSnapshot
    ) -> tuple[DecisionSnapshot, bool]:
        """Persist one immutable decision and report whether this call inserted it."""
        query, parameters = self._decision_insert(run_id, decision)
        inserted = self.connection.execute(query, parameters).fetchone()
        if inserted is None:
            stored = self.connection.execute(
                """SELECT id, baq, baq_policy_version, baq_component_schema_version,
                          baq_components, baq_weighted_score, baq_reason_codes,
                          baq_cap_reason_codes
                   FROM decision_snapshots WHERE content_hash=%s""",
                (decision.content_hash,),
            ).fetchone()
            expected = (
                decision.id,
                Decimal(str(decision.baq)),
                decision.baq_policy_version,
                decision.baq_component_schema_version,
                decision.baq_components,
                Decimal(str(decision.baq_weighted_score)),
                [reason.value for reason in decision.baq_reason_codes],
                [reason.value for reason in decision.baq_cap_reason_codes],
            )
            if stored != expected:
                raise DecisionError("conflicting BAQ evidence for immutable decision snapshot")
        return decision, inserted is not None

    def persist_decisions_with_status(
        self, run_id: UUID, decisions: Iterable[DecisionSnapshot]
    ) -> int:
        """Bounded bulk insert using the same BAQ validation and immutable hashes."""
        batch = tuple(decisions)
        if not batch:
            return 0
        if len(batch) > 112:
            raise DecisionError("decision batch exceeds 16 fixtures x 7 outcomes")
        statements = [self._decision_insert(run_id, decision) for decision in batch]
        prefix, values = statements[0][0].split("VALUES", 1)
        row, conflict = values.split("ON CONFLICT", 1)
        query = prefix + "VALUES " + ",".join([row.strip()] * len(batch))
        query += " ON CONFLICT " + conflict
        parameters = tuple(value for _, values in statements for value in values)
        inserted = {value[0] for value in self.connection.execute(query, parameters).fetchall()}
        for decision in batch:
            if decision.id not in inserted:
                # Preserve the existing conflict/legacy BAQ reconciliation check.
                self.persist_decision_with_status(run_id, decision)
        return len(inserted)

    def _decision_insert(self, run_id: UUID, decision: DecisionSnapshot) -> tuple[str, tuple]:
        if decision.baq_policy_version != BAQ_POLICY_VERSION:
            raise DecisionError("unsupported BAQ policy version")
        if decision.baq_component_schema_version != BAQ_COMPONENT_SCHEMA_VERSION:
            raise DecisionError("unsupported BAQ component schema version")
        weighted, score, cap_reasons = reconcile_baq(
            decision.baq_components, decision.baq_reason_codes
        )
        if decision.baq_weighted_score is None or not math.isclose(
            decision.baq_weighted_score, weighted, abs_tol=1e-6
        ):
            raise DecisionError("persisted BAQ weighted score does not reconcile")
        if not math.isclose(decision.baq, score, abs_tol=1e-6):
            raise DecisionError("persisted BAQ aggregate does not reconcile")
        if decision.baq_cap_reason_codes != cap_reasons:
            raise DecisionError("persisted BAQ cap metadata does not reconcile")
        return (
            """INSERT INTO decision_snapshots (
                id, run_id, schema_version, fixture_id, market, outcome,
                prediction_snapshot_id, market_intelligence_snapshot_id,
                decision_policy_version, mode, stage, state, reason_codes, robustness_tier,
                prediction_stage,
                feq, baq, model_probability, market_fair_probability, offered_odds, edge,
                expected_value, odds_break_even, odds_required, is_primary, correlation_group,
                rank, rank_tier, near_tie, previous_decision_id, decided_at, content_hash,
                baq_component_status, baq_policy_version, baq_component_schema_version,
                baq_components, baq_weighted_score, baq_reason_codes, baq_cap_reason_codes
            ) VALUES (
                %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                'COMPONENT_AWARE',%s,%s,%s,%s,%s,%s
            )
            ON CONFLICT (content_hash) DO NOTHING
            RETURNING id""",
            (
                decision.id,
                run_id,
                decision.schema_version,
                decision.fixture_id,
                decision.market.value,
                decision.outcome.value,
                decision.prediction_snapshot_id,
                decision.market_intelligence_snapshot_id,
                decision.decision_policy_version,
                decision.mode.value,
                decision.stage.value,
                decision.state.value,
                Jsonb([reason.value for reason in decision.reason_codes]),
                decision.robustness_tier.value,
                decision.prediction_stage.value if decision.prediction_stage else None,
                decision.feq,
                decision.baq,
                decision.model_probability,
                decision.market_fair_probability,
                decision.offered_odds,
                decision.edge,
                decision.expected_value,
                decision.odds_break_even,
                decision.odds_required,
                decision.primary,
                decision.correlation_group,
                decision.rank,
                decision.rank_tier,
                decision.near_tie,
                decision.previous_decision_id,
                decision.created_at,
                decision.content_hash,
                decision.baq_policy_version,
                decision.baq_component_schema_version,
                Jsonb(decision.baq_components),
                decision.baq_weighted_score,
                Jsonb([reason.value for reason in decision.baq_reason_codes]),
                Jsonb([reason.value for reason in decision.baq_cap_reason_codes]),
            ),
        )

    def persist_cost_summary(self, run_id: UUID, summary: ProviderCostSummary) -> None:
        digest = _hash({"run": str(run_id), "provider": summary.provider.value, "summary": summary})
        self.connection.execute(
            """INSERT INTO decision_cost_summaries (
                id, run_id, provider, used_today, estimated_planned, known_remaining,
                reserve, cache_hit_count, real_request_count, blocked_count,
                monetary_cost_gbp, status, cost_policy_version, content_hash
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (content_hash) DO NOTHING""",
            (
                _id("cost-summary", digest),
                run_id,
                summary.provider.value,
                summary.used_today,
                summary.estimated_planned,
                summary.known_remaining,
                summary.reserve,
                summary.cache_hit_count,
                summary.real_request_count,
                summary.blocked_count,
                summary.monetary_cost_gbp,
                summary.status.value,
                COST_PLANNING_POLICY_VERSION,
                digest,
            ),
        )


def dry_run_report(*, report_date: date, mode: RunMode, as_of: datetime) -> dict[str, object]:
    return {
        "date": report_date.isoformat(),
        "as_of": _utc(as_of).isoformat(),
        "mode": mode.value,
        "acquisition_mode": "FREE_ONLY",
        "paid_operation": "NO_AUTOMATIC_PAID_OPERATION",
        "s0_fixture_count": 0,
        "s1_retained_count": 0,
        "s2_planned_enrichment": [],
        "estimated_provider_units": 0,
        "expected_cost_gbp": "0.00",
        "reserve_state": "UNCHANGED",
        "expected_decision_candidates": 0,
        "production_status": "NO_PRODUCTION_CHAMPION"
        if mode is RunMode.PRODUCTION
        else "NON_PRODUCTION",
        "actionable_primary_count": 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Network-free ElevenVector M9 daily planner")
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument(
        "--mode", choices=[item.value.lower() for item in RunMode], default="production"
    )
    parser.add_argument("--dry-run", action="store_true", required=True)
    args = parser.parse_args(argv)
    mode = RunMode(args.mode.upper())
    as_of = datetime.combine(args.date, datetime.min.time(), tzinfo=UTC)
    print(
        json.dumps(
            dry_run_report(report_date=args.date, mode=mode, as_of=as_of), indent=2, sort_keys=True
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
