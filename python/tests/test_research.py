from __future__ import annotations

import math
import socket
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid5

import pytest

from elevenvector_quantitative.features import (
    DATA_CONTRACT_VERSION,
    FEATURE_SCHEMA_VERSION,
    DataClass,
)
from elevenvector_quantitative.goal_model import GoalModelInput
from elevenvector_quantitative.research import (
    ActualOutcome,
    BenchmarkModel,
    BenchmarkPrediction,
    CandidateCoverage,
    DevelopmentDataset,
    FixtureScope,
    ForecastDiagnostic,
    GoalHyperparameterCandidate,
    ResearchSample,
    ResearchStatus,
    WalkForwardConfiguration,
    binary_brier,
    binary_log_loss,
    build_evaluation_report,
    build_shadow_activation_report,
    build_walk_forward_plan,
    candidate_grid_diagnostics,
    candidate_scope_coverage,
    canonical_shadow_candidate_grid,
    dataset_fingerprint,
    evaluate_predictions,
    fit_goal_parameters,
    fit_platt_calibrator,
    fit_provisional_shadow_goal_parameters,
    fit_selected_shadow_goal_parameters,
    fit_temperature_calibrator,
    isotonic_candidate_status,
    matched_development_comparison,
    multiclass_brier,
    multiclass_log_loss,
    multiclass_reliability_diagnostics,
    ranked_probability_score,
    reliability_diagnostics,
    select_hyperparameters,
    team_effect_diagnostics,
    write_evaluation_report,
)

NAMESPACE = UUID("f6a398e8-0652-48bb-ab33-f56823c7c2b3")
COMPETITION_ID = uuid5(NAMESPACE, "competition")
SEASON_ID = uuid5(NAMESPACE, "season")
TEAMS = tuple(uuid5(NAMESPACE, f"team-{index}") for index in range(4))


def sample(
    index: int, *, home_goals: int | None = None, away_goals: int | None = None
) -> ResearchSample:
    home_team = TEAMS[index % len(TEAMS)]
    away_team = TEAMS[(index + 1) % len(TEAMS)]
    home = home_goals if home_goals is not None else (3 if home_team == TEAMS[0] else index % 2)
    away = away_goals if away_goals is not None else (index + 1) % 2
    kickoff = datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=index)
    outcome = (
        ActualOutcome.HOME
        if home > away
        else ActualOutcome.AWAY
        if home < away
        else ActualOutcome.DRAW
    )
    return ResearchSample(
        fixture_id=uuid5(NAMESPACE, f"fixture-{index}"),
        competition_id=COMPETITION_ID,
        competition_season_id=SEASON_ID,
        competition_name="Test League",
        season_label="2024",
        home_team_id=home_team,
        away_team_id=away_team,
        kickoff=kickoff,
        prediction_cutoff=kickoff - timedelta(minutes=1),
        feature_snapshot_hash=f"feature-{index}",
        m5_input=GoalModelInput(
            competition_scoring_intercept=math.log(1.2),
            home_advantage_log=0.1,
            home_attack_log_strength=0.0,
            home_defence_log_strength=0.0,
            away_attack_log_strength=0.0,
            away_defence_log_strength=0.0,
            data_class=DataClass.MODEL_BASIC,
        ),
        home_elo=1500.0,
        away_elo=1500.0,
        actual_home_goals=home,
        actual_away_goals=away,
        actual_outcome=outcome,
        actual_btts=home > 0 and away > 0,
        actual_over_2_5=home + away >= 3,
        data_class=DataClass.MODEL_BASIC,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        data_contract_version=DATA_CONTRACT_VERSION,
        target_observed_at=kickoff + timedelta(hours=2),
        status=ResearchStatus.OK,
        reason="eligible",
    )


def small_configuration() -> WalkForwardConfiguration:
    return WalkForwardConfiguration(
        minimum_training_samples=8,
        validation_samples=4,
        step_samples=4,
        final_holdout_samples=4,
        minimum_reporting_samples=4,
    )


