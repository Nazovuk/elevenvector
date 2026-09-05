from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from uuid import uuid5

import pytest
from test_registry import feature_snapshot
from test_research import COMPETITION_ID, NAMESPACE, sample

from elevenvector_quantitative.features import DATA_CONTRACT_VERSION, FEATURE_SCHEMA_VERSION
from elevenvector_quantitative.finite_artifact import (
    create_certified_artifact,
    fit_until_objective_certificate,
    numerical_audit,
)
from elevenvector_quantitative.finite_research import FINITE_RESEARCH_POLICY_VERSION
from elevenvector_quantitative.finite_support import (
    FINITE_SUPPORT_POLICY_VERSION,
    finite_support_scope,
)
from elevenvector_quantitative.goal_model import GOAL_MODEL_SPECIFICATION_VERSION, GoalModelVariant
from elevenvector_quantitative.registry import CompatibilityError, infer_with_artifact
from elevenvector_quantitative.research import (
    GoalHyperparameterCandidate,
    _fit_goal_parameters_from_samples,
    _hash,
    dataset_fingerprint,
    predict_goal_model,
)


def scope(rows):
    return finite_support_scope(rows, available_by=max(s.target_observed_at for s in rows))


@pytest.mark.parametrize(
    "score,reasons",
    [
        ((1, 0), ["ZERO_AWAY_GOAL_SUPPORT"]),
        ((0, 1), ["ZERO_HOME_GOAL_SUPPORT"]),
        ((0, 0), ["ZERO_HOME_GOAL_SUPPORT", "ZERO_AWAY_GOAL_SUPPORT"]),
    ],
)
def test_one_sided_or_zero_support_fails(score, reasons):
    result = scope((sample(0, home_goals=score[0], away_goals=score[1]),))
    assert not result.samples
    assert result.competitions[0]["reasons"] == reasons


def test_many_fixtures_cannot_replace_missing_score_support():
    rows = tuple(sample(i, home_goals=2, away_goals=0) for i in range(50))
    assert not scope(rows).samples


def test_sparse_finite_and_healthy_disconnected_teams_pass():
    one = (sample(0, home_goals=1, away_goals=1),)
    assert scope(one).samples == one
    rows = tuple(
        replace(
            sample(i, home_goals=1, away_goals=1),
            home_team_id=uuid5(NAMESPACE, f"home-{i}"),
            away_team_id=uuid5(NAMESPACE, f"away-{i}"),
        )
        for i in range(8)
    )
    assert len(scope(rows).samples) == 8
    parameters, trace = fit_until_objective_certificate(rows)
    assert trace[-1]["finite_minimizer_exists"]
    assert trace[-1]["mean_duality_gap"] <= 1e-8
    assert len(parameters.attack) == 16


def test_policy_is_name_independent_deterministic_and_training_only():
    bad = sample(0, home_goals=1, away_goals=0)
    assert (
        scope((bad,)).competitions[0]["status"]
        == scope((replace(bad, competition_name="Anything"),)).competitions[0]["status"]
    )
    good = sample(1, home_goals=0, away_goals=1)
    rows = (bad, good)
    assert scope(rows) == scope(tuple(reversed(rows)))
    with pytest.raises(ValueError, match="unavailable"):
        finite_support_scope(rows, available_by=bad.kickoff)
    with pytest.raises(ValueError, match="L2"):
        finite_support_scope(rows, available_by=good.target_observed_at, l2_penalty=0)


def test_future_support_enters_next_scope_without_mutating_old_scope():
    first = sample(0, home_goals=1, away_goals=0)
    old = scope((first,))
    later = sample(1, home_goals=0, away_goals=1)
    new = scope((first, later))
    assert not old.samples and len(new.samples) == 2
    assert old.competitions[0]["status"] == "FAIL"


def certified_fixture():
    good = sample(0, home_goals=1, away_goals=1)
    bad = replace(
        sample(1, home_goals=1, away_goals=0), competition_id=uuid5(NAMESPACE, "unsupported")
    )
    rows = (good, bad)
    admitted = scope(rows)
    p, trace = fit_until_objective_certificate(admitted.samples)
    # Full evidence was available at this governed local refit, including the
    # row excluded by support; keep its truthful acquisition cutoff.
    p = replace(p, training_cutoff=bad.target_observed_at)
    repeated = _fit_goal_parameters_from_samples(
        admitted.samples,
        GoalHyperparameterCandidate(30, 1),
        iterations=p.iterations,
        training_cutoff=p.training_cutoff,
    )
    audit = numerical_audit(admitted.samples, p)
    canonical = {
        "report_id": "canonical-report",
        "dataset_fingerprint": dataset_fingerprint(rows),
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "data_contract_version": DATA_CONTRACT_VERSION,
        "model_specification_version": GOAL_MODEL_SPECIFICATION_VERSION,
    }
    selection = {
        "dataset_fingerprint": dataset_fingerprint(rows),
        "selection_result": "B3_SELECTION_PRESERVED",
        "selected_candidate": {"half_life_days": 30.0, "l2_penalty": 1.0},
        "scope_policy_version": FINITE_SUPPORT_POLICY_VERSION,
        "evaluation_schema_version": FINITE_RESEARCH_POLICY_VERSION,
        "holdout_used_for_selection": False,
    }
    selection["report_id"] = _hash(selection)
    return rows, p, repeated, canonical, selection, audit


