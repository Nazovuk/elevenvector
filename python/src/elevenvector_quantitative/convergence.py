"""Local certificates for the existing staged Poisson/rho fitter.

The certificate bounds optimization error with a feasible Fenchel dual, rather
than treating a learning-rate-dependent update as evidence of convergence.
It certifies the penalized Poisson stage; rho remains a separate governed grid.
"""

from __future__ import annotations

import math
import sys
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .research import (
    FittedGoalParameters,
    ResearchSample,
    _hash,
    _sample_weights,
    dataset_fingerprint,
)

CONVERGENCE_POLICY_VERSION = "poisson-dual-gap-certificate-v1.0.0"


@dataclass(frozen=True)
class ConvergencePolicy:
    # Numerical error budget in mean weighted Poisson negative log likelihood.
    # This is independent of observed validation/holdout performance.
    maximum_mean_duality_gap: float = 1e-8

    def __post_init__(self) -> None:
        if self.maximum_mean_duality_gap != 1e-8:
            raise ValueError("the versioned convergence budget cannot be loosened per run")


def objective_diagnostics(
    samples: Sequence[ResearchSample],
    parameters: FittedGoalParameters,
) -> dict[str, Any]:
    if not samples or parameters.l2_penalty <= 0:
        raise ValueError("certificate requires nonempty evidence and positive team regularization")
    if any(not sample.eligible for sample in samples):
        raise ValueError("certificate accepts eligible fitting rows only")
    p = parameters
    parameter_identity = {
        name: {str(key): value for key, value in getattr(p, name).items()}
        for name in ("competition_intercepts", "home_advantages", "attack", "defence")
    }
    parameter_identity.update(
        rho=p.rho,
        half_life_days=p.half_life_days,
        l2_penalty=p.l2_penalty,
        training_cutoff=p.training_cutoff.isoformat(),
        iterations=p.iterations,
    )
    weights = _sample_weights(samples, p.half_life_days)
    expected = defaultdict(float)
    observed = defaultdict(float)
    competition_weight = defaultdict(float)
    team_weight = defaultdict(float)
    gi, gh, ga, gd = (defaultdict(float) for _ in range(4))
    terms = []
    score_constants = []
    channels = []
    names = {}
    for sample, weight in zip(samples, weights, strict=True):
        c, h, a = sample.competition_id, sample.home_team_id, sample.away_team_id
        names[c] = sample.competition_name
        eta_h = p.competition_intercepts[c] + p.home_advantages[c] + p.attack[h] - p.defence[a]
        eta_a = p.competition_intercepts[c] + p.attack[a] - p.defence[h]
        competition_weight[c] += weight
        team_weight[h] += weight
        team_weight[a] += weight
        for side, eta, y, attacking, defending in (
            ("home", eta_h, sample.actual_home_goals, h, a),
            ("away", eta_a, sample.actual_away_goals, a, h),
        ):
            mean = math.exp(eta)
            u, wy = weight * mean, weight * y
            expected[c, side] += u
            observed[c, side] += wy
            channels.append((c, side, weight, u, wy, attacking, defending))
            terms.append(u - wy * eta)
            score_constants.append(weight * math.lgamma(y + 1))
            residual = u - wy
            gi[c] += residual
            if side == "home":
                gh[c] += residual
            ga[attacking] += residual
            gd[defending] -= residual
    penalty = p.l2_penalty / 2 * math.fsum(v * v for v in (*p.attack.values(), *p.defence.values()))
    constant = math.fsum(score_constants)
    objective = math.fsum(terms) + penalty + constant
    da, dd = {}, {}
    step = 0.18 / math.sqrt(1 + p.iterations / 40)
    for t in p.attack:
        ga[t] += p.l2_penalty * p.attack[t]
        gd[t] += p.l2_penalty * p.defence[t]
        scale = team_weight[t] + p.l2_penalty
        da[t] = -step * ga[t] / scale
        dd[t] = -step * gd[t] / scale
    ma, md = math.fsum(da.values()) / len(da), math.fsum(dd.values()) / len(dd)
    updates = [v - ma for v in da.values()] + [v - md for v in dd.values()]
    updates.extend(-step * gi[c] / competition_weight[c] + ma - md for c in gi)
    updates.extend(-step * gh[c] / competition_weight[c] for c in gh)
    ga_mean, gd_mean = math.fsum(ga.values()) / len(ga), math.fsum(gd.values()) / len(gd)
    projected_gradient = [*gi.values(), *gh.values()]
    projected_gradient.extend(v - ga_mean for v in ga.values())
    projected_gradient.extend(v - gd_mean for v in gd.values())

    # Rescaling positive predicted totals to observed home/away totals makes
    # the unpenalized intercept and home-advantage dual constraints feasible.
    ba, bd, bi, bh = (defaultdict(float) for _ in range(4))
    dual_terms = []
    for c, side, weight, u, wy, attacking, defending in channels:
        q = u * observed[c, side] / expected[c, side]
        dual_terms.append(q - q * math.log(q / weight) if q > 0 else 0.0)
        residual = q - wy
        bi[c] += residual
        if side == "home":
            bh[c] += residual
        ba[attacking] += residual
        bd[defending] -= residual
    ba_mean, bd_mean = (
        math.fsum(ba.values()) / len(p.attack),
        math.fsum(bd.values()) / len(p.defence),
    )
    dual_penalty = math.fsum((ba[t] - ba_mean) ** 2 + (bd[t] - bd_mean) ** 2 for t in p.attack) / (
        2 * p.l2_penalty
    )
    dual = math.fsum(dual_terms) - dual_penalty + constant
    gap = objective - dual
    roundoff = (
        64
        * sys.float_info.epsilon
        * max(1.0, abs(objective), abs(dual), math.fsum(observed.values()))
    )
    feasibility_residual = max(abs(v) for v in (*bi.values(), *bh.values()))
    nonattainment = [
        {"competition_id": str(c), "competition": names[c], "side": side, "weighted_goals": total}
        for (c, side), total in sorted(
            observed.items(), key=lambda item: (str(item[0][0]), item[0][1])
        )
        if total == 0
    ]
    return {
        "policy_version": CONVERGENCE_POLICY_VERSION,
        "fit_data_fingerprint": dataset_fingerprint(samples),
        "fitted_parameter_fingerprint": _hash(parameter_identity),
        "temporal_integrity": (
            p.training_cutoff >= max(sample.target_observed_at for sample in samples)
            and all(
                sample.prediction_cutoff < sample.kickoff < sample.target_observed_at
                for sample in samples
            )
        ),
        "iterations": p.iterations,
        "objective": objective,
        "poisson_negative_log_likelihood": objective - penalty,
        "l2_penalty": penalty,
        "weight_sum": math.fsum(weights),
        "dual_lower_bound": dual,
        "duality_gap": gap,
        "mean_duality_gap": max(0.0, gap) / math.fsum(weights),
        "dual_feasibility_residual": feasibility_residual,
        "roundoff_allowance": roundoff,
        "dual_bound_valid": gap >= -roundoff and feasibility_residual <= roundoff,
        "finite_minimizer_exists": not nonattainment,
        "nonattainment_channels": nonattainment,
        "maximum_projected_gradient": max(map(abs, projected_gradient)),
        "projected_gradient_l2": math.sqrt(math.fsum(v * v for v in projected_gradient)),
        "maximum_next_update": max(map(abs, updates)),
        "mean_attack": math.fsum(p.attack.values()) / len(p.attack),
        "mean_defence": math.fsum(p.defence.values()) / len(p.defence),
    }