def test_walk_forward_is_chronological_deterministic_and_isolates_holdout() -> None:
    samples = tuple(sample(index) for index in range(24))
    first = build_walk_forward_plan(tuple(reversed(samples)), small_configuration())
    second = build_walk_forward_plan(samples, small_configuration())
    assert first == second
    assert first.status is ResearchStatus.OK
    assert first.final_holdout.samples
    development_ids = {value.fixture_id for value in first.development.samples}
    holdout_ids = {value.fixture_id for value in first.final_holdout.samples}
    assert development_ids.isdisjoint(holdout_ids)
    for fold in first.development.folds:
        assert fold.training_samples[-1].kickoff < fold.validation_samples[0].kickoff
        assert list(fold.training_samples) == sorted(
            fold.training_samples, key=lambda value: value.kickoff
        )


def test_provisional_shadow_fit_uses_only_eligible_results_without_claiming_selection() -> None:
    values = tuple(sample(index) for index in range(6))
    report = build_shadow_activation_report(samples=values, code_commit="m13-1-test")
    first = fit_provisional_shadow_goal_parameters(values)
    second = fit_provisional_shadow_goal_parameters(tuple(reversed(values)))
    activation = report["shadow_activation"]
    assert first == second
    assert first.rho == 0.0
    assert first.training_cutoff == max(value.target_observed_at for value in values)
    assert activation["fit_sample_count"] == 6
    assert activation["m6_eligible_sample_count"] == 6
    assert activation["fit_dataset_fingerprint"] == dataset_fingerprint(values)
    assert activation["model_variant"] == "INDEPENDENT_POISSON"
    assert activation["permission"] == "SHADOW_ONLY"
    assert activation["production_promotion_allowed"] is False
    assert activation["performance_claimed"] is False
    assert activation["calibration_state"] == "UNAVAILABLE"


def test_provisional_shadow_fit_rejects_ineligible_only_history() -> None:
    values = tuple(
        replace(
            sample(index),
            m5_input=None,
            data_class=DataClass.MODEL_DEGRADED,
            status=ResearchStatus.INSUFFICIENT_FEATURES,
        )
        for index in range(3)
    )
    with pytest.raises(ValueError, match="eligible completed fixtures"):
        fit_provisional_shadow_goal_parameters(values)


def test_walk_forward_never_splits_simultaneous_kickoffs_or_exposes_shuffle() -> None:
    samples = [sample(index) for index in range(24)]
    for left, right in ((7, 8), (19, 20)):
        shared_kickoff = samples[left].kickoff
        samples[right] = replace(
            samples[right],
            kickoff=shared_kickoff,
            prediction_cutoff=shared_kickoff - timedelta(minutes=1),
            target_observed_at=shared_kickoff + timedelta(hours=2),
        )
    plan = build_walk_forward_plan(tuple(reversed(samples)), small_configuration())
    assert plan.status is ResearchStatus.OK
    for fold in plan.development.folds:
        assert {value.kickoff for value in fold.training_samples}.isdisjoint(
            value.kickoff for value in fold.validation_samples
        )
    assert {value.kickoff for value in plan.development.samples}.isdisjoint(
        value.kickoff for value in plan.final_holdout.samples
    )
    assert {"shuffle", "random_seed", "random_state"}.isdisjoint(
        WalkForwardConfiguration.__dataclass_fields__
    )


def test_final_holdout_cannot_influence_hyperparameter_selection() -> None:
    samples = tuple(sample(index) for index in range(24))
    original = build_walk_forward_plan(samples, small_configuration())
    changed = replace(
        original,
        final_holdout=replace(
            original.final_holdout,
            samples=tuple(
                replace(
                    value,
                    actual_home_goals=20,
                    actual_away_goals=0,
                    actual_outcome=ActualOutcome.HOME,
                )
                for value in original.final_holdout.samples
            ),
        ),
    )
    candidates = (GoalHyperparameterCandidate(30, 0.1), GoalHyperparameterCandidate(90, 1.0))
    assert select_hyperparameters(original.development, candidates) == select_hyperparameters(
        changed.development, candidates
    )


