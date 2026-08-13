from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from elevenvector_quantitative.context import (
    CONTEXT_ADJUSTMENT_POLICY_VERSION,
    M11_FEATURE_SCHEMA_VERSION,
    AggregateContext,
    AggregateState,
    CompetitionState,
    ContextError,
    ContextQuality,
    ContextQualityState,
    ContextSnapshot,
    ManagerRegime,
    ManagerRegimeState,
    NeutralVenueState,
    PressureState,
    QualificationState,
    RestContext,
    RestContextState,
    TeamPressure,
    WeatherContext,
    WeatherState,
    apply_context_adjustment,
    assess_m11_ablation,
    build_m11_feature_snapshot,
    infer_with_context_adjustment,
)
from elevenvector_quantitative.decision import (
    BAQAssessment,
    CandidateEvidence,
    DecisionState,
    ReasonCode,
    RunMode,
    evaluate_candidate,
)
from elevenvector_quantitative.features import (
    DATA_CONTRACT_VERSION,
    FEATURE_CONFIGURATION_VERSION,
    DataClass,
    FeatureObservation,
    FeatureSnapshot,
    FeatureState,
    PredictionStage,
)
from elevenvector_quantitative.goal_model import GoalModelInput
from elevenvector_quantitative.market import Market, Outcome
from elevenvector_quantitative.research import m11_ablation_readiness

NOW = datetime(2026, 8, 13, 12, tzinfo=UTC)


def quality(state: ContextQualityState = ContextQualityState.PARTIAL) -> ContextQuality:
    return ContextQuality(
        state,
        "COMPLETE",
        "NOT_APPLICABLE",
        "UNKNOWN",
        "HOME_UNKNOWN/AWAY_UNKNOWN",
        "HOME_INCOMPLETE/AWAY_INCOMPLETE",
        "WEATHER_BACKTEST_INELIGIBLE",
        False,
    )


def context_snapshot(*, neutral: NeutralVenueState = NeutralVenueState.UNKNOWN) -> ContextSnapshot:
    fixture_id = uuid4()
    pressure = TeamPressure(PressureState.INCOMPLETE, None, None, 0, None, None)
    manager = ManagerRegime(ManagerRegimeState.UNKNOWN, None, None, None, None, True)
    weather = WeatherContext(
        WeatherState.WEATHER_BACKTEST_INELIGIBLE, None, None, None, None, None, None
    )
    return ContextSnapshot(
        uuid4(),
        fixture_id,
        NOW,
        PredictionStage.EARLY,
        competition_state=CompetitionState.REGULAR_LEAGUE,
        aggregate=AggregateContext(
            AggregateState.NOT_APPLICABLE,
            None,
            None,
            None,
            None,
            None,
            None,
            QualificationState.NOT_APPLICABLE,
        ),
        neutral_venue_state=neutral,
        rest=RestContext(RestContextState.UNKNOWN, None, None, None),
        home_pressure=pressure,
        away_pressure=pressure,
        home_manager=manager,
        away_manager=manager,
        weather=weather,
        quality=quality(),
        missingness_metadata={},
        provenance={"provider_calls": 0, "network_calls": 0, "ai_calls": 0},
        evidence_cutoff=NOW,
        content_hash="context-test",
    )


def model_input(*, home_advantage: float = 0.18) -> GoalModelInput:
    return GoalModelInput(
        competition_scoring_intercept=0.2,
        home_advantage_log=home_advantage,
        home_attack_log_strength=0.1,
        home_defence_log_strength=0.08,
        away_attack_log_strength=0.04,
        away_defence_log_strength=0.05,
        data_class=DataClass.MODEL_BASIC,
        dixon_coles_rho=-0.04,
    )


def test_zero_context_delta_preserves_m5_input_and_probabilities() -> None:
    baseline = model_input()
    adjusted = apply_context_adjustment(
        baseline, context=context_snapshot(neutral=NeutralVenueState.UNKNOWN)
    )
    assert adjusted.baseline_input is baseline
    assert adjusted.adjusted_input == baseline
    assert adjusted.policy_version == CONTEXT_ADJUSTMENT_POLICY_VERSION
    result = infer_with_context_adjustment(adjusted).result
    assert result is not None
    assert sum(
        (result.one_x_two.home, result.one_x_two.draw, result.one_x_two.away)
    ) == pytest.approx(1)


def test_neutral_venue_removes_home_advantage_exactly_once() -> None:
    baseline = model_input(home_advantage=0.18)
    snapshot = context_snapshot(neutral=NeutralVenueState.TRUE)
    first = apply_context_adjustment(baseline, context=snapshot)
    assert first.neutral_venue_adjustment == pytest.approx(-0.18)
    assert first.adjusted_input.home_advantage_log == 0
    assert first.adjusted_input.away_attack_log_strength == baseline.away_attack_log_strength
    second = apply_context_adjustment(first.adjusted_input, context=snapshot)
    assert second.neutral_venue_adjustment == 0
    assert second.adjusted_input == first.adjusted_input
    expected = infer_with_context_adjustment(
        apply_context_adjustment(model_input(home_advantage=0), context=snapshot)
    ).result
    assert infer_with_context_adjustment(first).result == expected


