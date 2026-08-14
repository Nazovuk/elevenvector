from __future__ import annotations

import json
import math
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from elevenvector_quantitative.acquisition import (
    AcquisitionResult,
    AcquisitionStatus,
    CacheState,
    QuotaState,
)
from elevenvector_quantitative.market import (
    CanonicalFixtureIdentity,
    ComparisonScope,
    ComparisonState,
    CompletionState,
    EvidenceQualityState,
    EvidenceScope,
    FreshnessPolicy,
    FreshnessState,
    IdentityError,
    Market,
    MarketError,
    MarketQuoteObservation,
    MarketSnapshot,
    Outcome,
    ProbabilitySource,
    ProviderEventIdentity,
    SourceProvider,
    VerifiedFixtureMapping,
    WilliamHillEvidenceObservation,
    WilliamHillEvidenceState,
    build_market_intelligence,
    compare_provider_snapshots,
    normalize_odds_api_io_moneyline,
    normalize_the_odds_api_markets,
    plan_market_acquisition,
    proportional_devig,
    reconcile_provider_event,
)

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 8, 11, 10, 5, tzinfo=UTC)


def fixture_identity() -> CanonicalFixtureIdentity:
    return CanonicalFixtureIdentity(
        fixture_id=UUID("10000000-0000-0000-0000-000000000001"),
        competition_id=UUID("20000000-0000-0000-0000-000000000001"),
        home_team_id=UUID("30000000-0000-0000-0000-000000000001"),
        away_team_id=UUID("30000000-0000-0000-0000-000000000002"),
        home_team_name="Harbor FC",
        away_team_name="Valley FC",
        kickoff_at=NOW + timedelta(hours=8),
    )


def context(provider: SourceProvider):
    fixture = fixture_identity()
    provider_event_id = {
        SourceProvider.ODDS_API_IO: "oio-event-17",
        SourceProvider.THE_ODDS_API: "toa-event-17",
    }[provider]
    mapping = VerifiedFixtureMapping(uuid4(), provider, provider_event_id, fixture.fixture_id)
    event = ProviderEventIdentity(
        provider=provider,
        provider_event_id=provider_event_id,
        competition_id=fixture.competition_id,
        home_team_id=fixture.home_team_id,
        away_team_id=fixture.away_team_id,
        home_team_name=fixture.home_team_name,
        away_team_name=fixture.away_team_name,
        kickoff_at=fixture.kickoff_at + timedelta(minutes=5),
    )
    return reconcile_provider_event(fixture, mapping, event)


def acquisition_result(
    provider: SourceProvider,
    payload: object,
    status: AcquisitionStatus = AcquisitionStatus.SUCCESS_DATA,
) -> AcquisitionResult:
    return AcquisitionResult(
        provider=provider.acquisition_name,
        operation="frozen-market-test",
        status=status,
        payload=payload,
        observed_at=NOW,
        cache_state=CacheState.HIT,
        fingerprint="frozen-fingerprint",
        http_status=None,
        quota=QuotaState(),
        request_units=0,
        provider_request_id=None,
        usage_id=None,
    )


def frozen(name: str) -> object:
    return json.loads((FIXTURES / name).read_text())


def normalised(provider: SourceProvider):
    ctx = context(provider)
    if provider is SourceProvider.ODDS_API_IO:
        return normalize_odds_api_io_moneyline(
            acquisition_result(provider, frozen("odds_api_io_moneyline.json")), ctx
        )
    return normalize_the_odds_api_markets(
        acquisition_result(provider, frozen("the_odds_api_markets.json")),
        ctx,
        (Market.MATCH_RESULT_1X2, Market.BTTS, Market.TOTAL_GOALS_2_5),
    )


def market_snapshot(provider: SourceProvider, market: Market) -> MarketSnapshot:
    result = normalised(provider)
    return MarketSnapshot.create(
        fixture=fixture_identity(),
        market=market,
        quotes=result.quotes_for(market),
        as_of=NOW,
    )


