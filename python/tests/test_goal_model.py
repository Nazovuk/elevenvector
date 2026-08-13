from __future__ import annotations

import math
import os
import socket
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from elevenvector_quantitative.features import (
    DATA_CONTRACT_VERSION,
    FEATURE_CONFIGURATION_VERSION,
    FEATURE_SCHEMA_VERSION,
    DataClass,
    FeatureObservation,
    FeatureSnapshot,
    FeatureState,
    PredictionStage,
)
from elevenvector_quantitative.goal_model import (
    GOAL_MODEL_CONFIGURATION_VERSION,
    GoalModelConfiguration,
    GoalModelInput,
    GoalModelVariant,
    ModelDiagnosticCode,
    infer_goal_model,
    input_from_feature_snapshot,
    reconstruct_scoreline_probability,
)


def model_input(**changes: object) -> GoalModelInput:
    base = GoalModelInput(
        competition_scoring_intercept=math.log(1.2),
        home_advantage_log=math.log(1.1),
        home_attack_log_strength=0.15,
        home_defence_log_strength=0.05,
        away_attack_log_strength=-0.1,
        away_defence_log_strength=0.1,
        data_class=DataClass.MODEL_BASIC,
    )
    return replace(base, **changes)


def inferred(**changes: object):
    outcome = infer_goal_model(model_input(**changes))
    assert outcome.eligibility.code is ModelDiagnosticCode.OK
    assert outcome.result is not None
    return outcome.result


def test_canonical_eta_equations_and_sign_conventions() -> None:
    result = inferred()
    expected_home = math.exp(math.log(1.2) + math.log(1.1) + 0.15 - 0.1)
    expected_away = math.exp(math.log(1.2) - 0.1 - 0.05)
    assert result.lambda_home == pytest.approx(expected_home)
    assert result.lambda_away == pytest.approx(expected_away)

    assert inferred(home_attack_log_strength=0.3).lambda_home > result.lambda_home
    assert inferred(away_defence_log_strength=0.3).lambda_home < result.lambda_home
    assert inferred(away_attack_log_strength=0.1).lambda_away > result.lambda_away
    assert inferred(home_defence_log_strength=0.3).lambda_away < result.lambda_away
    assert inferred(home_advantage_log=0.3).lambda_home > result.lambda_home
    assert inferred(home_advantage_log=0.3).lambda_away == pytest.approx(result.lambda_away)


def test_neutral_equal_strength_input_is_symmetric() -> None:
    result = inferred(
        competition_scoring_intercept=math.log(1.35),
        home_advantage_log=0.0,
        home_attack_log_strength=0.0,
        home_defence_log_strength=0.0,
        away_attack_log_strength=0.0,
        away_defence_log_strength=0.0,
    )
    assert result.lambda_home == pytest.approx(result.lambda_away)
    assert result.one_x_two.home == pytest.approx(result.one_x_two.away, abs=1e-12)


def test_independent_poisson_matches_analytic_btts_and_total_goals() -> None:
    configuration = GoalModelConfiguration(tail_tolerance=1e-12)
    outcome = infer_goal_model(
        model_input(), variant=GoalModelVariant.INDEPENDENT_POISSON, configuration=configuration
    )
    assert outcome.result is not None
    result = outcome.result
    analytic_btts = (1 - math.exp(-result.lambda_home)) * (1 - math.exp(-result.lambda_away))
    combined = result.lambda_home + result.lambda_away
    analytic_over = 1 - math.exp(-combined) * (1 + combined + combined**2 / 2)
    assert result.btts.yes == pytest.approx(analytic_btts, abs=2e-12)
    assert result.over_under_2_5.yes == pytest.approx(analytic_over, abs=2e-12)


def test_score_matrix_and_derived_markets_are_coherent() -> None:
    result = inferred()
    assert all(probability >= 0 for row in result.joint_score_probabilities for probability in row)
    matrix_mass = math.fsum(
        probability for row in result.joint_score_probabilities for probability in row
    )
    assert matrix_mass == pytest.approx(1.0, abs=1e-12)
    one_x_two_mass = result.one_x_two.home + result.one_x_two.draw + result.one_x_two.away
    assert one_x_two_mass == pytest.approx(1.0)
    assert result.btts.yes + result.btts.no == pytest.approx(1.0)
    assert result.over_under_2_5.yes + result.over_under_2_5.no == pytest.approx(1.0)