def test_candidate_records_and_tie_breaking_are_deterministic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import elevenvector_quantitative.research as research_module

    plan = build_walk_forward_plan(
        tuple(sample(index) for index in range(24)), small_configuration()
    )
    fixed_candidate = GoalHyperparameterCandidate(90, 0.1)
    real_benchmark_predictions = research_module.benchmark_predictions

    def fixed_predictions(training, validation, _candidate):
        return real_benchmark_predictions(training, validation, fixed_candidate)

    monkeypatch.setattr(research_module, "benchmark_predictions", fixed_predictions)
    candidates = (
        GoalHyperparameterCandidate(90, 1.0),
        GoalHyperparameterCandidate(30, 0.1),
        GoalHyperparameterCandidate(30, 0.01),
    )
    first = select_hyperparameters(plan.development, candidates)
    second = select_hyperparameters(plan.development, tuple(reversed(candidates)))
    assert first == second
    assert first.selected == GoalHyperparameterCandidate(30, 0.01)
    assert tuple(value.candidate for value in first.evaluations) == tuple(sorted(candidates))
    assert all(value.fold_log_losses for value in first.evaluations)


def test_insufficient_history_is_reported_without_weakening_protocol() -> None:
    plan = build_walk_forward_plan(
        tuple(sample(index) for index in range(5)), small_configuration()
    )
    assert plan.status is ResearchStatus.INSUFFICIENT_EVIDENCE
    assert not plan.development.folds
    assert not plan.final_holdout.samples


def test_fitted_goal_parameters_are_finite_identifiable_and_directional() -> None:
    values = tuple(sample(index) for index in range(20))
    fitted = fit_goal_parameters(values, GoalHyperparameterCandidate(90, 1.0), iterations=300)
    parameters = (
        *fitted.competition_intercepts.values(),
        *fitted.home_advantages.values(),
        *fitted.attack.values(),
        *fitted.defence.values(),
        fitted.rho,
    )
    assert all(math.isfinite(value) for value in parameters)
    assert math.fsum(fitted.attack.values()) == pytest.approx(0.0, abs=1e-12)
    assert math.fsum(fitted.defence.values()) == pytest.approx(0.0, abs=1e-12)
    assert fitted.attack[TEAMS[0]] > fitted.attack[TEAMS[2]]
    assert -0.3 <= fitted.rho <= 0.3
    assert fitted.home_advantages[COMPETITION_ID] > -1.0


def test_m13_5_uses_only_the_complete_canonical_regularization_grid() -> None:
    candidates = canonical_shadow_candidate_grid()
    assert len(candidates) == 9
    assert {value.half_life_days for value in candidates} == {30.0, 90.0, 180.0}
    assert {value.l2_penalty for value in candidates} == {0.01, 0.1, 1.0}
    assert {(value.half_life_days, value.l2_penalty) for value in candidates} == {
        (half_life, l2_penalty)
        for half_life in (30.0, 90.0, 180.0)
        for l2_penalty in (0.01, 0.1, 1.0)
    }


def test_m13_5_distinguishes_fitted_team_effects_from_explicit_zero_fallback() -> None:
    fitted = fit_goal_parameters(
        tuple(sample(index) for index in range(20)),
        GoalHyperparameterCandidate(90.0, 1.0),
        iterations=300,
    )
    fitted_profile = team_effect_diagnostics(fitted)
    pooled_profile = team_effect_diagnostics(
        replace(
            fitted,
            attack={team_id: 0.0 for team_id in fitted.attack},
            defence={team_id: 0.0 for team_id in fitted.defence},
        )
    )
    assert fitted_profile.nonzero_attack_count > 0
    assert fitted_profile.nonzero_defence_count > 0
    assert pooled_profile.nonzero_attack_count == 0
    assert pooled_profile.nonzero_defence_count == 0
    assert pooled_profile.zero_attack_count == pooled_profile.team_count
    assert pooled_profile.zero_defence_count == pooled_profile.team_count