def prediction_snapshot(
    *,
    role: str = "RESEARCH",
    calibration_state: str = "CALIBRATED",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        fixture_id=fixture_identity().fixture_id,
        feature_snapshot_id=uuid4(),
        prediction_timestamp=NOW - timedelta(minutes=5),
        prediction_stage="EARLY",
        registry_role=role,
        model_artifact_id=uuid4(),
        model_specification_version="goal-model-v1.0.0",
        raw_probabilities={
            "ONE_X_TWO": {"home": 0.50, "draw": 0.25, "away": 0.25},
            "BTTS": {"yes": 0.52, "no": 0.48},
            "OVER_2_5": {"yes": 0.57, "no": 0.43},
        },
        raw_lambdas={"home": 1.4, "away": 1.1},
        model_diagnostics={},
        one_x_two_calibration_artifact_id=uuid4(),
        btts_calibration_artifact_id=uuid4(),
        over_2_5_calibration_artifact_id=uuid4(),
        calibration_state=calibration_state,
        calibrated_probabilities=(
            {
                "ONE_X_TWO": {"home": 0.55, "draw": 0.23, "away": 0.22},
                "BTTS": {"yes": 0.54, "no": 0.46},
                "OVER_2_5": {"yes": 0.60, "no": 0.40},
            }
            if calibration_state in {"CALIBRATED", "PARTIAL"}
            else None
        ),
        data_class="MODEL_BASIC",
        feq_snapshot={},
        content_hash="prediction-content",
        code_commit="test",
    )


def test_exact_fixture_reconciliation_blocks_reversal_and_nonverified_mapping() -> None:
    ctx = context(SourceProvider.ODDS_API_IO)
    fixture = ctx.fixture
    reversed_event = ProviderEventIdentity(
        provider=ctx.mapping.provider,
        provider_event_id=ctx.mapping.provider_event_id,
        competition_id=fixture.competition_id,
        home_team_id=fixture.away_team_id,
        away_team_id=fixture.home_team_id,
        home_team_name=fixture.away_team_name,
        away_team_name=fixture.home_team_name,
        kickoff_at=fixture.kickoff_at,
    )
    with pytest.raises(IdentityError, match="home/away"):
        reconcile_provider_event(fixture, ctx.mapping, reversed_event)
    with pytest.raises(IdentityError, match="not VERIFIED"):
        reconcile_provider_event(
            fixture,
            replace(ctx.mapping, mapping_state="AUTO_HIGH_CONFIDENCE"),
            replace(
                reversed_event,
                home_team_id=fixture.home_team_id,
                away_team_id=fixture.away_team_id,
                home_team_name=fixture.home_team_name,
                away_team_name=fixture.away_team_name,
            ),
        )


def test_odds_api_io_frozen_william_hill_ml_normalizes_exact_1x2() -> None:
    result = normalised(SourceProvider.ODDS_API_IO)
    assert [quote.outcome for quote in result.quotes] == [
        Outcome.AWAY,
        Outcome.DRAW,
        Outcome.HOME,
    ]
    assert {quote.provider_bookmaker_id for quote in result.quotes} == {"williamhill"}
    assert {quote.provider_market_key for quote in result.quotes} == {"ML"}
    assert result.evidence[0].state is WilliamHillEvidenceState.CONFIRMED
    snapshot = market_snapshot(SourceProvider.ODDS_API_IO, Market.MATCH_RESULT_1X2)
    assert snapshot.completion_state is CompletionState.COMPLETE
    assert snapshot.overround == pytest.approx(1 / 2.1 + 1 / 3.2 + 1 / 3.7 - 1)
    assert math.fsum(snapshot.fair_probabilities.values()) == pytest.approx(1.0)  # type: ignore[union-attr]


def test_odds_api_io_current_multi_event_shape_normalizes_exact_1x2() -> None:
    ctx = context(SourceProvider.ODDS_API_IO)
    payload = {
        "data": [
            {
                "id": ctx.mapping.provider_event_id,
                "bookmakers": {
                    "William Hill": [
                        {
                            "name": "ML",
                            "updatedAt": "2026-08-11T10:00:00Z",
                            "odds": [{"home": "2.10", "draw": "3.20", "away": "3.70"}],
                        }
                    ]
                },
            }
        ]
    }
    result = normalize_odds_api_io_moneyline(
        acquisition_result(SourceProvider.ODDS_API_IO, payload), ctx
    )
    assert {quote.outcome: quote.decimal_odds for quote in result.quotes} == {
        Outcome.HOME: 2.1,
        Outcome.DRAW: 3.2,
        Outcome.AWAY: 3.7,
    }
    assert {quote.provider_bookmaker_id for quote in result.quotes} == {"William Hill"}
    assert result.evidence[0].state is WilliamHillEvidenceState.CONFIRMED


