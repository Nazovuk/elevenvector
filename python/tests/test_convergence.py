from __future__ import annotations

import math
from dataclasses import replace

import pytest
from test_research import COMPETITION_ID, TEAMS, sample

from elevenvector_quantitative.convergence import (
    ConvergencePolicy,
    certify_convergence,
    objective_diagnostics,
)
from elevenvector_quantitative.research import FittedGoalParameters


def exact_problem():
    samples = tuple(sample(i, home_goals=1, away_goals=1) for i in range(8))
    p = FittedGoalParameters(
        {COMPETITION_ID: 0.0},
        {COMPETITION_ID: 0.0},
        {team: 0.0 for team in TEAMS},
        {team: 0.0 for team in TEAMS},
        0.0,
        30.0,
        1.0,
        samples[-1].target_observed_at,
        600,
    )
    return samples, p


def test_dual_certificate_recognizes_analytic_finite_optimum() -> None:
    samples, p = exact_problem()
    d = objective_diagnostics(samples, p)
    assert d["dual_bound_valid"] and d["finite_minimizer_exists"]
    assert abs(d["duality_gap"]) < 1e-12
    assert d["maximum_projected_gradient"] == 0
    assert (
        certify_convergence(d, deterministic_repeat=True, numerical_audit_passed=True)["status"]
        == "PASS"
    )
    assert (
        certify_convergence(d, deterministic_repeat=False, numerical_audit_passed=True)["status"]
        == "FAIL"
    )


def test_feasible_dual_bounds_objective_and_detects_nonoptimal_parameters() -> None:
    samples, p = exact_problem()
    shifted = replace(p, competition_intercepts={COMPETITION_ID: 0.4})
    d = objective_diagnostics(samples, shifted)
    optimum = objective_diagnostics(samples, p)
    assert d["dual_bound_valid"]
    assert d["dual_lower_bound"] <= optimum["objective"] + d["roundoff_allowance"]
    assert d["objective"] - optimum["objective"] <= d["duality_gap"] + d["roundoff_allowance"]
    assert (
        certify_convergence(d, deterministic_repeat=True, numerical_audit_passed=True)["status"]
        == "FAIL"
    )


def test_zero_goal_channel_has_no_finite_minimum_despite_tiny_updates() -> None:
    samples, p = exact_problem()
    samples = tuple(replace(s, actual_away_goals=0) for s in samples)
    p = replace(p, iterations=10**30)
    d = objective_diagnostics(samples, p)
    assert not d["finite_minimizer_exists"]
    assert d["maximum_next_update"] < 1e-12
    # mu -= k, h += k preserves every home lambda and team penalty while
    # reducing the positive away Poisson term strictly for every finite k.
    previous = d["objective"]
    for k in (1.0, 2.0, 4.0):
        moved = replace(
            p, competition_intercepts={COMPETITION_ID: -k}, home_advantages={COMPETITION_ID: k}
        )
        current = objective_diagnostics(samples, moved)
        assert current["objective"] < previous
        assert not current["finite_minimizer_exists"]
        previous = current["objective"]
    assert (
        certify_convergence(d, deterministic_repeat=True, numerical_audit_passed=True)["status"]
        == "FAIL"
    )


def test_certificate_rejects_nonfinite_diagnostics_and_unversioned_budget() -> None:
    samples, p = exact_problem()
    d = objective_diagnostics(samples, p)
    d["objective"] = math.nan
    assert (
        certify_convergence(d, deterministic_repeat=True, numerical_audit_passed=True)["status"]
        == "FAIL"
    )
    with pytest.raises(ValueError, match="loosened"):
        ConvergencePolicy(maximum_mean_duality_gap=1e-4)


def test_certificate_binds_evidence_and_rejects_incorrect_training_cutoff() -> None:
    samples, p = exact_problem()
    d = objective_diagnostics(samples, p)
    changed = objective_diagnostics(
        samples, replace(p, competition_intercepts={COMPETITION_ID: 0.1})
    )
    assert d["fit_data_fingerprint"] == changed["fit_data_fingerprint"]
    assert d["fitted_parameter_fingerprint"] != changed["fitted_parameter_fingerprint"]
    invalid = objective_diagnostics(samples, replace(p, training_cutoff=samples[0].kickoff))
    assert (
        certify_convergence(invalid, deterministic_repeat=True, numerical_audit_passed=True)[
            "checks"
        ]["temporal_integrity"]
        is False
    )