def test_scoreline_reconstruction_reuses_frozen_m5_matrix() -> None:
    result = inferred(dixon_coles_rho=-0.05)
    probability = reconstruct_scoreline_probability(
        home_goals=2,
        away_goals=1,
        lambda_home=result.lambda_home,
        lambda_away=result.lambda_away,
        variant=result.variant,
        dixon_coles_rho=result.dixon_coles_rho,
    )
    assert probability == pytest.approx(result.joint_score_probabilities[2][1])
    assert (
        reconstruct_scoreline_probability(
            home_goals=result.score_grid_max + 1,
            away_goals=0,
            lambda_home=result.lambda_home,
            lambda_away=result.lambda_away,
            variant=result.variant,
            dixon_coles_rho=result.dixon_coles_rho,
        )
        is None
    )


def test_dixon_coles_zero_rho_matches_independent_poisson_exactly() -> None:
    independent = infer_goal_model(model_input(), variant=GoalModelVariant.INDEPENDENT_POISSON)
    dc = infer_goal_model(model_input(), variant=GoalModelVariant.DIXON_COLES)
    assert independent.result is not None and dc.result is not None
    assert dc.result.joint_score_probabilities == independent.result.joint_score_probabilities
    assert dc.result.one_x_two == independent.result.one_x_two
    assert dc.result.btts == independent.result.btts
    assert dc.result.over_under_2_5 == independent.result.over_under_2_5


def test_dixon_coles_changes_only_low_scores_before_normalisation() -> None:
    input_value = model_input(dixon_coles_rho=-0.05)
    independent = infer_goal_model(input_value, variant=GoalModelVariant.INDEPENDENT_POISSON)
    dc = infer_goal_model(input_value, variant=GoalModelVariant.DIXON_COLES)
    assert independent.result is not None and dc.result is not None
    raw_scale = dc.result.raw_grid_probability_mass / independent.result.raw_grid_probability_mass
    expected_tau = {
        (0, 0): 1
        - (
            independent.result.lambda_home
            * independent.result.lambda_away
            * input_value.dixon_coles_rho
        ),
        (0, 1): 1 + independent.result.lambda_home * input_value.dixon_coles_rho,
        (1, 0): 1 + independent.result.lambda_away * input_value.dixon_coles_rho,
        (1, 1): 1 - input_value.dixon_coles_rho,
    }
    for home_score in range(5):
        for away_score in range(5):
            ratio = (
                dc.result.joint_score_probabilities[home_score][away_score]
                * raw_scale
                / independent.result.joint_score_probabilities[home_score][away_score]
            )
            assert ratio == pytest.approx(expected_tau.get((home_score, away_score), 1.0))


def test_invalid_dixon_coles_rho_is_rejected_without_clipping() -> None:
    outcome = infer_goal_model(
        model_input(dixon_coles_rho=10.0), variant=GoalModelVariant.DIXON_COLES
    )
    assert outcome.result is None
    assert outcome.eligibility.code is ModelDiagnosticCode.INVALID_DC_RHO


def test_adaptive_grid_meets_tail_tolerance_and_reports_hard_failure() -> None:
    configuration = GoalModelConfiguration(tail_tolerance=1e-12, maximum_score_grid_max=64)
    outcome = infer_goal_model(model_input(), configuration=configuration)
    assert outcome.result is not None
    assert outcome.result.omitted_joint_tail_probability <= configuration.tail_tolerance
    assert outcome.result.score_grid_max >= configuration.initial_score_grid_max

    failure = infer_goal_model(
        model_input(),
        configuration=GoalModelConfiguration(tail_tolerance=1e-16, maximum_score_grid_max=4),
    )
    assert failure.result is None
    assert failure.eligibility.code is ModelDiagnosticCode.TAIL_TOLERANCE_FAILURE


def test_extreme_and_nonfinite_intensities_are_diagnostics() -> None:
    extreme = infer_goal_model(model_input(competition_scoring_intercept=math.log(20.0)))
    assert extreme.eligibility.code is ModelDiagnosticCode.EXTREME_INTENSITY
    nonfinite = infer_goal_model(model_input(competition_scoring_intercept=1000.0))
    assert nonfinite.eligibility.code is ModelDiagnosticCode.NONFINITE_INTENSITY