def test_normalizer_rejects_acquisition_payload_from_wrong_provider() -> None:
    ctx = context(SourceProvider.ODDS_API_IO)
    wrong = acquisition_result(
        SourceProvider.THE_ODDS_API,
        frozen("odds_api_io_moneyline.json"),
    )
    with pytest.raises(IdentityError, match="result provider"):
        normalize_odds_api_io_moneyline(wrong, ctx)


def test_odds_api_io_missing_bookmaker_or_market_remains_assumed() -> None:
    ctx = context(SourceProvider.ODDS_API_IO)
    payload = frozen("odds_api_io_moneyline.json")
    payload["data"][0]["bookmaker"] = {"key": "other", "name": "Other"}  # type: ignore[index]
    absent = normalize_odds_api_io_moneyline(acquisition_result(ctx.mapping.provider, payload), ctx)
    assert absent.quotes == ()
    assert absent.evidence[0].state is WilliamHillEvidenceState.ASSUMED
    assert absent.evidence[0].reason_code == "WILLIAM_HILL_BOOKMAKER_ABSENT"
    payload = frozen("odds_api_io_moneyline.json")
    payload["data"][0]["market"] = "OTHER"  # type: ignore[index]
    missing = normalize_odds_api_io_moneyline(
        acquisition_result(ctx.mapping.provider, payload), ctx
    )
    assert missing.evidence[0].reason_code == "WILLIAM_HILL_ML_MARKET_ABSENT"


def test_the_odds_api_frozen_h2h_btts_and_totals_normalize() -> None:
    result = normalised(SourceProvider.THE_ODDS_API)
    expected = {
        Market.MATCH_RESULT_1X2: {Outcome.HOME, Outcome.DRAW, Outcome.AWAY},
        Market.BTTS: {Outcome.YES, Outcome.NO},
        Market.TOTAL_GOALS_2_5: {Outcome.OVER, Outcome.UNDER},
    }
    for market, outcomes in expected.items():
        quotes = result.quotes_for(market)
        assert {quote.outcome for quote in quotes} == outcomes
        snapshot = MarketSnapshot.create(
            fixture=fixture_identity(), market=market, quotes=quotes, as_of=NOW
        )
        assert snapshot.completion_state is CompletionState.COMPLETE
        assert math.fsum(snapshot.fair_probabilities.values()) == pytest.approx(1.0)  # type: ignore[union-attr]
    assert {quote.line for quote in result.quotes_for(Market.TOTAL_GOALS_2_5)} == {2.5}


def test_the_odds_api_h2h_uses_reconciled_provider_orientation_not_canonical_spelling() -> None:
    ctx = context(SourceProvider.THE_ODDS_API)
    payload = deepcopy(frozen("the_odds_api_markets.json"))
    payload[0]["home_team"] = "Provider Harbor"
    payload[0]["away_team"] = "Provider Valley"
    h2h = payload[0]["bookmakers"][0]["markets"][0]["outcomes"]
    h2h[0]["name"] = "Provider Harbor"
    h2h[2]["name"] = "Provider Valley"
    result = normalize_the_odds_api_markets(
        acquisition_result(SourceProvider.THE_ODDS_API, payload),
        ctx,
        (Market.MATCH_RESULT_1X2,),
    )
    assert {quote.outcome for quote in result.quotes} == {
        Outcome.HOME,
        Outcome.DRAW,
        Outcome.AWAY,
    }