def test_certified_artifact_excludes_unsupported_scope_and_rejects_zero_fallback():
    args = certified_fixture()
    artifact, certificate = create_certified_artifact(
        *args, code_commit="test-source", implementation_fingerprint="test-source-hash"
    )
    assert certificate["status"] == "PASS"
    assert set(artifact.fitted_parameters["competition_intercepts"]) == {str(COMPETITION_ID)}
    assert artifact.fitting_configuration["scope_policy_version"] == FINITE_SUPPORT_POLICY_VERSION
    good, bad = args[0]
    snapshot = replace(
        feature_snapshot(), prediction_timestamp=args[1].training_cutoff + timedelta(days=1)
    )
    assert infer_with_artifact(
        artifact,
        snapshot,
        competition_id=good.competition_id,
        home_team_id=good.home_team_id,
        away_team_id=good.away_team_id,
    )
    with pytest.raises(CompatibilityError, match="scope"):
        infer_with_artifact(
            artifact,
            snapshot,
            competition_id=bad.competition_id,
            home_team_id=bad.home_team_id,
            away_team_id=bad.away_team_id,
        )
    unseen = replace(good, away_team_id=uuid5(NAMESPACE, "unseen"))
    assert (
        predict_goal_model(unseen, args[1], GoalModelVariant.DIXON_COLES, strict_team_scope=True)
        is None
    )
    assert (
        create_certified_artifact(
            *args, code_commit="test-source", implementation_fingerprint="test-source-hash"
        )[0]
        == artifact
    )


def test_artifact_requires_repeat_complete_audit_and_unchanged_selection():
    args = list(certified_fixture())
    args[2] = replace(args[2], rho=0.0)
    with pytest.raises(ValueError, match="certificate"):
        create_certified_artifact(*args, code_commit="test", implementation_fingerprint="test")
    args = list(certified_fixture())
    args[-1] = {**args[-1], "ordered_combinations": 0}
    with pytest.raises(ValueError, match="incomplete"):
        create_certified_artifact(*args, code_commit="test", implementation_fingerprint="test")
    args = list(certified_fixture())
    args[4]["selection_result"] = "B3_SELECTION_CHANGED"
    with pytest.raises(ValueError, match="hash"):
        create_certified_artifact(*args, code_commit="test", implementation_fingerprint="test")


def test_finite_scope_failure_does_not_block_compatible_pooled_artifact():
    from test_registry import AWAY_TEAM_ID, HOME_TEAM_ID, model_artifact
    from test_registry import COMPETITION_ID as C

    pooled = model_artifact()
    # Explicit fitted pooled baseline is a distinct route; neutral effects here
    # are its model definition, never missing B3 parameters filled on demand.
    pooled = replace(
        pooled,
        model_variant=GoalModelVariant.INDEPENDENT_POISSON,
        fitting_configuration={
            "unseen_fixture_scope_policy": "POOLED_B2_COMPLETE_SHRINKAGE_WITHIN_ACTIVE_SCOPE"
        },
        fitted_parameters={
            **pooled.fitted_parameters,
            "attack": {str(HOME_TEAM_ID): 0.0, str(AWAY_TEAM_ID): 0.0},
            "defence": {str(HOME_TEAM_ID): 0.0, str(AWAY_TEAM_ID): 0.0},
            "rho": 0.0,
        },
    )
    strict = replace(
        pooled,
        fitting_configuration={
            "scope_policy_version": FINITE_SUPPORT_POLICY_VERSION,
            "inference_scope": {"competition_team_ids": {}},
        },
    )
    with pytest.raises(CompatibilityError, match="scope"):
        infer_with_artifact(
            strict,
            feature_snapshot(),
            competition_id=C,
            home_team_id=HOME_TEAM_ID,
            away_team_id=AWAY_TEAM_ID,
        )
    assert infer_with_artifact(
        pooled,
        feature_snapshot(),
        competition_id=C,
        home_team_id=HOME_TEAM_ID,
        away_team_id=AWAY_TEAM_ID,
    )


def test_finite_research_selection_is_holdout_blind(monkeypatch):
    from test_research import small_configuration

    import elevenvector_quantitative.finite_research as finite
    from elevenvector_quantitative.research import build_walk_forward_plan

    rows = tuple(sample(i, home_goals=1, away_goals=1) for i in range(24))
    plan = build_walk_forward_plan(rows, small_configuration())
    monkeypatch.setattr(finite, "build_walk_forward_plan", lambda _: plan)
    monkeypatch.setattr(
        finite, "canonical_shadow_candidate_grid", lambda: (GoalHyperparameterCandidate(30, 1),)
    )
    first = finite.build_finite_report(rows)
    plan = replace(
        plan,
        final_holdout=replace(
            plan.final_holdout,
            samples=tuple(replace(s, actual_home_goals=4) for s in plan.final_holdout.samples),
        ),
    )
    second = finite.build_finite_report(rows)
    assert first["b3_ranking"] == second["b3_ranking"]
    assert first["fold_support_audits"] == second["fold_support_audits"]
    assert first["holdout"]["metrics"] != second["holdout"]["metrics"]


def test_single_finite_report_uses_validated_snapshot_schema_contract():
    from elevenvector_quantitative.finite_artifact import certification_report_contract
    from elevenvector_quantitative.research_snapshot import build_research_snapshot

    snapshot = build_research_snapshot((sample(0),))
    report = {"dataset_fingerprint": dataset_fingerprint(snapshot.samples), "report_id": "original"}
    contract = certification_report_contract(snapshot, report)
    assert contract["model_specification_version"] == snapshot.model_specification_version
    assert contract["feature_schema_version"] == snapshot.feature_schema_version
    assert contract["data_contract_version"] == snapshot.data_contract_version
    assert contract["report_id"] == "original"
    assert "model_specification_version" not in report
    with pytest.raises(ValueError, match="schema contract mismatch"):
        certification_report_contract(snapshot, {**report, "feature_schema_version": "different"})
    with pytest.raises(ValueError, match="authority mismatch"):
        certification_report_contract(snapshot, {**report, "dataset_fingerprint": "different"})