def test_frozen_input_reproduces_exactly_and_has_no_market_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("M5 inference must not access credentials or the network")

    monkeypatch.setattr(os, "getenv", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    first = inferred()
    second = inferred()
    assert first == second
    assert not hasattr(model_input(), "market_odds")
    assert "market" not in GoalModelInput.__dataclass_fields__


def feature_snapshot() -> FeatureSnapshot:
    def observation(value: float) -> FeatureObservation:
        return FeatureObservation(
            value, FeatureState.DERIVED, "log_intensity", "test", sample_count=10
        )

    features = {
        "fixture": {
            "fixture.neutral_venue": FeatureObservation(
                None, FeatureState.NOT_APPLICABLE, "binary", "fixture"
            )
        },
        "competition": {
            "competition.goal_rate_home": FeatureObservation(
                1.5, FeatureState.DERIVED, "goals_per_match", "competition", 10
            ),
            "competition.goal_rate_away": FeatureObservation(
                1.2, FeatureState.DERIVED, "goals_per_match", "competition", 10
            ),
            "competition.home_advantage_log": observation(math.log(1.5 / 1.2)),
        },
        "home": {
            "team.attack_state": observation(0.1),
            "team.defence_state": observation(0.05),
        },
        "away": {
            "team.attack_state": observation(-0.05),
            "team.defence_state": observation(0.1),
        },
    }
    return FeatureSnapshot(
        fixture_id=uuid4(),
        prediction_timestamp=datetime(2026, 8, 12, tzinfo=UTC),
        prediction_stage=PredictionStage.EARLY,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        data_contract_version=DATA_CONTRACT_VERSION,
        feature_configuration_version=FEATURE_CONFIGURATION_VERSION,
        data_class=DataClass.MODEL_BASIC,
        features=features,
        missingness_metadata={},
        provenance_summary={"provider_calls": 0, "network_calls": 0},
        feq_inputs={},
        content_hash="frozen-feature-snapshot",
    )


def test_m4_bridge_uses_only_core_values_and_missing_xg_is_not_a_blocker() -> None:
    snapshot = feature_snapshot()
    bridge = input_from_feature_snapshot(snapshot)
    assert bridge.eligibility.code is ModelDiagnosticCode.OK
    assert bridge.input is not None
    assert bridge.input.competition_scoring_intercept == pytest.approx(math.log(1.2))
    assert bridge.input.home_advantage_log == pytest.approx(math.log(1.5 / 1.2))
    assert bridge.input.configuration_version == GOAL_MODEL_CONFIGURATION_VERSION
    outcome = infer_goal_model(bridge.input)
    assert outcome.result is not None


def test_m4_neutral_venue_removes_generic_home_advantage() -> None:
    snapshot = feature_snapshot()
    neutral = replace(
        snapshot,
        features={
            **snapshot.features,
            "fixture": {
                "fixture.neutral_venue": FeatureObservation(
                    True, FeatureState.OBSERVED, "binary", "fixture"
                )
            },
        },
    )
    bridge = input_from_feature_snapshot(neutral)
    assert bridge.input is not None
    assert bridge.input.home_advantage_log == 0.0


def test_m4_bridge_returns_structured_missingness_and_rejects_market_injection() -> None:
    snapshot = feature_snapshot()
    broken = replace(
        snapshot,
        features={
            **snapshot.features,
            "home": {
                **snapshot.features["home"],
                "team.attack_state": FeatureObservation(
                    None, FeatureState.MISSING_PROVIDER_GAP, "log_intensity", "test"
                ),
            },
        },
    )
    missing = input_from_feature_snapshot(broken)
    assert missing.input is None
    assert missing.eligibility.code is ModelDiagnosticCode.INSUFFICIENT_FEATURES

    injected = replace(
        snapshot,
        features={
            **snapshot.features,
            "home": {
                **snapshot.features["home"],
                "market.wh_odds_1x2": FeatureObservation(
                    2.0, FeatureState.OBSERVED, "odds", "market"
                ),
            },
        },
    )
    market = input_from_feature_snapshot(injected)
    assert market.input is None
    assert market.eligibility.code is ModelDiagnosticCode.INVALID_INPUT