def test_totals_non_2_5_is_not_canonicalized_and_incomplete_blocks_devig() -> None:
    ctx = context(SourceProvider.THE_ODDS_API)
    payload = frozen("the_odds_api_markets.json")
    totals = payload[0]["bookmakers"][0]["markets"][2]["outcomes"]  # type: ignore[index]
    totals[0]["point"] = 2.25
    result = normalize_the_odds_api_markets(
        acquisition_result(SourceProvider.THE_ODDS_API, payload),
        ctx,
        (Market.TOTAL_GOALS_2_5,),
    )
    assert [quote.outcome for quote in result.quotes] == [Outcome.UNDER]
    snapshot = MarketSnapshot.create(
        fixture=fixture_identity(),
        market=Market.TOTAL_GOALS_2_5,
        quotes=result.quotes,
        as_of=NOW,
    )
    assert snapshot.completion_state is CompletionState.INCOMPLETE
    assert snapshot.fair_probabilities is None
    assert snapshot.overround is None


def test_bookmaker_gap_and_quota_block_never_infer_unavailable() -> None:
    ctx = context(SourceProvider.THE_ODDS_API)
    payload = frozen("the_odds_api_markets.json")
    payload[0]["bookmakers"] = []  # type: ignore[index]
    absent = normalize_the_odds_api_markets(
        acquisition_result(SourceProvider.THE_ODDS_API, payload),
        ctx,
        (Market.BTTS,),
    )
    assert absent.evidence[0].state is WilliamHillEvidenceState.ASSUMED
    blocked = normalize_the_odds_api_markets(
        acquisition_result(
            SourceProvider.THE_ODDS_API,
            None,
            status=AcquisitionStatus.QUOTA_BLOCKED,
        ),
        ctx,
        (Market.BTTS, Market.TOTAL_GOALS_2_5),
    )
    assert {item.state for item in blocked.evidence} == {WilliamHillEvidenceState.ASSUMED}
    assert {item.reason_code for item in blocked.evidence} == {"PROVIDER_QUOTA_BLOCKED"}


def test_evidence_semantics_keep_fixture_and_market_distinct() -> None:
    fixture = fixture_identity()
    fixture_evidence = WilliamHillEvidenceObservation.create(
        fixture_id=fixture.fixture_id,
        scope=EvidenceScope.FIXTURE,
        market=None,
        state=WilliamHillEvidenceState.ASSUMED,
        reason_code="NOT_QUERIED",
        observed_at=NOW,
        retrieved_at=NOW,
    )
    market_evidence = WilliamHillEvidenceObservation.create(
        fixture_id=fixture.fixture_id,
        scope=EvidenceScope.MARKET,
        market=Market.BTTS,
        state=WilliamHillEvidenceState.ASSUMED,
        reason_code="UNSUPPORTED",
        observed_at=NOW,
        retrieved_at=NOW,
    )
    assert fixture_evidence.market is None
    assert market_evidence.market is Market.BTTS
    with pytest.raises(MarketError, match="explicit reliable"):
        WilliamHillEvidenceObservation.create(
            fixture_id=fixture.fixture_id,
            scope=EvidenceScope.MARKET,
            market=Market.BTTS,
            state=WilliamHillEvidenceState.UNAVAILABLE,
            reason_code="CATALOGUE_GAP",
            observed_at=NOW,
            retrieved_at=NOW,
        )


@pytest.mark.parametrize("invalid", [0, -1, 1, float("nan"), float("inf"), "2.1"])
def test_decimal_odds_validation_rejects_invalid_values(invalid: object) -> None:
    with pytest.raises(MarketError):
        proportional_devig(
            {Outcome.YES: invalid, Outcome.NO: 2.0},
            Market.BTTS,
        )


def test_proportional_devig_known_values_and_order_independence() -> None:
    left = proportional_devig(
        {Outcome.HOME: 2.0, Outcome.DRAW: 4.0, Outcome.AWAY: 4.0},
        Market.MATCH_RESULT_1X2,
    )
    right = proportional_devig(
        {Outcome.AWAY: 4.0, Outcome.HOME: 2.0, Outcome.DRAW: 4.0},
        Market.MATCH_RESULT_1X2,
    )
    assert left.overround == pytest.approx(0.0)
    assert left.fair_probabilities == right.fair_probabilities
    assert left.fair_probabilities == {
        Outcome.HOME: 0.5,
        Outcome.DRAW: 0.25,
        Outcome.AWAY: 0.25,
    }


