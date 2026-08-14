"""M8 William Hill market evidence, de-vig and intrinsic comparison.

This module consumes M2 acquisition results and immutable M7 prediction
snapshots.  It does not make HTTP requests, read credentials, select bets, rank
fixtures, or mutate intrinsic football probabilities.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid5

from .acquisition import AcquisitionResult, AcquisitionStatus

if TYPE_CHECKING:
    import psycopg

    from .registry import PredictionSnapshot, ProductionRegistryStatus

BOOKMAKER = "WILLIAM_HILL"
MARKET_QUOTE_SCHEMA_VERSION = "market-quote-v1.0.0"
WILLIAM_HILL_EVIDENCE_SCHEMA_VERSION = "william-hill-evidence-v1.0.0"
MARKET_SNAPSHOT_SCHEMA_VERSION = "market-snapshot-v1.0.0"
MARKET_INTELLIGENCE_SCHEMA_VERSION = "market-intelligence-v1.0.0"
DEVIG_VERSION = "proportional-devig-v1.0.0"
MARKET_FRESHNESS_POLICY_VERSION = "market-freshness-v1.0.0"
PROVIDER_MARKET_NORMALIZATION_POLICY_VERSION = "provider-market-normalization-v1.0.0"
MARKET_CONSISTENCY_POLICY_VERSION = "market-consistency-v1.0.0"
MARKET_ROUTING_POLICY_VERSION = "market-routing-v1.0.0"
MARKET_NAMESPACE = UUID("57e285b5-788d-5cc3-b6d7-a0e50cde36d2")
PROBABILITY_TOLERANCE = 1e-10


class MarketError(ValueError):
    """An explicit M8 market boundary failure."""


class IdentityError(MarketError):
    """Provider evidence cannot be attached safely to a canonical fixture."""


class Market(StrEnum):
    MATCH_RESULT_1X2 = "MATCH_RESULT_1X2"
    BTTS = "BTTS"
    TOTAL_GOALS_2_5 = "TOTAL_GOALS_2_5"


class Outcome(StrEnum):
    HOME = "HOME"
    DRAW = "DRAW"
    AWAY = "AWAY"
    YES = "YES"
    NO = "NO"
    OVER = "OVER"
    UNDER = "UNDER"


class SourceProvider(StrEnum):
    ODDS_API_IO = "ODDS_API_IO"
    THE_ODDS_API = "THE_ODDS_API"

    @property
    def acquisition_name(self) -> str:
        return self.value.lower()


class WilliamHillEvidenceState(StrEnum):
    CONFIRMED = "WH_CONFIRMED"
    ASSUMED = "WH_ASSUMED"
    UNAVAILABLE = "WH_UNAVAILABLE"


class EvidenceScope(StrEnum):
    FIXTURE = "FIXTURE"
    MARKET = "MARKET"


class ProviderTimestampState(StrEnum):
    PRESENT = "PRESENT"
    ABSENT = "ABSENT"


class CompletionState(StrEnum):
    COMPLETE = "COMPLETE"
    INCOMPLETE = "INCOMPLETE"


class FreshnessState(StrEnum):
    FRESH = "FRESH"
    AGING = "AGING"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class OverroundState(StrEnum):
    NORMAL = "NORMAL"
    NEGATIVE = "NEGATIVE"
    EXTREME = "EXTREME"
    UNAVAILABLE = "UNAVAILABLE"


class EvidenceQualityState(StrEnum):
    SINGLE_SOURCE = "SINGLE_SOURCE"
    CONSISTENT = "CONSISTENT"
    CONFLICTED = "CONFLICTED"
    INCOMPLETE = "INCOMPLETE"


class ProbabilitySource(StrEnum):
    RAW = "RAW"
    CALIBRATED = "CALIBRATED"
    NONE = "NONE"


class ComparisonScope(StrEnum):
    PRODUCTION = "PRODUCTION"
    SHADOW = "SHADOW"
    RESEARCH = "RESEARCH"
    NON_PRODUCTION = "NON_PRODUCTION"
    MARKET_ONLY = "MARKET_ONLY"


class ComparisonState(StrEnum):
    AVAILABLE = "COMPARISON_AVAILABLE"
    NO_CHAMPION = "NO_CHAMPION"
    NO_COMPATIBLE_PREDICTION = "NO_COMPATIBLE_PREDICTION"
    INCOMPLETE_MARKET = "INCOMPLETE_MARKET"
    CONFLICTED_MARKET = "CONFLICTED_MARKET"


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise MarketError("market timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _content_hash(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode()).hexdigest()


def _content_id(kind: str, digest: str) -> UUID:
    return uuid5(MARKET_NAMESPACE, f"{kind}:{digest}")


def _json_value(value: object) -> object:
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return _utc(value).isoformat()
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    return value


def _enum_value(value: object) -> str:
    return str(getattr(value, "value", value))


def _jsonb(value: object) -> object:
    from psycopg.types.json import Jsonb

    return Jsonb(value)


def _validate_odds(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MarketError("decimal odds must be a numeric value")
    result = float(value)
    if not math.isfinite(result) or result <= 1.0:
        raise MarketError("decimal odds must be finite and greater than 1.0")
    return result


def _provider_decimal_odds(value: object) -> float | None:
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    try:
        return _validate_odds(value)
    except MarketError:
        return None


def _market_line(market: Market) -> float | None:
    return 2.5 if market is Market.TOTAL_GOALS_2_5 else None


def expected_outcomes(market: Market) -> tuple[Outcome, ...]:
    return {
        Market.MATCH_RESULT_1X2: (Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        Market.BTTS: (Outcome.YES, Outcome.NO),
        Market.TOTAL_GOALS_2_5: (Outcome.OVER, Outcome.UNDER),
    }[market]


@dataclass(frozen=True)
class CanonicalFixtureIdentity:
    fixture_id: UUID
    competition_id: UUID
    home_team_id: UUID
    away_team_id: UUID
    home_team_name: str
    away_team_name: str
    kickoff_at: datetime


@dataclass(frozen=True)
class VerifiedFixtureMapping:
    id: UUID
    provider: SourceProvider
    provider_event_id: str
    fixture_id: UUID
    mapping_state: str = "VERIFIED"


@dataclass(frozen=True)
class ProviderEventIdentity:
    provider: SourceProvider
    provider_event_id: str
    competition_id: UUID
    home_team_id: UUID
    away_team_id: UUID
    home_team_name: str
    away_team_name: str
    kickoff_at: datetime


@dataclass(frozen=True)
class ReconciledMarketContext:
    fixture: CanonicalFixtureIdentity
    mapping: VerifiedFixtureMapping


def reconcile_provider_event(
    fixture: CanonicalFixtureIdentity,
    mapping: VerifiedFixtureMapping,
    event: ProviderEventIdentity,
    *,
    kickoff_tolerance: timedelta = timedelta(minutes=10),
) -> ReconciledMarketContext:
    """Require exact competition/team orientation and a verified provider mapping."""

    if mapping.mapping_state != "VERIFIED":
        raise IdentityError("provider fixture mapping is not VERIFIED")
    if (
        mapping.provider is not event.provider
        or mapping.provider_event_id != event.provider_event_id
    ):
        raise IdentityError("provider event ID does not match the verified mapping")
    if mapping.fixture_id != fixture.fixture_id:
        raise IdentityError("provider mapping belongs to another canonical fixture")
    if event.competition_id != fixture.competition_id:
        raise IdentityError("provider competition does not match canonical competition")
    if event.home_team_id != fixture.home_team_id or event.away_team_id != fixture.away_team_id:
        raise IdentityError("provider home/away orientation does not match canonical fixture")
    if (
        event.home_team_name != fixture.home_team_name
        or event.away_team_name != fixture.away_team_name
    ):
        raise IdentityError("provider team identity is not an exact canonical match")
    if abs(_utc(event.kickoff_at) - _utc(fixture.kickoff_at)) > kickoff_tolerance:
        raise IdentityError("provider kickoff is outside the controlled tolerance")
    return ReconciledMarketContext(fixture, mapping)


@dataclass(frozen=True)
class WilliamHillEvidenceObservation:
    id: UUID
    fixture_id: UUID
    scope: EvidenceScope
    market: Market | None
    state: WilliamHillEvidenceState
    reason_code: str
    source_provider: SourceProvider | None
    provider_event_id: str | None
    provider_fixture_mapping_id: UUID | None
    explicit_unavailability: bool
    reliable_live_evidence: bool
    provider_updated_at: datetime | None
    observed_at: datetime
    retrieved_at: datetime
    content_hash: str
    evidence_schema_version: str = WILLIAM_HILL_EVIDENCE_SCHEMA_VERSION

    @classmethod
    def create(
        cls,
        *,
        fixture_id: UUID,
        scope: EvidenceScope,
        market: Market | None,
        state: WilliamHillEvidenceState,
        reason_code: str,
        observed_at: datetime,
        retrieved_at: datetime,
        source_provider: SourceProvider | None = None,
        provider_event_id: str | None = None,
        provider_fixture_mapping_id: UUID | None = None,
        provider_updated_at: datetime | None = None,
        explicit_unavailability: bool = False,
        reliable_live_evidence: bool = False,
    ) -> WilliamHillEvidenceObservation:
        if (scope is EvidenceScope.MARKET) != (market is not None):
            raise MarketError(
                "fixture evidence must omit market and market evidence must include it"
            )
        if not reason_code.strip():
            raise MarketError("evidence reason_code must be non-empty")
        if state is WilliamHillEvidenceState.UNAVAILABLE and not (
            explicit_unavailability and reliable_live_evidence
        ):
            raise MarketError("WH_UNAVAILABLE requires explicit reliable live evidence")
        if state is not WilliamHillEvidenceState.ASSUMED and (
            source_provider is None
            or provider_event_id is None
            or provider_fixture_mapping_id is None
        ):
            raise MarketError("confirmed/unavailable evidence requires exact provider provenance")
        observed = _utc(observed_at)
        retrieved = _utc(retrieved_at)
        if retrieved < observed:
            raise MarketError("retrieved_at cannot precede observed_at")
        content = {
            "schema": WILLIAM_HILL_EVIDENCE_SCHEMA_VERSION,
            "fixture_id": str(fixture_id),
            "scope": scope.value,
            "market": market.value if market else None,
            "state": state.value,
            "reason_code": reason_code,
            "source_provider": source_provider.value if source_provider else None,
            "provider_event_id": provider_event_id,
            "provider_fixture_mapping_id": (
                str(provider_fixture_mapping_id) if provider_fixture_mapping_id else None
            ),
            "explicit_unavailability": explicit_unavailability,
            "reliable_live_evidence": reliable_live_evidence,
            "provider_updated_at": _utc(provider_updated_at).isoformat()
            if provider_updated_at
            else None,
            "observed_at": observed.isoformat(),
            "retrieved_at": retrieved.isoformat(),
        }
        digest = _content_hash(content)
        return cls(
            id=_content_id("wh-evidence", digest),
            fixture_id=fixture_id,
            scope=scope,
            market=market,
            state=state,
            reason_code=reason_code,
            source_provider=source_provider,
            provider_event_id=provider_event_id,
            provider_fixture_mapping_id=provider_fixture_mapping_id,
            explicit_unavailability=explicit_unavailability,
            reliable_live_evidence=reliable_live_evidence,
            provider_updated_at=_utc(provider_updated_at) if provider_updated_at else None,
            observed_at=observed,
            retrieved_at=retrieved,
            content_hash=digest,
        )


@dataclass(frozen=True)
class MarketQuoteObservation:
    id: UUID
    fixture_id: UUID
    market: Market
    line: float | None
    outcome: Outcome
    decimal_odds: float
    raw_implied_probability: float
    source_provider: SourceProvider
    provider_event_id: str
    provider_bookmaker_id: str
    provider_market_key: str
    provider_fixture_mapping_id: UUID
    provider_updated_at: datetime | None
    provider_timestamp_state: ProviderTimestampState
    observed_at: datetime
    retrieved_at: datetime
    evidence_observation_id: UUID
    evidence_state: WilliamHillEvidenceState
    quote_hash: str
    provider_request_id: UUID | None = None
    usage_operation_id: UUID | None = None
    bookmaker: str = BOOKMAKER
    quote_schema_version: str = MARKET_QUOTE_SCHEMA_VERSION
    normalization_policy_version: str = PROVIDER_MARKET_NORMALIZATION_POLICY_VERSION

    @classmethod
    def create(
        cls,
        *,
        context: ReconciledMarketContext,
        market: Market,
        outcome: Outcome,
        decimal_odds: object,
        provider_bookmaker_id: str,
        provider_market_key: str,
        evidence_observation_id: UUID,
        observed_at: datetime,
        retrieved_at: datetime,
        provider_updated_at: datetime | None = None,
        provider_request_id: UUID | None = None,
        usage_operation_id: UUID | None = None,
    ) -> MarketQuoteObservation:
        if outcome not in expected_outcomes(market):
            raise MarketError(f"{outcome.value} is not valid for {market.value}")
        if not provider_bookmaker_id.strip() or not provider_market_key.strip():
            raise MarketError("provider bookmaker and market identities are required")
        odds = _validate_odds(decimal_odds)
        observed = _utc(observed_at)
        retrieved = _utc(retrieved_at)
        if retrieved < observed:
            raise MarketError("retrieved_at cannot precede observed_at")
        content = {
            "schema": MARKET_QUOTE_SCHEMA_VERSION,
            "normalization_policy_version": PROVIDER_MARKET_NORMALIZATION_POLICY_VERSION,
            "fixture_id": str(context.fixture.fixture_id),
            "bookmaker": BOOKMAKER,
            "market": market.value,
            "line": _market_line(market),
            "outcome": outcome.value,
            "decimal_odds": odds,
            "source_provider": context.mapping.provider.value,
            "provider_event_id": context.mapping.provider_event_id,
            "provider_bookmaker_id": provider_bookmaker_id,
            "provider_market_key": provider_market_key,
            "provider_fixture_mapping_id": str(context.mapping.id),
            "provider_updated_at": _utc(provider_updated_at).isoformat()
            if provider_updated_at
            else None,
            "observed_at": observed.isoformat(),
            "retrieved_at": retrieved.isoformat(),
            "evidence_observation_id": str(evidence_observation_id),
            "provider_request_id": str(provider_request_id) if provider_request_id else None,
            "usage_operation_id": str(usage_operation_id) if usage_operation_id else None,
        }
        digest = _content_hash(content)
        return cls(
            id=_content_id("quote", digest),
            fixture_id=context.fixture.fixture_id,
            market=market,
            line=_market_line(market),
            outcome=outcome,
            decimal_odds=odds,
            raw_implied_probability=1.0 / odds,
            source_provider=context.mapping.provider,
            provider_event_id=context.mapping.provider_event_id,
            provider_bookmaker_id=provider_bookmaker_id,
            provider_market_key=provider_market_key,
            provider_fixture_mapping_id=context.mapping.id,
            provider_updated_at=_utc(provider_updated_at) if provider_updated_at else None,
            provider_timestamp_state=(
                ProviderTimestampState.PRESENT
                if provider_updated_at
                else ProviderTimestampState.ABSENT
            ),
            observed_at=observed,
            retrieved_at=retrieved,
            evidence_observation_id=evidence_observation_id,
            evidence_state=WilliamHillEvidenceState.CONFIRMED,
            quote_hash=digest,
            provider_request_id=provider_request_id,
            usage_operation_id=usage_operation_id,
        )


@dataclass(frozen=True)
class DevigResult:
    raw_implied_probabilities: dict[Outcome, float]
    overround: float
    fair_probabilities: dict[Outcome, float]
    method: str = "PROPORTIONAL"
    version: str = DEVIG_VERSION


def proportional_devig(prices: dict[Outcome, object], market: Market) -> DevigResult:
    expected = expected_outcomes(market)
    if set(prices) != set(expected):
        raise MarketError("complete exact market outcomes are required for de-vig")
    raw = {outcome: 1.0 / _validate_odds(prices[outcome]) for outcome in expected}
    total = math.fsum(raw.values())
    if not math.isfinite(total) or total <= 0:
        raise MarketError("implied-probability sum is invalid")
    fair = {outcome: raw[outcome] / total for outcome in expected}
    if abs(math.fsum(fair.values()) - 1.0) > PROBABILITY_TOLERANCE:
        raise MarketError("de-vigged probabilities do not form a simplex")
    return DevigResult(raw, total - 1.0, fair)


@dataclass(frozen=True)
class FreshnessPolicy:
    version: str = MARKET_FRESHNESS_POLICY_VERSION
    far_ttl: timedelta = timedelta(hours=6)
    day_ttl: timedelta = timedelta(hours=2)
    near_ttl: timedelta = timedelta(hours=1)
    final_hour_ttl: timedelta = timedelta(minutes=30)

    def classify(
        self,
        *,
        as_of: datetime,
        kickoff_at: datetime,
        provider_updated_at: datetime | None,
        retrieved_at: datetime | None,
    ) -> FreshnessState:
        current = _utc(as_of)
        source_time = provider_updated_at or retrieved_at
        if source_time is None:
            return FreshnessState.UNKNOWN
        source = _utc(source_time)
        if source > current:
            return FreshnessState.UNKNOWN
        to_kickoff = _utc(kickoff_at) - current
        if to_kickoff > timedelta(hours=24):
            ttl = self.far_ttl
        elif to_kickoff > timedelta(hours=6):
            ttl = self.day_ttl
        elif to_kickoff > timedelta(hours=1):
            ttl = self.near_ttl
        else:
            ttl = self.final_hour_ttl
        age = current - source
        if age <= ttl / 2:
            return FreshnessState.FRESH
        if age <= ttl:
            return FreshnessState.AGING
        return FreshnessState.STALE


@dataclass(frozen=True)
class OverroundPolicy:
    version: str = DEVIG_VERSION
    negative_threshold: float = 0.0
    extreme_threshold: float = 0.25
    hard_lower_bound: float = -0.20
    hard_upper_bound: float = 0.60

    def classify(self, overround: float) -> OverroundState:
        if not math.isfinite(overround):
            raise MarketError("overround must be finite")
        if overround < self.hard_lower_bound or overround > self.hard_upper_bound:
            raise MarketError("pathological overround exceeds versioned safety bounds")
        if overround < self.negative_threshold:
            return OverroundState.NEGATIVE
        if overround > self.extreme_threshold:
            return OverroundState.EXTREME
        return OverroundState.NORMAL


@dataclass(frozen=True)
class MarketSnapshot:
    id: UUID
    fixture_id: UUID
    market: Market
    line: float | None
    source_provider: SourceProvider
    provider_event_id: str
    quotes: dict[Outcome, MarketQuoteObservation]
    completion_state: CompletionState
    evidence_state: WilliamHillEvidenceState
    raw_implied_probabilities: dict[Outcome, float] | None
    overround: float | None
    fair_probabilities: dict[Outcome, float] | None
    devig_method: str | None
    devig_version: str | None
    overround_state: OverroundState
    freshness_state: FreshnessState
    evidence_quality_state: EvidenceQualityState
    provider_updated_at: datetime | None
    observed_at: datetime
    retrieved_at: datetime
    content_hash: str
    bookmaker: str = BOOKMAKER
    market_snapshot_schema_version: str = MARKET_SNAPSHOT_SCHEMA_VERSION
    freshness_policy_version: str = MARKET_FRESHNESS_POLICY_VERSION

    @classmethod
    def create(
        cls,
        *,
        fixture: CanonicalFixtureIdentity,
        market: Market,
        quotes: tuple[MarketQuoteObservation, ...],
        as_of: datetime,
        quality: EvidenceQualityState | None = None,
        freshness_policy: FreshnessPolicy = FreshnessPolicy(),
        overround_policy: OverroundPolicy = OverroundPolicy(),
    ) -> MarketSnapshot:
        if not quotes:
            raise MarketError("a market snapshot requires at least one quote observation")
        by_outcome: dict[Outcome, MarketQuoteObservation] = {}
        first = quotes[0]
        for quote in quotes:
            if quote.fixture_id != fixture.fixture_id or quote.market is not market:
                raise MarketError("all quotes must belong to the snapshot fixture and market")
            if (
                quote.source_provider is not first.source_provider
                or quote.provider_event_id != first.provider_event_id
                or quote.line != _market_line(market)
                or quote.provider_updated_at != first.provider_updated_at
                or quote.observed_at != first.observed_at
                or quote.retrieved_at != first.retrieved_at
            ):
                raise MarketError("market snapshot quotes must form one coherent provider state")
            if quote.outcome in by_outcome:
                raise MarketError("duplicate outcome in market snapshot")
            by_outcome[quote.outcome] = quote
        complete = set(by_outcome) == set(expected_outcomes(market))
        provider_updated = max(
            (quote.provider_updated_at for quote in quotes if quote.provider_updated_at),
            default=None,
        )
        observed = max(quote.observed_at for quote in quotes)
        retrieved = max(quote.retrieved_at for quote in quotes)
        freshness = freshness_policy.classify(
            as_of=as_of,
            kickoff_at=fixture.kickoff_at,
            provider_updated_at=provider_updated,
            retrieved_at=retrieved,
        )
        devig: DevigResult | None = None
        overround_state = OverroundState.UNAVAILABLE
        if complete:
            devig = proportional_devig(
                {
                    outcome: by_outcome[outcome].decimal_odds
                    for outcome in expected_outcomes(market)
                },
                market,
            )
            overround_state = overround_policy.classify(devig.overround)
        evidence_quality = quality or (
            EvidenceQualityState.SINGLE_SOURCE if complete else EvidenceQualityState.INCOMPLETE
        )
        content = {
            "schema": MARKET_SNAPSHOT_SCHEMA_VERSION,
            "fixture_id": str(fixture.fixture_id),
            "market": market.value,
            "line": _market_line(market),
            "source_provider": first.source_provider.value,
            "provider_event_id": first.provider_event_id,
            "quote_ids": {
                outcome.value: str(quote.id)
                for outcome, quote in sorted(by_outcome.items(), key=lambda item: item[0].value)
            },
            "completion_state": (
                CompletionState.COMPLETE.value if complete else CompletionState.INCOMPLETE.value
            ),
            "raw_implied_probabilities": _json_value(devig.raw_implied_probabilities)
            if devig
            else None,
            "overround": devig.overround if devig else None,
            "fair_probabilities": _json_value(devig.fair_probabilities) if devig else None,
            "devig_version": devig.version if devig else None,
            "overround_state": overround_state.value,
            "freshness_state": freshness.value,
            "freshness_policy_version": freshness_policy.version,
            "evidence_quality_state": evidence_quality.value,
            "provider_updated_at": provider_updated.isoformat() if provider_updated else None,
            "observed_at": observed.isoformat(),
            "retrieved_at": retrieved.isoformat(),
        }
        digest = _content_hash(content)
        return cls(
            id=_content_id("market-snapshot", digest),
            fixture_id=fixture.fixture_id,
            market=market,
            line=_market_line(market),
            source_provider=first.source_provider,
            provider_event_id=first.provider_event_id,
            quotes=by_outcome,
            completion_state=(CompletionState.COMPLETE if complete else CompletionState.INCOMPLETE),
            evidence_state=WilliamHillEvidenceState.CONFIRMED,
            raw_implied_probabilities=devig.raw_implied_probabilities if devig else None,
            overround=devig.overround if devig else None,
            fair_probabilities=devig.fair_probabilities if devig else None,
            devig_method=devig.method if devig else None,
            devig_version=devig.version if devig else None,
            overround_state=overround_state,
            freshness_state=freshness,
            evidence_quality_state=evidence_quality,
            provider_updated_at=provider_updated,
            observed_at=observed,
            retrieved_at=retrieved,
            content_hash=digest,
        )


@dataclass(frozen=True)
class NormalizationResult:
    evidence: tuple[WilliamHillEvidenceObservation, ...]
    quotes: tuple[MarketQuoteObservation, ...]
    normalization_policy_version: str = PROVIDER_MARKET_NORMALIZATION_POLICY_VERSION

    def quotes_for(self, market: Market) -> tuple[MarketQuoteObservation, ...]:
        return tuple(quote for quote in self.quotes if quote.market is market)


def _parse_timestamp(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise MarketError("provider timestamp must be an ISO-8601 string")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError as error:
        raise MarketError("provider timestamp is malformed") from error


def _assumed_for_status(
    result: AcquisitionResult,
    context: ReconciledMarketContext,
    markets: tuple[Market, ...],
) -> NormalizationResult | None:
    if result.status in {
        AcquisitionStatus.SUCCESS_DATA,
        AcquisitionStatus.SUCCESS_EMPTY,
        AcquisitionStatus.CACHE_HIT,
    }:
        return None
    reason = {
        AcquisitionStatus.QUOTA_BLOCKED: "PROVIDER_QUOTA_BLOCKED",
        AcquisitionStatus.RATE_LIMITED: "PROVIDER_QUOTA_LIMITED",
        AcquisitionStatus.OFFLINE_CACHE_MISS: "NOT_QUERIED_OFFLINE_CACHE_MISS",
        AcquisitionStatus.NETWORK_DISABLED: "NOT_QUERIED_NETWORK_DISABLED",
    }.get(result.status, f"PROVIDER_{result.status.value}")
    evidence = tuple(
        WilliamHillEvidenceObservation.create(
            fixture_id=context.fixture.fixture_id,
            scope=EvidenceScope.MARKET,
            market=market,
            state=WilliamHillEvidenceState.ASSUMED,
            reason_code=reason,
            source_provider=context.mapping.provider,
            provider_event_id=context.mapping.provider_event_id,
            provider_fixture_mapping_id=context.mapping.id,
            observed_at=result.observed_at,
            retrieved_at=result.observed_at,
        )
        for market in markets
    )
    return NormalizationResult(evidence, ())


def _market_evidence(
    context: ReconciledMarketContext,
    market: Market,
    result: AcquisitionResult,
    *,
    state: WilliamHillEvidenceState,
    reason: str,
    provider_updated_at: datetime | None = None,
) -> WilliamHillEvidenceObservation:
    return WilliamHillEvidenceObservation.create(
        fixture_id=context.fixture.fixture_id,
        scope=EvidenceScope.MARKET,
        market=market,
        state=state,
        reason_code=reason,
        source_provider=context.mapping.provider,
        provider_event_id=context.mapping.provider_event_id,
        provider_fixture_mapping_id=context.mapping.id,
        provider_updated_at=provider_updated_at,
        observed_at=result.observed_at,
        retrieved_at=result.observed_at,
    )


def normalize_odds_api_io_moneyline(
    result: AcquisitionResult,
    context: ReconciledMarketContext,
) -> NormalizationResult:
    if context.mapping.provider is not SourceProvider.ODDS_API_IO:
        raise IdentityError("Odds-API.io normalizer requires an Odds-API.io mapping")
    if result.provider != SourceProvider.ODDS_API_IO.acquisition_name:
        raise IdentityError("acquisition result provider does not match the fixture mapping")
    assumed = _assumed_for_status(result, context, (Market.MATCH_RESULT_1X2,))
    if assumed:
        return assumed
    payload = result.payload
    events = payload.get("data", []) if isinstance(payload, dict) else payload
    if not isinstance(events, list):
        events = []
    event = next(
        (
            item
            for item in events
            if isinstance(item, dict) and str(item.get("id")) == context.mapping.provider_event_id
        ),
        None,
    )
    if event is None:
        evidence = _market_evidence(
            context,
            Market.MATCH_RESULT_1X2,
            result,
            state=WilliamHillEvidenceState.ASSUMED,
            reason="PROVIDER_EVENT_ABSENT",
        )
        return NormalizationResult((evidence,), ())
    bookmaker = event.get("bookmaker")
    bookmaker_id: str | None = None
    market_key: str | None = None
    updated_at = _parse_timestamp(event.get("updatedAt"))
    outcomes_payload: object = event.get("outcomes")
    if isinstance(bookmaker, dict) and bookmaker.get("name") == "William Hill":
        bookmaker_id = str(bookmaker.get("key") or bookmaker.get("name"))
        market_key = str(event.get("market")) if event.get("market") is not None else None
    else:
        bookmaker_map = event.get("bookmakers")
        if isinstance(bookmaker_map, dict) and "William Hill" in bookmaker_map:
            bookmaker_id = "William Hill"
            wh_payload = bookmaker_map["William Hill"]
            if isinstance(wh_payload, dict) and "ML" in wh_payload:
                market_key = "ML"
                outcomes_payload = wh_payload["ML"]
                if isinstance(outcomes_payload, dict):
                    updated_at = _parse_timestamp(outcomes_payload.get("updatedAt")) or updated_at
            elif isinstance(wh_payload, list):
                market_payload = next(
                    (
                        item
                        for item in wh_payload
                        if isinstance(item, dict)
                        and str(item.get("name") or item.get("market") or item.get("key")) == "ML"
                    ),
                    None,
                )
                if market_payload is not None:
                    market_key = "ML"
                    outcomes_payload = market_payload.get("odds", market_payload.get("outcomes"))
                    updated_at = _parse_timestamp(market_payload.get("updatedAt")) or updated_at
    if bookmaker_id is None:
        evidence = _market_evidence(
            context,
            Market.MATCH_RESULT_1X2,
            result,
            state=WilliamHillEvidenceState.ASSUMED,
            reason="WILLIAM_HILL_BOOKMAKER_ABSENT",
        )
        return NormalizationResult((evidence,), ())
    if market_key != "ML":
        evidence = _market_evidence(
            context,
            Market.MATCH_RESULT_1X2,
            result,
            state=WilliamHillEvidenceState.ASSUMED,
            reason="WILLIAM_HILL_ML_MARKET_ABSENT",
            provider_updated_at=updated_at,
        )
        return NormalizationResult((evidence,), ())
    prices: dict[Outcome, object] = {}
    if (
        isinstance(outcomes_payload, list)
        and len(outcomes_payload) == 1
        and isinstance(outcomes_payload[0], dict)
        and any(key in outcomes_payload[0] for key in ("home", "draw", "away"))
    ):
        outcomes_payload = outcomes_payload[0]
    if isinstance(outcomes_payload, list):
        name_map = {
            context.fixture.home_team_name: Outcome.HOME,
            "Draw": Outcome.DRAW,
            context.fixture.away_team_name: Outcome.AWAY,
        }
        for item in outcomes_payload:
            if isinstance(item, dict) and item.get("name") in name_map:
                price = _provider_decimal_odds(item.get("price"))
                if price is not None:
                    prices[name_map[str(item["name"])]] = price
    elif isinstance(outcomes_payload, dict):
        for key, outcome in (
            ("home", Outcome.HOME),
            ("draw", Outcome.DRAW),
            ("away", Outcome.AWAY),
        ):
            value = outcomes_payload.get(key)
            if isinstance(value, dict):
                value = value.get("price") or value.get("odds")
            price = _provider_decimal_odds(value)
            if price is not None:
                prices[outcome] = price
    evidence = _market_evidence(
        context,
        Market.MATCH_RESULT_1X2,
        result,
        state=WilliamHillEvidenceState.CONFIRMED,
        reason="WILLIAM_HILL_ML_OBSERVED",
        provider_updated_at=updated_at,
    )
    quotes = tuple(
        MarketQuoteObservation.create(
            context=context,
            market=Market.MATCH_RESULT_1X2,
            outcome=outcome,
            decimal_odds=price,
            provider_bookmaker_id=bookmaker_id,
            provider_market_key="ML",
            evidence_observation_id=evidence.id,
            provider_updated_at=updated_at,
            observed_at=result.observed_at,
            retrieved_at=result.observed_at,
        )
        for outcome, price in sorted(prices.items(), key=lambda item: item[0].value)
    )
    return NormalizationResult((evidence,), quotes)


def normalize_the_odds_api_markets(
    result: AcquisitionResult,
    context: ReconciledMarketContext,
    requested_markets: tuple[Market, ...],
) -> NormalizationResult:
    if context.mapping.provider is not SourceProvider.THE_ODDS_API:
        raise IdentityError("The Odds API normalizer requires a The Odds API mapping")
    if result.provider != SourceProvider.THE_ODDS_API.acquisition_name:
        raise IdentityError("acquisition result provider does not match the fixture mapping")
    if not requested_markets or len(set(requested_markets)) != len(requested_markets):
        raise MarketError("requested markets must be a non-empty unique tuple")
    assumed = _assumed_for_status(result, context, requested_markets)
    if assumed:
        return assumed
    events = result.payload if isinstance(result.payload, list) else [result.payload]
    event = next(
        (
            item
            for item in events
            if isinstance(item, dict) and str(item.get("id")) == context.mapping.provider_event_id
        ),
        None,
    )
    if event is None:
        evidence = tuple(
            _market_evidence(
                context,
                market,
                result,
                state=WilliamHillEvidenceState.ASSUMED,
                reason="PROVIDER_EVENT_ABSENT",
            )
            for market in requested_markets
        )
        return NormalizationResult(evidence, ())
    bookmakers = event.get("bookmakers", [])
    bookmaker = next(
        (
            item
            for item in bookmakers
            if isinstance(item, dict) and item.get("key") == "williamhill"
        ),
        None,
    )
    if bookmaker is None:
        evidence = tuple(
            _market_evidence(
                context,
                market,
                result,
                state=WilliamHillEvidenceState.ASSUMED,
                reason="WILLIAM_HILL_BOOKMAKER_ABSENT",
            )
            for market in requested_markets
        )
        return NormalizationResult(evidence, ())
    updated_at = _parse_timestamp(bookmaker.get("last_update"))
    provider_markets = {
        str(item.get("key")): item
        for item in bookmaker.get("markets", [])
        if isinstance(item, dict)
    }
    evidence_records: list[WilliamHillEvidenceObservation] = []
    quote_records: list[MarketQuoteObservation] = []
    key_by_market = {
        Market.MATCH_RESULT_1X2: "h2h",
        Market.BTTS: "btts",
        Market.TOTAL_GOALS_2_5: "totals",
    }
    provider_home = event.get("home_team")
    provider_away = event.get("away_team")
    name_by_market = {
        Market.MATCH_RESULT_1X2: {
            provider_home
            if isinstance(provider_home, str) and provider_home.strip()
            else context.fixture.home_team_name: Outcome.HOME,
            "Draw": Outcome.DRAW,
            provider_away
            if isinstance(provider_away, str) and provider_away.strip()
            else context.fixture.away_team_name: Outcome.AWAY,
        },
        Market.BTTS: {"Yes": Outcome.YES, "No": Outcome.NO},
        Market.TOTAL_GOALS_2_5: {"Over": Outcome.OVER, "Under": Outcome.UNDER},
    }
    for market in requested_markets:
        market_key = key_by_market[market]
        market_payload = provider_markets.get(market_key)
        if market_payload is None:
            evidence_records.append(
                _market_evidence(
                    context,
                    market,
                    result,
                    state=WilliamHillEvidenceState.ASSUMED,
                    reason="WILLIAM_HILL_MARKET_ABSENT",
                    provider_updated_at=updated_at,
                )
            )
            continue
        evidence = _market_evidence(
            context,
            market,
            result,
            state=WilliamHillEvidenceState.CONFIRMED,
            reason="WILLIAM_HILL_MARKET_OBSERVED",
            provider_updated_at=updated_at,
        )
        evidence_records.append(evidence)
        for item in market_payload.get("outcomes", []):
            if not isinstance(item, dict) or item.get("name") not in name_by_market[market]:
                continue
            if market is Market.TOTAL_GOALS_2_5 and item.get("point") != 2.5:
                continue
            outcome = name_by_market[market][str(item["name"])]
            quote_records.append(
                MarketQuoteObservation.create(
                    context=context,
                    market=market,
                    outcome=outcome,
                    decimal_odds=item.get("price"),
                    provider_bookmaker_id="williamhill",
                    provider_market_key=market_key,
                    evidence_observation_id=evidence.id,
                    provider_updated_at=updated_at,
                    observed_at=result.observed_at,
                    retrieved_at=result.observed_at,
                )
            )
    return NormalizationResult(tuple(evidence_records), tuple(quote_records))


@dataclass(frozen=True)
class ConsistencyPolicy:
    version: str = MARKET_CONSISTENCY_POLICY_VERSION
    fair_probability_tolerance: float = 0.03


@dataclass(frozen=True)
class ProviderConsistencyResult:
    state: EvidenceQualityState
    selected_snapshot_id: UUID | None
    compared_snapshot_ids: tuple[UUID, ...]
    max_fair_probability_difference: float | None
    policy_version: str = MARKET_CONSISTENCY_POLICY_VERSION


def compare_provider_snapshots(
    snapshots: tuple[MarketSnapshot, ...],
    *,
    policy: ConsistencyPolicy = ConsistencyPolicy(),
) -> ProviderConsistencyResult:
    if not snapshots:
        raise MarketError("at least one market snapshot is required")
    first = snapshots[0]
    if any(
        item.fixture_id != first.fixture_id or item.market is not first.market for item in snapshots
    ):
        raise MarketError("provider consistency requires equivalent fixture/market snapshots")
    complete = [item for item in snapshots if item.completion_state is CompletionState.COMPLETE]
    if not complete:
        return ProviderConsistencyResult(
            EvidenceQualityState.INCOMPLETE,
            None,
            tuple(item.id for item in snapshots),
            None,
        )
    trusted = {
        Market.MATCH_RESULT_1X2: SourceProvider.ODDS_API_IO,
        Market.BTTS: SourceProvider.THE_ODDS_API,
        Market.TOTAL_GOALS_2_5: SourceProvider.THE_ODDS_API,
    }[first.market]
    selected = max(
        complete,
        key=lambda item: (
            item.provider_updated_at or item.retrieved_at,
            item.source_provider is trusted,
        ),
    )
    if len(complete) == 1:
        return ProviderConsistencyResult(
            (
                EvidenceQualityState.CONFLICTED
                if complete[0].evidence_quality_state is EvidenceQualityState.CONFLICTED
                else EvidenceQualityState.SINGLE_SOURCE
            ),
            selected.id,
            tuple(item.id for item in snapshots),
            None,
        )
    differences: list[float] = []
    for index, left in enumerate(complete):
        assert left.fair_probabilities is not None
        for right in complete[index + 1 :]:
            assert right.fair_probabilities is not None
            differences.extend(
                abs(left.fair_probabilities[outcome] - right.fair_probabilities[outcome])
                for outcome in expected_outcomes(first.market)
            )
    maximum = max(differences, default=0.0)
    state = (
        EvidenceQualityState.CONFLICTED
        if maximum > policy.fair_probability_tolerance
        or any(item.evidence_quality_state is EvidenceQualityState.CONFLICTED for item in complete)
        else EvidenceQualityState.CONSISTENT
    )
    return ProviderConsistencyResult(
        state,
        selected.id,
        tuple(item.id for item in snapshots),
        maximum,
    )


def _probability_key(market: Market, outcome: Outcome) -> tuple[str, str]:
    if market is Market.MATCH_RESULT_1X2:
        return "ONE_X_TWO", outcome.value.lower()
    if market is Market.BTTS:
        return "BTTS", outcome.value.lower()
    if outcome is Outcome.OVER:
        return "OVER_2_5", "yes"
    if outcome is Outcome.UNDER:
        return "OVER_2_5", "no"
    raise MarketError("outcome is incompatible with O/U 2.5")


def select_prediction_probability(
    prediction: PredictionSnapshot,
    market: Market,
    outcome: Outcome,
    *,
    allow_raw_fallback: bool,
) -> tuple[float, ProbabilitySource]:
    domain, key = _probability_key(market, outcome)
    calibrated = prediction.calibrated_probabilities
    if (
        _enum_value(prediction.calibration_state) in {"PARTIAL", "CALIBRATED"}
        and isinstance(calibrated, dict)
        and isinstance(calibrated.get(domain), dict)
        and key in calibrated[domain]
    ):
        value = float(calibrated[domain][key])
        source = ProbabilitySource.CALIBRATED
    elif allow_raw_fallback:
        try:
            value = float(prediction.raw_probabilities[domain][key])
        except (KeyError, TypeError, ValueError) as error:
            raise MarketError("prediction has no compatible raw probability") from error
        source = ProbabilitySource.RAW
    else:
        raise MarketError("compatible calibration unavailable and raw fallback is not allowed")
    if not math.isfinite(value) or not 0 < value <= 1:
        raise MarketError("model probability must be finite and within (0, 1]")
    return value, source


@dataclass(frozen=True)
class MarketIntelligenceSnapshot:
    id: UUID
    fixture_id: UUID
    prediction_snapshot_id: UUID | None
    market_snapshot_id: UUID
    market: Market
    outcome: Outcome
    comparison_scope: ComparisonScope
    comparison_state: ComparisonState
    probability_source: ProbabilitySource
    model_probability: float | None
    market_fair_probability: float | None
    offered_decimal_odds: float | None
    model_fair_odds: float | None
    edge: float | None
    edge_pp: float | None
    expected_value: float | None
    devig_version: str
    freshness_state: FreshnessState
    evidence_state: WilliamHillEvidenceState
    content_hash: str
    created_at: datetime
    market_intelligence_schema_version: str = MARKET_INTELLIGENCE_SCHEMA_VERSION
    freshness_policy_version: str = MARKET_FRESHNESS_POLICY_VERSION


def build_market_intelligence(
    *,
    market_snapshot: MarketSnapshot,
    outcome: Outcome,
    scope: ComparisonScope,
    created_at: datetime,
    prediction: PredictionSnapshot | None = None,
    production_status: ProductionRegistryStatus | None = None,
    allow_raw_fallback: bool = False,
    consistency_state: EvidenceQualityState | None = None,
) -> MarketIntelligenceSnapshot:
    if outcome not in expected_outcomes(market_snapshot.market):
        raise MarketError("outcome is incompatible with market snapshot")
    state: ComparisonState
    probability_source = ProbabilitySource.NONE
    model_probability: float | None = None
    market_probability: float | None = None
    offered_odds: float | None = None
    model_fair_odds: float | None = None
    edge: float | None = None
    edge_pp: float | None = None
    expected_value: float | None = None
    if market_snapshot.completion_state is CompletionState.COMPLETE:
        assert market_snapshot.fair_probabilities is not None
        market_probability = market_snapshot.fair_probabilities[outcome]
        offered_odds = market_snapshot.quotes[outcome].decimal_odds
    if market_snapshot.completion_state is CompletionState.INCOMPLETE:
        state = ComparisonState.INCOMPLETE_MARKET
    elif consistency_state is EvidenceQualityState.CONFLICTED:
        state = ComparisonState.CONFLICTED_MARKET
    elif scope is ComparisonScope.PRODUCTION and (
        production_status is None
        or _enum_value(production_status.availability) == "NO_CHAMPION"
        or production_status.assignment is None
    ):
        state = ComparisonState.NO_CHAMPION
    elif prediction is None:
        state = ComparisonState.NO_COMPATIBLE_PREDICTION
    elif scope is ComparisonScope.MARKET_ONLY:
        state = ComparisonState.NO_COMPATIBLE_PREDICTION
    elif prediction.fixture_id != market_snapshot.fixture_id:
        raise MarketError("prediction and market snapshot belong to different fixtures")
    elif scope is ComparisonScope.PRODUCTION and (
        _enum_value(prediction.registry_role) != "CHAMPION"
        or production_status is None
        or production_status.assignment is None
        or production_status.assignment.model_artifact_id != prediction.model_artifact_id
    ):
        state = ComparisonState.NO_COMPATIBLE_PREDICTION
    else:
        if (
            scope is ComparisonScope.SHADOW
            and _enum_value(prediction.registry_role) != "CHALLENGER"
        ):
            raise MarketError("SHADOW comparison requires a challenger prediction snapshot")
        if (
            scope in {ComparisonScope.RESEARCH, ComparisonScope.NON_PRODUCTION}
            and _enum_value(prediction.registry_role) != "RESEARCH"
        ):
            raise MarketError("research/non-production comparison requires a research snapshot")
        model_probability, probability_source = select_prediction_probability(
            prediction,
            market_snapshot.market,
            outcome,
            allow_raw_fallback=allow_raw_fallback,
        )
        assert market_probability is not None and offered_odds is not None
        model_fair_odds = 1.0 / model_probability
        edge = model_probability - market_probability
        edge_pp = 100.0 * edge
        expected_value = model_probability * offered_odds - 1.0
        state = ComparisonState.AVAILABLE
    content = {
        "schema": MARKET_INTELLIGENCE_SCHEMA_VERSION,
        "fixture_id": str(market_snapshot.fixture_id),
        "prediction_snapshot_id": str(prediction.id)
        if prediction and state is ComparisonState.AVAILABLE
        else None,
        "market_snapshot_id": str(market_snapshot.id),
        "market": market_snapshot.market.value,
        "outcome": outcome.value,
        "comparison_scope": scope.value,
        "comparison_state": state.value,
        "probability_source": probability_source.value,
        "model_probability": model_probability,
        "market_fair_probability": market_probability,
        "offered_decimal_odds": offered_odds,
        "model_fair_odds": model_fair_odds,
        "edge": edge,
        "edge_pp": edge_pp,
        "expected_value": expected_value,
        "devig_version": market_snapshot.devig_version or DEVIG_VERSION,
        "freshness_state": market_snapshot.freshness_state.value,
        "freshness_policy_version": market_snapshot.freshness_policy_version,
        "evidence_state": market_snapshot.evidence_state.value,
    }
    digest = _content_hash(content)
    return MarketIntelligenceSnapshot(
        id=_content_id("market-intelligence", digest),
        fixture_id=market_snapshot.fixture_id,
        prediction_snapshot_id=(
            prediction.id if prediction and state is ComparisonState.AVAILABLE else None
        ),
        market_snapshot_id=market_snapshot.id,
        market=market_snapshot.market,
        outcome=outcome,
        comparison_scope=scope,
        comparison_state=state,
        probability_source=probability_source,
        model_probability=model_probability,
        market_fair_probability=market_probability,
        offered_decimal_odds=offered_odds,
        model_fair_odds=model_fair_odds,
        edge=edge,
        edge_pp=edge_pp,
        expected_value=expected_value,
        devig_version=market_snapshot.devig_version or DEVIG_VERSION,
        freshness_state=market_snapshot.freshness_state,
        evidence_state=market_snapshot.evidence_state,
        content_hash=digest,
        created_at=_utc(created_at),
        freshness_policy_version=market_snapshot.freshness_policy_version,
    )


@dataclass(frozen=True)
class MarketAcquisitionPlan:
    provider: SourceProvider
    fixture_id: UUID
    provider_event_id: str
    markets: tuple[Market, ...]
    cache_first: bool
    estimated_requests: int
    estimated_credits: int
    live: bool
    policy_version: str = MARKET_ROUTING_POLICY_VERSION


def plan_market_acquisition(
    *,
    provider: SourceProvider,
    fixture_id: UUID,
    provider_event_id: str,
    markets: tuple[Market, ...],
    live: bool = False,
) -> MarketAcquisitionPlan:
    if not provider_event_id.strip() or not markets or len(markets) != len(set(markets)):
        raise MarketError("one exact fixture/event and a unique non-empty market set are required")
    if provider is SourceProvider.ODDS_API_IO and markets != (Market.MATCH_RESULT_1X2,):
        raise MarketError("Odds-API.io M8 routing supports only William Hill 1X2/ML")
    credits = len(markets) if provider is SourceProvider.THE_ODDS_API else 1
    return MarketAcquisitionPlan(
        provider=provider,
        fixture_id=fixture_id,
        provider_event_id=provider_event_id,
        markets=markets,
        cache_first=True,
        estimated_requests=1,
        estimated_credits=credits,
        live=live,
    )


class MarketService:
    """Thin PostgreSQL persistence for immutable M8 content."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self.connection = connection

    def get_market_snapshot(self, snapshot_id: UUID) -> MarketSnapshot:
        """Load one immutable snapshot with its exact persisted quote observations."""

        from psycopg.rows import dict_row

        with self.connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("SELECT * FROM market_snapshots WHERE id = %s", (snapshot_id,))
            row = cursor.fetchone()
            if row is None:
                raise MarketError(f"unknown market snapshot {snapshot_id}")
            quote_ids = tuple(
                value
                for key in (
                    "home_quote_id",
                    "draw_quote_id",
                    "away_quote_id",
                    "yes_quote_id",
                    "no_quote_id",
                    "over_quote_id",
                    "under_quote_id",
                )
                if (value := row[key]) is not None
            )
            cursor.execute(
                "SELECT * FROM market_quote_observations WHERE id = ANY(%s)",
                (list(quote_ids),),
            )
            quote_rows = cursor.fetchall()
        quotes = {
            Outcome(value["outcome"]): MarketQuoteObservation(
                id=value["id"],
                fixture_id=value["fixture_id"],
                market=Market(value["market"]),
                line=float(value["line"]) if value["line"] is not None else None,
                outcome=Outcome(value["outcome"]),
                decimal_odds=float(value["decimal_odds"]),
                raw_implied_probability=float(value["raw_implied_probability"]),
                source_provider=SourceProvider(value["source_provider"]),
                provider_event_id=value["provider_event_id"],
                provider_bookmaker_id=value["provider_bookmaker_id"],
                provider_market_key=value["provider_market_key"],
                provider_fixture_mapping_id=value["provider_fixture_mapping_id"],
                provider_updated_at=value["provider_updated_at"],
                provider_timestamp_state=ProviderTimestampState(value["provider_timestamp_state"]),
                observed_at=value["observed_at"],
                retrieved_at=value["retrieved_at"],
                evidence_observation_id=value["evidence_observation_id"],
                evidence_state=WilliamHillEvidenceState(value["evidence_state"]),
                quote_hash=value["quote_hash"],
                provider_request_id=value["provider_request_id"],
                usage_operation_id=value["usage_operation_id"],
                bookmaker=value["bookmaker"],
                quote_schema_version=value["quote_schema_version"],
                normalization_policy_version=value["normalization_policy_version"],
            )
            for value in quote_rows
        }
        raw = row["raw_implied_probabilities"]
        fair = row["fair_probabilities"]
        return MarketSnapshot(
            id=row["id"],
            fixture_id=row["fixture_id"],
            market=Market(row["market"]),
            line=float(row["line"]) if row["line"] is not None else None,
            source_provider=SourceProvider(row["source_provider"]),
            provider_event_id=row["provider_event_id"],
            quotes=quotes,
            completion_state=CompletionState(row["completion_state"]),
            evidence_state=WilliamHillEvidenceState(row["evidence_state"]),
            raw_implied_probabilities=(
                {Outcome(key): float(value) for key, value in raw.items()} if raw else None
            ),
            overround=float(row["overround"]) if row["overround"] is not None else None,
            fair_probabilities=(
                {Outcome(key): float(value) for key, value in fair.items()} if fair else None
            ),
            devig_method=row["devig_method"],
            devig_version=row["devig_version"],
            overround_state=OverroundState(row["overround_state"]),
            freshness_state=FreshnessState(row["freshness_state"]),
            evidence_quality_state=EvidenceQualityState(row["evidence_quality_state"]),
            provider_updated_at=row["provider_updated_at"],
            observed_at=row["observed_at"],
            retrieved_at=row["retrieved_at"],
            content_hash=row["content_hash"],
            bookmaker=row["bookmaker"],
            market_snapshot_schema_version=row["market_snapshot_schema_version"],
            freshness_policy_version=row["freshness_policy_version"],
        )

    def latest_snapshots_for_fixture(
        self, fixture_id: UUID, *, available_by: datetime | None = None
    ) -> tuple[MarketSnapshot, ...]:
        cutoff = _utc(available_by) if available_by is not None else None
        rows = self.connection.execute(
            """SELECT DISTINCT ON (market, source_provider) id FROM market_snapshots
               WHERE fixture_id = %s
                 AND (%s::timestamptz IS NULL OR (
                   (provider_updated_at IS NULL OR provider_updated_at <= %s)
                   AND observed_at <= %s AND retrieved_at <= %s AND created_at <= %s
                 ))
               ORDER BY market, source_provider,
                        COALESCE(provider_updated_at, retrieved_at) DESC,
                        observed_at DESC, created_at DESC, id DESC""",
            (fixture_id, cutoff, cutoff, cutoff, cutoff, cutoff),
        ).fetchall()
        by_market: dict[Market, list[MarketSnapshot]] = {}
        for row in rows:
            snapshot = self.get_market_snapshot(row[0])
            by_market.setdefault(snapshot.market, []).append(snapshot)
        selected: list[MarketSnapshot] = []
        for market in sorted(by_market, key=lambda item: item.value):
            candidates = tuple(by_market[market])
            consistency = compare_provider_snapshots(candidates)
            if consistency.selected_snapshot_id is None:
                continue
            chosen = next(
                item for item in candidates if item.id == consistency.selected_snapshot_id
            )
            selected.append(replace(chosen, evidence_quality_state=consistency.state))
        return tuple(selected)

    def persist_evidence(
        self, observation: WilliamHillEvidenceObservation
    ) -> WilliamHillEvidenceObservation:
        self.connection.execute(
            """
            INSERT INTO william_hill_evidence_observations (
                id, evidence_schema_version, fixture_id, evidence_scope, market,
                evidence_state, reason_code, source_provider, provider_event_id,
                provider_fixture_mapping_id, explicit_unavailability, reliable_live_evidence,
                provider_updated_at, observed_at, retrieved_at, content_hash
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                observation.id,
                observation.evidence_schema_version,
                observation.fixture_id,
                observation.scope.value,
                observation.market.value if observation.market else None,
                observation.state.value,
                observation.reason_code,
                observation.source_provider.value if observation.source_provider else None,
                observation.provider_event_id,
                observation.provider_fixture_mapping_id,
                observation.explicit_unavailability,
                observation.reliable_live_evidence,
                observation.provider_updated_at,
                observation.observed_at,
                observation.retrieved_at,
                observation.content_hash,
            ),
        )
        return observation

    def persist_quote(self, quote: MarketQuoteObservation) -> MarketQuoteObservation:
        self.connection.execute(
            """
            INSERT INTO market_quote_observations (
                id, quote_schema_version, normalization_policy_version, fixture_id,
                bookmaker, market, line, outcome,
                decimal_odds, raw_implied_probability, source_provider, provider_event_id,
                provider_bookmaker_id, provider_market_key, provider_fixture_mapping_id,
                provider_updated_at, provider_timestamp_state, observed_at, retrieved_at,
                provider_request_id, usage_operation_id, evidence_observation_id,
                evidence_state, quote_hash
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s
            ) ON CONFLICT (quote_hash) DO NOTHING
            """,
            (
                quote.id,
                quote.quote_schema_version,
                quote.normalization_policy_version,
                quote.fixture_id,
                quote.bookmaker,
                quote.market.value,
                quote.line,
                quote.outcome.value,
                quote.decimal_odds,
                quote.raw_implied_probability,
                quote.source_provider.value,
                quote.provider_event_id,
                quote.provider_bookmaker_id,
                quote.provider_market_key,
                quote.provider_fixture_mapping_id,
                quote.provider_updated_at,
                quote.provider_timestamp_state.value,
                quote.observed_at,
                quote.retrieved_at,
                quote.provider_request_id,
                quote.usage_operation_id,
                quote.evidence_observation_id,
                quote.evidence_state.value,
                quote.quote_hash,
            ),
        )
        return quote

    def persist_market_snapshot(self, snapshot: MarketSnapshot) -> MarketSnapshot:
        quote_ids = {outcome: quote.id for outcome, quote in snapshot.quotes.items()}
        self.connection.execute(
            """
            INSERT INTO market_snapshots (
                id, market_snapshot_schema_version, fixture_id, bookmaker, market, line,
                source_provider, provider_event_id, home_quote_id, draw_quote_id, away_quote_id,
                yes_quote_id, no_quote_id, over_quote_id, under_quote_id, completion_state,
                evidence_state, raw_implied_probabilities, overround, fair_probabilities,
                devig_method, devig_version, overround_state, freshness_state,
                freshness_policy_version, evidence_quality_state, provider_updated_at,
                observed_at, retrieved_at, content_hash
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            ) ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                snapshot.id,
                snapshot.market_snapshot_schema_version,
                snapshot.fixture_id,
                snapshot.bookmaker,
                snapshot.market.value,
                snapshot.line,
                snapshot.source_provider.value,
                snapshot.provider_event_id,
                quote_ids.get(Outcome.HOME),
                quote_ids.get(Outcome.DRAW),
                quote_ids.get(Outcome.AWAY),
                quote_ids.get(Outcome.YES),
                quote_ids.get(Outcome.NO),
                quote_ids.get(Outcome.OVER),
                quote_ids.get(Outcome.UNDER),
                snapshot.completion_state.value,
                snapshot.evidence_state.value,
                _jsonb(_json_value(snapshot.raw_implied_probabilities))
                if snapshot.raw_implied_probabilities is not None
                else None,
                snapshot.overround,
                _jsonb(_json_value(snapshot.fair_probabilities))
                if snapshot.fair_probabilities is not None
                else None,
                snapshot.devig_method,
                snapshot.devig_version,
                snapshot.overround_state.value,
                snapshot.freshness_state.value,
                snapshot.freshness_policy_version,
                snapshot.evidence_quality_state.value,
                snapshot.provider_updated_at,
                snapshot.observed_at,
                snapshot.retrieved_at,
                snapshot.content_hash,
            ),
        )
        return snapshot

    def persist_intelligence(
        self, snapshot: MarketIntelligenceSnapshot
    ) -> MarketIntelligenceSnapshot:
        self.connection.execute(
            """
            INSERT INTO market_intelligence_snapshots (
                id, market_intelligence_schema_version, fixture_id, prediction_snapshot_id,
                market_snapshot_id, market, outcome, comparison_scope, comparison_state,
                probability_source, model_probability, market_fair_probability,
                offered_decimal_odds, model_fair_odds, edge, edge_pp, expected_value,
                devig_version, freshness_policy_version, freshness_state, evidence_state,
                content_hash, created_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s
            ) ON CONFLICT (content_hash) DO NOTHING
            """,
            (
                snapshot.id,
                snapshot.market_intelligence_schema_version,
                snapshot.fixture_id,
                snapshot.prediction_snapshot_id,
                snapshot.market_snapshot_id,
                snapshot.market.value,
                snapshot.outcome.value,
                snapshot.comparison_scope.value,
                snapshot.comparison_state.value,
                snapshot.probability_source.value,
                snapshot.model_probability,
                snapshot.market_fair_probability,
                snapshot.offered_decimal_odds,
                snapshot.model_fair_odds,
                snapshot.edge,
                snapshot.edge_pp,
                snapshot.expected_value,
                snapshot.devig_version,
                snapshot.freshness_policy_version,
                snapshot.freshness_state.value,
                snapshot.evidence_state.value,
                snapshot.content_hash,
                snapshot.created_at,
            ),
        )
        return snapshot