def certify_convergence(
    diagnostics: dict[str, Any],
    *,
    deterministic_repeat: bool,
    numerical_audit_passed: bool,
    policy: ConvergencePolicy = ConvergencePolicy(),
) -> dict[str, Any]:
    required = (
        "objective",
        "dual_lower_bound",
        "mean_duality_gap",
        "maximum_projected_gradient",
        "maximum_next_update",
        "mean_attack",
        "mean_defence",
    )
    finite = all(math.isfinite(float(diagnostics[key])) for key in required)
    checks = {
        "finite_diagnostics": finite,
        "temporal_integrity": diagnostics["temporal_integrity"],
        "finite_minimizer": diagnostics["finite_minimizer_exists"],
        "valid_dual_bound": diagnostics["dual_bound_valid"],
        "objective_error_budget": 0
        <= diagnostics["mean_duality_gap"]
        <= policy.maximum_mean_duality_gap,
        "identifiability": abs(diagnostics["mean_attack"]) <= 1e-10
        and abs(diagnostics["mean_defence"]) <= 1e-10,
        "deterministic_repeat": deterministic_repeat,
        "numerical_probability_gates": numerical_audit_passed,
    }
    return {
        "policy_version": CONVERGENCE_POLICY_VERSION,
        "maximum_mean_duality_gap": policy.maximum_mean_duality_gap,
        "checks": checks,
        "status": "PASS" if all(checks.values()) else "FAIL",
    }