def test_m13_5_candidate_grid_is_deterministic_and_b2_b3_are_numerically_valid() -> None:
    values = tuple(sample(index) for index in range(20))
    candidates = (
        GoalHyperparameterCandidate(30.0, 0.01),
        GoalHyperparameterCandidate(180.0, 1.0),
    )
    first = candidate_grid_diagnostics(values, candidates=candidates, iterations=120)
    second = candidate_grid_diagnostics(
        tuple(reversed(values)), candidates=candidates, iterations=120
    )
    assert first == second
    assert all(value.numerically_valid for value in first)
    assert all(math.isfinite(value.independent_scoreline_nll) for value in first)
    assert all(math.isfinite(value.dixon_coles_scoreline_nll) for value in first)
    assert all(value.differentiation.fixture_count == len(values) for value in first)
    assert all(value.differentiation.distinct_probability_count > 1 for value in first)


def test_m13_5_candidate_coverage_rejects_unseen_scope_without_pooling() -> None:
    fitted = fit_goal_parameters(
        tuple(sample(index) for index in range(20)),
        GoalHyperparameterCandidate(90.0, 0.1),
        iterations=120,
    )
    fixtures = (
        FixtureScope(uuid5(NAMESPACE, "covered"), COMPETITION_ID, TEAMS[0], TEAMS[1]),
        FixtureScope(
            uuid5(NAMESPACE, "unseen"),
            COMPETITION_ID,
            TEAMS[0],
            uuid5(NAMESPACE, "unseen-team"),
        ),
    )
    assert candidate_scope_coverage(fitted, fixtures) == CandidateCoverage(
        fixture_count=2,
        covered_count=1,
        coverage_share=0.5,
        uncovered_fixture_ids=(fixtures[1].fixture_id,),
    )


def test_m13_7_selected_b3_refit_is_deterministic_and_preserves_team_effects() -> None:
    values = tuple(sample(index) for index in range(120))
    candidate = GoalHyperparameterCandidate(30.0, 1.0)
    first = fit_selected_shadow_goal_parameters(values, candidate, iterations=120)
    second = fit_selected_shadow_goal_parameters(tuple(reversed(values)), candidate, iterations=120)
    assert first == second
    assert first.rho != 0.0
    assert first.training_cutoff == max(value.target_observed_at for value in values)
    profile = team_effect_diagnostics(first)
    assert profile.nonzero_attack_count == profile.team_count
    assert profile.nonzero_defence_count == profile.team_count
    unseen = uuid5(NAMESPACE, "m13-7-unseen-team")
    assert unseen not in first.attack and unseen not in first.defence


def test_m13_5_matched_development_comparison_never_uses_holdout() -> None:
    plan = build_walk_forward_plan(
        tuple(sample(index) for index in range(24)), small_configuration()
    )
    result = matched_development_comparison(
        plan.development, GoalHyperparameterCandidate(90.0, 0.1)
    )
    assert result["status"] == ResearchStatus.OK.value
    assert result["matched_sample_count"] > 0
    assert set(result["metrics"]) == {
        "B0_COMPETITION_PRIOR",
        "B1_ELO",
        "B2_INDEPENDENT_POISSON",
        "B3_DIXON_COLES",
    }
    assert {value["sample_count"] for value in result["metrics"].values()} == {
        result["matched_sample_count"]
    }
    insufficient = matched_development_comparison(
        DevelopmentDataset((), ()), GoalHyperparameterCandidate(90.0, 0.1)
    )
    assert insufficient["status"] == ResearchStatus.INSUFFICIENT_EVIDENCE.value
    assert insufficient["metrics"] == {}