def test_neutral_unknown_is_not_false_and_guardrail_is_bounded() -> None:
    unknown = apply_context_adjustment(
        model_input(), context=context_snapshot(neutral=NeutralVenueState.UNKNOWN)
    )
    non_neutral = apply_context_adjustment(
        model_input(), context=context_snapshot(neutral=NeutralVenueState.FALSE)
    )
    assert unknown.neutral_venue_adjustment == non_neutral.neutral_venue_adjustment == 0
    with pytest.raises(ContextError, match="guardrail"):
        apply_context_adjustment(
            model_input(home_advantage=0.6),
            context=context_snapshot(neutral=NeutralVenueState.TRUE),
        )


def feature_snapshot(fixture_id: UUID) -> FeatureSnapshot:
    observation = lambda value: FeatureObservation(  # noqa: E731
        value, FeatureState.DERIVED, "days", "schedule"
    )
    return FeatureSnapshot(
        fixture_id,
        NOW,
        PredictionStage.EARLY,
        "features-v1.0.0",
        DATA_CONTRACT_VERSION,
        FEATURE_CONFIGURATION_VERSION,
        DataClass.MODEL_BASIC,
        {
            "fixture": {
                "fixture.neutral_venue": FeatureObservation(
                    None, FeatureState.NOT_APPLICABLE, "binary", "fixture"
                )
            },
            "home": {"schedule.rest_days": observation(6.0)},
            "away": {"schedule.rest_days": observation(3.0)},
        },
        {},
        {"provider_calls": 0},
        {},
        "m4-test",
    )


def test_m11_feature_snapshot_consumes_m4_rest_without_second_rest_delta() -> None:
    context = replace(
        context_snapshot(neutral=NeutralVenueState.FALSE),
        rest=RestContext(RestContextState.REST_ADVANTAGE_HOME, 6.0, 3.0, 3.0),
    )
    baseline = feature_snapshot(context.fixture_id)
    enriched = build_m11_feature_snapshot(baseline, context=context)
    assert enriched.feature_schema_version == M11_FEATURE_SCHEMA_VERSION
    assert (
        enriched.features["home"]["schedule.rest_days"]
        is baseline.features["home"]["schedule.rest_days"]
    )
    assert enriched.features["home"]["context.rest_state"].value == "REST_ADVANTAGE_HOME"
    adjusted = apply_context_adjustment(model_input(), context=context)
    assert adjusted.schedule_home_adjustment == adjusted.schedule_away_adjustment == 0


def test_manager_weather_and_aggregate_state_do_not_invent_coefficients() -> None:
    snapshot = context_snapshot(neutral=NeutralVenueState.FALSE)
    recent_manager = ManagerRegime(ManagerRegimeState.RECENT_CHANGE, "manager-1", NOW, 0, NOW, True)
    weather = WeatherContext(WeatherState.AVAILABLE, NOW, NOW, 8.0, 12.0, 30.0, True)
    snapshot = replace(
        snapshot,
        home_manager=recent_manager,
        weather=weather,
        aggregate=AggregateContext(
            AggregateState.AVAILABLE,
            2,
            0,
            2,
            -2,
            2,
            False,
            QualificationState.AWAY_LEADS,
        ),
    )
    adjusted = apply_context_adjustment(model_input(), context=snapshot)
    assert adjusted.manager_home_adjustment == 0
    assert adjusted.weather_home_adjustment == 0
    assert adjusted.aggregate_home_adjustment == 0


def test_m11_ablation_requires_real_timestamp_safe_history() -> None:
    local = assess_m11_ablation(total_samples=10, timestamp_safe_context_samples=0)
    research = m11_ablation_readiness(total_samples=10, timestamp_safe_context_samples=0)
    assert local["status"] == research["status"] == "INSUFFICIENT_EVIDENCE_FOR_M11_ABLATION"
    assert local["metrics"] is research["metrics"] is None
    assert not local["uplift_claimed"] and not research["uplift_claimed"]


def candidate(**changes) -> CandidateEvidence:
    values = dict(
        fixture_id=uuid4(),
        kickoff_at=NOW.replace(hour=18),
        market=Market.MATCH_RESULT_1X2,
        outcome=Outcome.HOME,
        prediction_snapshot_id=uuid4(),
        market_intelligence_snapshot_id=uuid4(),
        model_probability=0.6,
        market_fair_probability=0.5,
        offered_odds=2.0,
        edge=0.1,
        expected_value=0.2,
        feq=90.0,
        baq=BAQAssessment(90.0, {}, ()),
        prediction_stage=PredictionStage.CONFIRMED_XI,
        calibrated=True,
        production_champion_available=False,
    )
    values.update(changes)
    return CandidateEvidence(**values)


def test_m9_context_gates_and_optional_weather_does_not_block() -> None:
    invalid = evaluate_candidate(
        candidate(context_integrity_valid=False), mode=RunMode.PRODUCTION, as_of=NOW
    )
    assert invalid.state is DecisionState.PASS_DATA
    assert invalid.reason_codes == (ReasonCode.CONTEXT_INTEGRITY_FAILURE,)
    missing = evaluate_candidate(
        candidate(context_required=True, context_evidence_available=False),
        mode=RunMode.PRODUCTION,
        as_of=NOW,
    )
    assert missing.state is DecisionState.WATCH
    assert missing.reason_codes == (ReasonCode.CONTEXT_EVIDENCE_REQUIRED,)
    no_weather = evaluate_candidate(
        candidate(optional_weather_available=False), mode=RunMode.PRODUCTION, as_of=NOW
    )
    assert no_weather.state is DecisionState.WATCH
    assert no_weather.reason_codes == (ReasonCode.NO_PRODUCTION_CHAMPION,)