def test_calibrated_and_explicit_raw_edge_ev_formulas() -> None:
    snapshot = market_snapshot(SourceProvider.THE_ODDS_API, Market.MATCH_RESULT_1X2)
    prediction = prediction_snapshot()
    intrinsic_before = deepcopy(prediction.raw_probabilities)
    calibrated = build_market_intelligence(
        market_snapshot=snapshot,
        outcome=Outcome.HOME,
        scope=ComparisonScope.RESEARCH,
        prediction=prediction,
        allow_raw_fallback=True,
        created_at=NOW,
    )
    fair = snapshot.fair_probabilities[Outcome.HOME]  # type: ignore[index]
    assert calibrated.probability_source is ProbabilitySource.CALIBRATED
    assert calibrated.edge == pytest.approx(0.55 - fair)
    assert calibrated.edge_pp == pytest.approx(100 * (0.55 - fair))
    assert calibrated.model_fair_odds == pytest.approx(1 / 0.55)
    assert calibrated.expected_value == pytest.approx(0.55 * 2.1 - 1)
    assert prediction.raw_probabilities == intrinsic_before
    raw_prediction = prediction_snapshot(calibration_state="UNAVAILABLE")
    with pytest.raises(MarketError, match="raw fallback"):
        build_market_intelligence(
            market_snapshot=snapshot,
            outcome=Outcome.HOME,
            scope=ComparisonScope.RESEARCH,
            prediction=raw_prediction,
            allow_raw_fallback=False,
            created_at=NOW,
        )
    raw = build_market_intelligence(
        market_snapshot=snapshot,
        outcome=Outcome.HOME,
        scope=ComparisonScope.RESEARCH,
        prediction=raw_prediction,
        allow_raw_fallback=True,
        created_at=NOW,
    )
    assert raw.probability_source is ProbabilitySource.RAW
    assert raw.model_probability == 0.50


def test_no_champion_preserves_market_but_emits_no_production_edge() -> None:
    snapshot = market_snapshot(SourceProvider.THE_ODDS_API, Market.BTTS)
    no_champion = SimpleNamespace(
        availability="NO_CHAMPION",
        reason="INSUFFICIENT_EVIDENCE",
        assignment=None,
    )
    result = build_market_intelligence(
        market_snapshot=snapshot,
        outcome=Outcome.YES,
        scope=ComparisonScope.PRODUCTION,
        prediction=prediction_snapshot(),
        production_status=no_champion,
        allow_raw_fallback=True,
        created_at=NOW,
    )
    assert result.comparison_state is ComparisonState.NO_CHAMPION
    assert result.market_fair_probability is not None
    assert result.offered_decimal_odds == 2.0
    assert result.model_probability is None
    assert result.edge is None
    assert result.expected_value is None
    assert not hasattr(result, "recommendation")


def test_intelligence_identity_is_idempotent_across_storage_time() -> None:
    snapshot = market_snapshot(SourceProvider.THE_ODDS_API, Market.BTTS)
    prediction = prediction_snapshot()
    first = build_market_intelligence(
        market_snapshot=snapshot,
        outcome=Outcome.YES,
        scope=ComparisonScope.RESEARCH,
        prediction=prediction,
        allow_raw_fallback=True,
        created_at=NOW,
    )
    later = build_market_intelligence(
        market_snapshot=snapshot,
        outcome=Outcome.YES,
        scope=ComparisonScope.RESEARCH,
        prediction=prediction,
        allow_raw_fallback=True,
        created_at=NOW + timedelta(minutes=1),
    )
    assert later.id == first.id
    assert later.content_hash == first.content_hash
    assert later.created_at != first.created_at