def test_m13_5_probability_diagnostic_rejects_simplex_break() -> None:
    from elevenvector_quantitative.research import forecast_differentiation

    with pytest.raises(ValueError, match="sum to one"):
        forecast_differentiation(
            (
                ForecastDiagnostic(
                    fixture_id=uuid5(NAMESPACE, "invalid-simplex"),
                    one_x_two=(0.6, 0.3, 0.2),
                    lambdas=(1.2, 1.0),
                    uses_nonzero_team_effect=True,
                    uses_pooled_fallback=False,
                ),
            )
        )


def test_proper_scoring_metrics_match_known_toy_cases() -> None:
    probabilities = [(0.7, 0.2, 0.1), (0.1, 0.2, 0.7)]
    outcomes = [ActualOutcome.HOME, ActualOutcome.AWAY]
    assert multiclass_log_loss(probabilities, outcomes) == pytest.approx(-math.log(0.7))
    assert multiclass_brier(probabilities, outcomes) == pytest.approx(0.14)
    assert ranked_probability_score(probabilities, outcomes) == pytest.approx(0.10)
    assert binary_log_loss([0.8, 0.2], [True, False]) == pytest.approx(-math.log(0.8))
    assert binary_brier([0.8, 0.2], [True, False]) == pytest.approx(0.04)


def test_scoreline_nll_and_metric_aggregation_are_correct() -> None:
    value = sample(0, home_goals=2, away_goals=1)
    prediction = BenchmarkPrediction(
        fixture_id=value.fixture_id,
        model=BenchmarkModel.B3_DIXON_COLES,
        one_x_two=(0.6, 0.25, 0.15),
        btts=0.7,
        over_2_5=0.55,
        actual_outcome=value.actual_outcome,
        actual_btts=value.actual_btts,
        actual_over_2_5=value.actual_over_2_5,
        actual_home_goals=2,
        actual_away_goals=1,
        data_class=value.data_class,
        competition_id=value.competition_id,
        scoreline_probability=0.12,
    )
    metrics = evaluate_predictions([prediction])
    assert metrics.status is ResearchStatus.OK
    assert metrics.scoreline_nll == pytest.approx(-math.log(0.12))


def test_calibration_diagnostics_detect_overconfidence_and_use_stable_bins() -> None:
    perfect = reliability_diagnostics([0.0] * 5 + [1.0] * 5, [False] * 5 + [True] * 5)
    overconfident = reliability_diagnostics([0.99] * 10, [True] * 5 + [False] * 5)
    assert perfect.expected_calibration_error == 0.0
    assert overconfident.expected_calibration_error > 0.4
    multiclass = multiclass_reliability_diagnostics(
        [(0.8, 0.1, 0.1), (0.1, 0.1, 0.8)],
        [ActualOutcome.HOME, ActualOutcome.AWAY],
    )
    assert multiclass.sample_count == 6
    assert len(multiclass.bins) == 10


def test_platt_and_temperature_calibration_are_finite_and_oof_labelled() -> None:
    binary_probabilities = [0.1, 0.2, 0.7, 0.8] * 5
    binary_outcomes = [False, False, True, True] * 5
    platt = fit_platt_calibrator(binary_probabilities, binary_outcomes)
    temperature = fit_temperature_calibrator(
        [(0.8, 0.1, 0.1), (0.1, 0.2, 0.7)] * 5,
        [ActualOutcome.HOME, ActualOutcome.AWAY] * 5,
    )
    assert math.isfinite(platt.intercept) and math.isfinite(platt.slope)
    assert math.isfinite(platt.apply(0.5))
    assert platt.fit_source == "OOF_DEVELOPMENT_ONLY"
    assert 0.5 <= temperature.temperature <= 3.0
    assert math.fsum(temperature.apply((0.5, 0.3, 0.2))) == pytest.approx(1.0)
    assert isotonic_candidate_status(999) is ResearchStatus.INSUFFICIENT_EVIDENCE
    assert isotonic_candidate_status(1_000) is ResearchStatus.OK


