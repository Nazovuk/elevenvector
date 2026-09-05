"""Local finite-scope B3 fitting, numerical audit and immutable certification."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from .convergence import certify_convergence, objective_diagnostics
from .features import DataClass, PredictionStage
from .finite_research import FINITE_RESEARCH_POLICY_VERSION
from .finite_support import FINITE_SUPPORT_POLICY_VERSION, finite_support_scope
from .goal_model import (
    GOAL_MODEL_CONFIGURATION_VERSION,
    GoalModelVariant,
)
from .registry import (
    TEAM_SPECIFIC_SHADOW_ROUTE,
    ArtifactStatus,
    ModelArtifact,
    fitted_parameters_payload,
)
from .research import (
    FittedGoalParameters,
    GoalHyperparameterCandidate,
    ResearchSample,
    _fit_goal_parameters_from_samples,
    _hash,
    dataset_fingerprint,
    predict_goal_model,
)

FIT_SAFETY_CEILING = 4800
FIT_CHECKPOINTS = (600, 1200, 2400, 4800)


def fit_until_objective_certificate(samples: Sequence[ResearchSample]):
    """Stop at the first governed checkpoint meeting the existing objective gates.

    This is only the optimization prerequisite: independent fitting and the
    complete probability audit remain mandatory before artifact construction.
    Initialization, gradients, step schedule, centring and rho are unchanged.
    """
    rows = tuple(samples)
    trace = []

    class Reached(Exception):
        def __init__(self, parameters):
            self.parameters = parameters

    def observe(parameters):
        diagnostics = objective_diagnostics(rows, parameters)
        trace.append(diagnostics)
        checks = certify_convergence(
            diagnostics, deterministic_repeat=False, numerical_audit_passed=False
        )["checks"]
        if all(
            v
            for k, v in checks.items()
            if k not in {"deterministic_repeat", "numerical_probability_gates"}
        ):
            raise Reached(parameters)

    try:
        _fit_goal_parameters_from_samples(
            rows,
            GoalHyperparameterCandidate(30, 1),
            iterations=FIT_SAFETY_CEILING,
            training_cutoff=max(s.target_observed_at for s in rows),
            checkpoint_iterations=frozenset(FIT_CHECKPOINTS),
            checkpoint_callback=observe,
        )
    except Reached as reached:
        return reached.parameters, trace
    raise ValueError(
        f"dual-gap certificate failed at bounded ceiling {FIT_SAFETY_CEILING}: {trace[-1]}"
    )


def prediction_values(result):
    return {
        "lambda_home": result.lambda_home,
        "lambda_away": result.lambda_away,
        "home": result.one_x_two.home,
        "draw": result.one_x_two.draw,
        "away": result.one_x_two.away,
        "btts": result.btts.yes,
        "over_2_5": result.over_under_2_5.yes,
    }


def numerical_audit(
    samples: Sequence[ResearchSample],
    parameters: FittedGoalParameters,
    *,
    comparator: FittedGoalParameters | None = None,
) -> dict[str, Any]:
    """Audit every ordered pair of distinct evidenced teams per competition."""
    grouped = defaultdict(set)
    template = {}
    for s in samples:
        grouped[s.competition_id].update((s.home_team_id, s.away_team_id))
        template[s.competition_id] = s
    maps = (
        parameters.attack,
        parameters.defence,
        parameters.competition_intercepts,
        parameters.home_advantages,
    )
    if not grouped or any(not math.isfinite(v) for m in maps for v in m.values()):
        raise ValueError("numerical audit requires nonempty scope and finite parameters")
    maximum_tail = maximum_residual = 0.0
    minimum_lambda, maximum_lambda = math.inf, 0.0
    minimum_dc_factor = math.inf
    deltas = defaultdict(list)
    count = 0
    for c, teams in sorted(grouped.items(), key=lambda item: str(item[0])):
        for h in sorted(teams, key=str):
            for a in sorted(teams, key=str):
                if h == a:
                    continue
                probe = replace(template[c], home_team_id=h, away_team_id=a)
                result = predict_goal_model(
                    probe, parameters, GoalModelVariant.DIXON_COLES, strict_team_scope=True
                )
                if result is None:
                    raise ValueError(f"strict numerical inference unavailable for {c}/{h}/{a}")
                if result != predict_goal_model(
                    probe, parameters, GoalModelVariant.DIXON_COLES, strict_team_scope=True
                ):
                    raise ValueError("nondeterministic inference")
                lh, la, rho = result.lambda_home, result.lambda_away, result.dixon_coles_rho
                factors = (1 - lh * la * rho, 1 + lh * rho, 1 + la * rho, 1 - rho)
                if any(not math.isfinite(x) or x <= 0 for x in (lh, la, *factors)):
                    raise ValueError("invalid lambda or Dixon-Coles factor")
                probabilities = [x for row in result.joint_score_probabilities for x in row]
                probabilities += [
                    result.one_x_two.home,
                    result.one_x_two.draw,
                    result.one_x_two.away,
                    result.btts.yes,
                    result.btts.no,
                    result.over_under_2_5.yes,
                    result.over_under_2_5.no,
                ]
                if any(not math.isfinite(x) or not 0 <= x <= 1 for x in probabilities):
                    raise ValueError("invalid probability")
                residuals = (
                    abs(
                        math.fsum(
                            (result.one_x_two.home, result.one_x_two.draw, result.one_x_two.away)
                        )
                        - 1
                    ),
                    abs(result.btts.yes + result.btts.no - 1),
                    abs(result.over_under_2_5.yes + result.over_under_2_5.no - 1),
                    abs(result.normalization_residual),
                )
                if max(residuals) > 1e-10 or result.omitted_joint_tail_probability > 1e-8:
                    raise ValueError("numerical simplex/complement/tail gate failed")
                maximum_residual = max(maximum_residual, *residuals)
                maximum_tail = max(maximum_tail, result.omitted_joint_tail_probability)
                minimum_lambda, maximum_lambda = (
                    min(minimum_lambda, lh, la),
                    max(maximum_lambda, lh, la),
                )
                minimum_dc_factor = min(minimum_dc_factor, *factors)
                if comparator is not None:
                    old = predict_goal_model(
                        probe, comparator, GoalModelVariant.DIXON_COLES, strict_team_scope=True
                    )
                    if old is None:
                        raise ValueError("comparison is not defined on common fitted scope")
                    for key, value in prediction_values(result).items():
                        deltas[key].append(abs(value - prediction_values(old)[key]))
                count += 1
    return {
        "status": "PASS",
        "ordered_combinations": count,
        "fit_data_fingerprint": dataset_fingerprint(samples),
        "fitted_parameter_fingerprint": objective_diagnostics(samples, parameters)[
            "fitted_parameter_fingerprint"
        ],
        "minimum_lambda": minimum_lambda,
        "maximum_lambda": maximum_lambda,
        "minimum_dc_factor": minimum_dc_factor,
        "negative_probabilities": 0,
        "maximum_tail": maximum_tail,
        "maximum_probability_residual": maximum_residual,
        "deterministic_inference": True,
        "comparison": {
            k: {"maximum": max(v), "mean": math.fsum(v) / len(v), "count": len(v)}
            for k, v in deltas.items()
        },
    }


def create_certified_artifact(
    samples,
    parameters,
    repeated,
    canonical_report,
    selection_report,
    audit,
    *,
    code_commit: str,
    implementation_fingerprint: str,
):
    """Fail closed before constructing an immutable local Shadow candidate."""
    fingerprint = dataset_fingerprint(samples)
    if (
        fingerprint != canonical_report["dataset_fingerprint"]
        or fingerprint != selection_report["dataset_fingerprint"]
    ):
        raise ValueError("research evidence fingerprint mismatch")
    if selection_report["report_id"] != _hash(
        {k: v for k, v in selection_report.items() if k != "report_id"}
    ):
        raise ValueError("finite research report hash mismatch")
    if (
        selection_report["selection_result"] != "B3_SELECTION_PRESERVED"
        or selection_report["scope_policy_version"] != FINITE_SUPPORT_POLICY_VERSION
        or selection_report["evaluation_schema_version"] != FINITE_RESEARCH_POLICY_VERSION
        or selection_report["selected_candidate"] != {"half_life_days": 30.0, "l2_penalty": 1.0}
        or selection_report["holdout_used_for_selection"] is not False
    ):
        raise ValueError("finite B3 selection authority is not preserved")
    scope = finite_support_scope(samples, available_by=parameters.training_cutoff)
    teams = {t for s in scope.samples for t in (s.home_team_id, s.away_team_id)}
    competitions = {s.competition_id for s in scope.samples}
    if (
        set(parameters.attack) != teams
        or set(parameters.defence) != teams
        or set(parameters.competition_intercepts) != competitions
        or set(parameters.home_advantages) != competitions
    ):
        raise ValueError("fitted parameter maps do not exactly match finite support scope")
    if parameters.half_life_days != 30 or parameters.l2_penalty != 1:
        raise ValueError("fitted configuration differs from frozen candidate")
    diagnostics = objective_diagnostics(scope.samples, parameters)
    numerical_pass = (
        audit["status"] == "PASS"
        and audit["fit_data_fingerprint"] == diagnostics["fit_data_fingerprint"]
        and audit["fitted_parameter_fingerprint"] == diagnostics["fitted_parameter_fingerprint"]
        and audit["deterministic_inference"] is True
    )
    certificate = certify_convergence(
        diagnostics,
        deterministic_repeat=parameters == repeated,
        numerical_audit_passed=numerical_pass,
    )
    if certificate["status"] != "PASS":
        raise ValueError(f"finite B3 certificate failed: {certificate}")
    by_competition = {
        str(c): sorted(
            {
                str(t)
                for s in scope.samples
                if s.competition_id == c
                for t in (s.home_team_id, s.away_team_id)
            }
        )
        for c in sorted(competitions, key=str)
    }
    expected_pairs = sum(len(ts) * (len(ts) - 1) for ts in by_competition.values())
    if audit["ordered_combinations"] != expected_pairs:
        raise ValueError("incomplete all-combination audit")
    configuration = {
        "goal_model_configuration_version": GOAL_MODEL_CONFIGURATION_VERSION,
        "scope_policy_version": FINITE_SUPPORT_POLICY_VERSION,
        "research_policy_version": FINITE_RESEARCH_POLICY_VERSION,
        "implementation_fingerprint": implementation_fingerprint,
        "iterations": parameters.iterations,
        "fit_sample_count": len(scope.samples),
        "fit_dataset_fingerprint": dataset_fingerprint(scope.samples),
        "m6_eligible_sample_count": sum(s.eligible for s in samples),
        "m6_dataset_fingerprint": fingerprint,
        "m6_report_id": canonical_report["report_id"],
        "finite_selection_report_id": selection_report["report_id"],
        "competition_support_audit": scope.competitions,
        "inference_scope": {
            "policy": "STRICT_FINITE_FITTED_COMPETITION_AND_BOTH_TEAMS",
            "competition_team_ids": by_competition,
        },
        "unseen_fixture_scope_policy": "REJECT_INCOMPATIBLE_COMPETITION_OR_TEAM",
        "route_kind": TEAM_SPECIFIC_SHADOW_ROUTE,
        "route_label": "Dixon–Coles · Team-specific",
        "permission": "SHADOW_ONLY",
        "production_promotion_allowed": False,
        "evidence_classification": "INSUFFICIENT_EVIDENCE_FOR_PRODUCTION",
        "calibration_state": "UNAVAILABLE",
        "performance_claimed": False,
        "convergence_certificate": certificate,
        "convergence_diagnostics": diagnostics,
        "numerical_audit": audit,
    }
    artifact = ModelArtifact.create(
        model_variant=GoalModelVariant.DIXON_COLES,
        model_specification_version=canonical_report["model_specification_version"],
        training_cutoff=parameters.training_cutoff,
        training_data_fingerprint=dataset_fingerprint(scope.samples),
        feature_schema_version=canonical_report["feature_schema_version"],
        data_contract_version=canonical_report["data_contract_version"],
        data_class=DataClass.MODEL_BASIC,
        prediction_stage=PredictionStage.EARLY,
        fitting_configuration=configuration,
        hyperparameters={"half_life_days": 30.0, "l2_penalty": 1.0},
        fitted_parameters=fitted_parameters_payload(parameters),
        source_evaluation_report_id=selection_report["report_id"],
        source_evaluation_report_hash=selection_report["report_id"],
        code_commit=code_commit,
        status=ArtifactStatus.SHADOW_ELIGIBLE,
    )
    return artifact, certificate


def certification_report_contract(snapshot, report):
    """Bind artifact schema fields to the validated snapshot, not a second M6 run.

    Finite matched reports carry research/scope versions; their snapshot owns
    the feature/data/model schema versions. Return a separate contract without
    mutating or rehashing the immutable report being referenced.
    """
    if report["dataset_fingerprint"] != dataset_fingerprint(snapshot.samples):
        raise ValueError("snapshot/research authority mismatch")
    contract = {key: report[key] for key in ("report_id", "dataset_fingerprint")}
    for field in ("model_specification_version", "feature_schema_version", "data_contract_version"):
        value = getattr(snapshot, field)
        if field in report and report[field] != value:
            raise ValueError("snapshot/report schema contract mismatch")
        contract[field] = value
    return contract