def test_freshness_uses_provider_time_and_preserves_retrieval_time() -> None:
    policy = FreshnessPolicy()
    fixture = fixture_identity()
    assert (
        policy.classify(
            as_of=NOW,
            kickoff_at=fixture.kickoff_at,
            provider_updated_at=NOW - timedelta(minutes=20),
            retrieved_at=NOW,
        )
        is FreshnessState.FRESH
    )
    assert (
        policy.classify(
            as_of=NOW,
            kickoff_at=fixture.kickoff_at,
            provider_updated_at=NOW - timedelta(minutes=90),
            retrieved_at=NOW,
        )
        is FreshnessState.AGING
    )
    assert (
        policy.classify(
            as_of=NOW,
            kickoff_at=fixture.kickoff_at,
            provider_updated_at=NOW - timedelta(hours=3),
            retrieved_at=NOW,
        )
        is FreshnessState.STALE
    )
    assert (
        policy.classify(
            as_of=NOW,
            kickoff_at=fixture.kickoff_at,
            provider_updated_at=None,
            retrieved_at=None,
        )
        is FreshnessState.UNKNOWN
    )


def test_cross_provider_consistency_preserves_sources_and_never_averages() -> None:
    odds_api_io = market_snapshot(SourceProvider.ODDS_API_IO, Market.MATCH_RESULT_1X2)
    the_odds_api = market_snapshot(SourceProvider.THE_ODDS_API, Market.MATCH_RESULT_1X2)
    close = compare_provider_snapshots((odds_api_io, the_odds_api))
    assert close.state is EvidenceQualityState.CONSISTENT
    moved_quotes = tuple(
        replace(quote, decimal_odds=1.3, raw_implied_probability=1 / 1.3, quote_hash=str(uuid4()))
        if quote.outcome is Outcome.HOME
        else quote
        for quote in the_odds_api.quotes.values()
    )
    moved = MarketSnapshot.create(
        fixture=fixture_identity(),
        market=Market.MATCH_RESULT_1X2,
        quotes=moved_quotes,
        as_of=NOW,
    )
    conflict = compare_provider_snapshots((odds_api_io, moved))
    assert conflict.state is EvidenceQualityState.CONFLICTED
    assert conflict.max_fair_probability_difference > 0.03  # type: ignore[operator]
    assert len(conflict.compared_snapshot_ids) == 2


def test_new_price_creates_new_immutable_quote_and_snapshot_identity() -> None:
    old = market_snapshot(SourceProvider.ODDS_API_IO, Market.MATCH_RESULT_1X2)
    home = old.quotes[Outcome.HOME]
    refreshed_at = NOW + timedelta(minutes=10)
    refreshed_prices = {Outcome.HOME: 2.2, Outcome.DRAW: 3.2, Outcome.AWAY: 3.7}
    refreshed_quotes = tuple(
        MarketQuoteObservation.create(
            context=context(SourceProvider.ODDS_API_IO),
            market=Market.MATCH_RESULT_1X2,
            outcome=outcome,
            decimal_odds=price,
            provider_bookmaker_id="williamhill",
            provider_market_key="ML",
            evidence_observation_id=home.evidence_observation_id,
            provider_updated_at=refreshed_at,
            observed_at=refreshed_at,
            retrieved_at=refreshed_at,
        )
        for outcome, price in refreshed_prices.items()
    )
    newer = MarketSnapshot.create(
        fixture=fixture_identity(),
        market=Market.MATCH_RESULT_1X2,
        quotes=refreshed_quotes,
        as_of=refreshed_at,
    )
    new_home = newer.quotes[Outcome.HOME]
    assert new_home.id != home.id
    assert newer.id != old.id
    assert old.quotes[Outcome.HOME].decimal_odds == 2.1


def test_selective_routing_has_no_all_fixture_or_implicit_live_path() -> None:
    plan = plan_market_acquisition(
        provider=SourceProvider.THE_ODDS_API,
        fixture_id=fixture_identity().fixture_id,
        provider_event_id="toa-event-17",
        markets=(Market.BTTS, Market.TOTAL_GOALS_2_5),
    )
    assert plan.cache_first
    assert plan.estimated_requests == 1
    assert plan.estimated_credits == 2
    assert not plan.live
    with pytest.raises(MarketError, match="only William Hill 1X2"):
        plan_market_acquisition(
            provider=SourceProvider.ODDS_API_IO,
            fixture_id=fixture_identity().fixture_id,
            provider_event_id="oio-event-17",
            markets=(Market.BTTS,),
        )