def test_report_hash_is_reproducible_and_records_zero_external_cost() -> None:
    samples = tuple(sample(index) for index in range(24))
    plan = build_walk_forward_plan(samples, small_configuration())
    candidates = (GoalHyperparameterCandidate(90, 0.1),)
    first = build_evaluation_report(
        samples=samples,
        plan=plan,
        code_commit="test-commit",
        candidates=candidates,
        created_at=datetime(2025, 1, 1, tzinfo=UTC),
    )
    second = build_evaluation_report(
        samples=samples,
        plan=plan,
        code_commit="test-commit",
        candidates=candidates,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert first["report_id"] == second["report_id"]
    assert first["created_at"] != second["created_at"]
    assert first["calibration_candidates"]["fit_source"] == "OOF_DEVELOPMENT_ONLY"
    assert first["cost_compute_summary"]["provider_calls"] == 0
    assert first["cost_compute_summary"]["external_cost_gbp"] == 0.0


def test_report_artifacts_are_immutable_and_idempotent(tmp_path) -> None:
    samples = tuple(sample(index) for index in range(5))
    plan = build_walk_forward_plan(samples, small_configuration())
    first = build_evaluation_report(
        samples=samples,
        plan=plan,
        code_commit="test-commit",
        candidates=(GoalHyperparameterCandidate(90, 0.1),),
        created_at=datetime(2025, 1, 1, tzinfo=UTC),
    )
    second = {**first, "created_at": datetime(2026, 1, 1, tzinfo=UTC).isoformat()}
    first_paths = write_evaluation_report(first, tmp_path)
    second_paths = write_evaluation_report(second, tmp_path)
    assert first_paths == second_paths
    assert first_paths[0].read_text(encoding="utf-8").count(first["report_id"]) == 1


def test_research_core_has_no_network_or_credential_dependency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("research core must remain local-only")

    monkeypatch.setattr(socket, "socket", forbidden)
    development = DevelopmentDataset(
        samples=tuple(sample(index) for index in range(12)),
        folds=build_walk_forward_plan(
            tuple(sample(index) for index in range(20)), small_configuration()
        ).development.folds,
    )
    selection = select_hyperparameters(development, (GoalHyperparameterCandidate(90, 0.1),))
    assert selection.selected == GoalHyperparameterCandidate(90, 0.1)


def test_small_development_research_run_completes_promptly() -> None:
    plan = build_walk_forward_plan(
        tuple(sample(index) for index in range(24)), small_configuration()
    )
    started = time.monotonic()
    selection = select_hyperparameters(
        plan.development,
        (
            GoalHyperparameterCandidate(30, 0.01),
            GoalHyperparameterCandidate(90, 0.1),
        ),
    )
    elapsed = time.monotonic() - started
    assert selection.evaluations
    assert elapsed < 5.0


def test_strict_goal_prediction_rejects_unseen_and_incomplete_team_maps() -> None:
    from elevenvector_quantitative.goal_model import GoalModelVariant
    from elevenvector_quantitative.research import predict_goal_model

    parameters = fit_goal_parameters(
        tuple(sample(i) for i in range(8)), GoalHyperparameterCandidate(30, 1), iterations=10
    )
    unseen = replace(sample(9), home_team_id=uuid5(NAMESPACE, "unseen"))
    assert (
        predict_goal_model(
            unseen, parameters, GoalModelVariant.INDEPENDENT_POISSON, strict_team_scope=True
        )
        is None
    )
    assert (
        predict_goal_model(
            unseen, parameters, GoalModelVariant.INDEPENDENT_POISSON, strict_team_scope=False
        )
        is not None
    )
    missing_defence = replace(parameters, defence={})
    assert (
        predict_goal_model(
            sample(9), missing_defence, GoalModelVariant.INDEPENDENT_POISSON, strict_team_scope=True
        )
        is None
    )


def test_checkpoint_observation_preserves_fitter_and_initialization() -> None:
    from elevenvector_quantitative.research import _fit_goal_parameters_from_samples

    values = tuple(sample(i) for i in range(12))
    candidate = GoalHyperparameterCandidate(30, 1)
    checkpoints = []
    traced = _fit_goal_parameters_from_samples(
        values,
        candidate,
        iterations=20,
        checkpoint_iterations=frozenset({10, 20}),
        checkpoint_callback=checkpoints.append,
    )
    assert checkpoints[0] == _fit_goal_parameters_from_samples(values, candidate, iterations=10)
    assert (
        checkpoints[1]
        == traced
        == _fit_goal_parameters_from_samples(values, candidate, iterations=20)
    )
    with pytest.raises(ValueError, match="bounded"):
        _fit_goal_parameters_from_samples(
            values, candidate, iterations=20, checkpoint_iterations=frozenset({21})
        )


def test_strict_matching_intersects_models_and_candidates_without_fabrication() -> None:
    from elevenvector_quantitative.research import benchmark_predictions
    from elevenvector_quantitative.strict_research import matched_ids, scope_exclusions

    training = tuple(sample(i) for i in range(8))
    known = sample(9)
    unseen = replace(sample(10), away_team_id=uuid5(NAMESPACE, "unseen"))
    rows = benchmark_predictions(
        training, (known, unseen), GoalHyperparameterCandidate(30, 1), strict_team_scope=True
    )
    assert matched_ids([rows]) == frozenset({known.fixture_id})
    incomplete = tuple(p for p in rows if p.model is not BenchmarkModel.B3_DIXON_COLES)
    assert not matched_ids([rows, incomplete])
    exclusions = scope_exclusions(training, (known, unseen))
    assert len(exclusions) == 1 and exclusions[0]["unseen"] == "AWAY"
    assert exclusions[0]["legacy_zero_fallback"] is True


def test_strict_research_selection_is_holdout_blind_and_local(monkeypatch) -> None:
    import elevenvector_quantitative.strict_research as strict

    values = tuple(sample(i) for i in range(24))
    plan = build_walk_forward_plan(values, small_configuration())
    monkeypatch.setattr(strict, "build_walk_forward_plan", lambda _: plan)
    monkeypatch.setattr(
        strict, "canonical_shadow_candidate_grid", lambda: (GoalHyperparameterCandidate(30, 1),)
    )
    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *args, **kwargs: pytest.fail("strict research attempted network access"),
    )
    first = strict.build_strict_report(values)
    plan = replace(
        plan,
        final_holdout=replace(
            plan.final_holdout,
            samples=tuple(
                replace(
                    s, actual_home_goals=20, actual_away_goals=0, actual_outcome=ActualOutcome.HOME
                )
                for s in plan.final_holdout.samples
            ),
        ),
    )
    second = strict.build_strict_report(values)
    assert first["strict_ranking"] == second["strict_ranking"]
    assert first["selected_model"] == second["selected_model"]
    assert first["selected_candidate"] == second["selected_candidate"]
    assert first["holdout"] != second["holdout"]
    assert first["holdout_used_for_selection"] is False
    assert first["database_calls"] == first["provider_calls"] == 0


def test_legacy_b3_selection_is_not_confused_with_family_winner() -> None:
    from elevenvector_quantitative.strict_research import finalize_selection_report

    payload = {
        "strict_b3_ranking": [{"candidate": {"half_life_days": 30.0, "l2_penalty": 1.0}}],
        "selected_model": "B1_ELO",
        "holdout": {
            "30/1": {"candidate": {"half_life_days": 30.0, "l2_penalty": 1.0}},
            "30/0.01": {"candidate": {"half_life_days": 30.0, "l2_penalty": 0.01}},
        },
    }
    report = finalize_selection_report(payload)
    assert report["selection_verdict"] == "LEGACY_SELECTION_STILL_VALID"
    assert report["b3_wins_strict_family_comparison"] is False
    assert set(report["holdout"]) == {"30/1"}
    payload["strict_b3_ranking"][0]["candidate"]["half_life_days"] = 90.0
    assert finalize_selection_report(payload)["selection_verdict"] == "LEGACY_SELECTION_INVALIDATED"