def _cli_market(value: str) -> Market:
    aliases = {
        "1x2": Market.MATCH_RESULT_1X2,
        "btts": Market.BTTS,
        "over_under_2_5": Market.TOTAL_GOALS_2_5,
        "total_goals_2_5": Market.TOTAL_GOALS_2_5,
    }
    try:
        return aliases[value.lower()]
    except KeyError as error:
        raise argparse.ArgumentTypeError(f"unsupported M8 market: {value}") from error


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ElevenVector M8 selective market dry-run")
    parser.add_argument("--provider", required=True, choices=["odds_api_io", "the_odds_api"])
    parser.add_argument("--fixture", required=True, type=UUID)
    parser.add_argument("--provider-event-id", required=True)
    parser.add_argument("--market", required=True, action="append", type=_cli_market)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    provider = SourceProvider(args.provider.upper())
    plan = plan_market_acquisition(
        provider=provider,
        fixture_id=args.fixture,
        provider_event_id=args.provider_event_id,
        markets=tuple(args.market),
        live=args.live,
    )
    output = _json_value(asdict(plan))
    assert isinstance(output, dict)
    output["execution"] = "BLOCKED_M8_NO_LIVE_SMOKE" if args.live else "DRY_RUN_ONLY"
    output["external_cost_gbp"] = 0.0
    print(json.dumps(output, indent=2, sort_keys=True))
    if args.live:
        raise MarketError("M8 smoke does not execute live requests; use the governed M2 caller")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
