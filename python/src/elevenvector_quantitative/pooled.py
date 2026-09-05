"""Local-only population Poisson qualification, separate from team-specific B3.

There are no team parameters or missing-feature substitutions in this model.
Production registry routing is deliberately not changed by this research module.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Literal

from .goal_model import GoalModelConfiguration, _adaptive_poisson_grid, _derive_markets

POOLED_MODEL_VERSION = "population-poisson-v1.0.0"
POOLED_SCOPE_POLICY = "population-competition-support-v1.0.0"
Family = Literal["GLOBAL_INDEPENDENT_POISSON", "COMPETITION_INDEPENDENT_POISSON"]


@dataclass(frozen=True)
class PopulationResult:
    fixture_id: str
    competition_id: str
    home_team_id: str
    away_team_id: str
    kickoff: datetime
    available_at: datetime
    home_goals: int
    away_goals: int

    def __post_init__(self) -> None:
        if (
            any(
                not v
                for v in (
                    self.fixture_id,
                    self.competition_id,
                    self.home_team_id,
                    self.away_team_id,
                )
            )
            or self.home_team_id == self.away_team_id
        ):
            raise ValueError("exact distinct canonical identities required")
        if self.kickoff.utcoffset() is None or self.available_at.utcoffset() is None:
            raise ValueError("aware timestamps required")
        if self.available_at <= self.kickoff:
            raise ValueError("final result cannot be available before completion")
        if any(type(v) is not int or v < 0 for v in (self.home_goals, self.away_goals)):
            raise ValueError("ordinary nonnegative integer scores required")


def fingerprint(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False
        ).encode()
    ).hexdigest()


@dataclass(frozen=True)
class PopulationArtifact:
    family: Family
    training_cutoff: datetime
    training_fingerprint: str
    # Tuples keep the frozen artifact transitively immutable.
    rates: tuple[tuple[str, float, float], ...]
    supported_competitions: tuple[str, ...]
    training_rows: int
    training_team_count: int
    half_life_days: float
    maximum_gradient_residual: float
    minimum_hessian_eigenvalue: float
    model_version: str = POOLED_MODEL_VERSION
    scope_policy: str = POOLED_SCOPE_POLICY

    @property
    def artifact_hash(self) -> str:
        return fingerprint(asdict(self))


def support_audit(rows: tuple[PopulationResult, ...], *, minimum_rows: int = 30) -> dict:
    if minimum_rows <= 0:
        raise ValueError("positive reporting minimum required")
    groups: dict[str, list[PopulationResult]] = defaultdict(list)
    for row in rows:
        groups[row.competition_id].append(row)
    result = {}
    for competition, group in sorted(groups.items()):
        home = sum(row.home_goals for row in group)
        away = sum(row.away_goals for row in group)
        finite = home > 0 and away > 0
        result[competition] = {
            "rows": len(group),
            "home_goals": home,
            "away_goals": away,
            "mathematically_supported": finite,
            "status": "UNSUPPORTED"
            if not finite
            else "STATISTICALLY_SPARSE"
            if len(group) < minimum_rows
            else "SUPPORTED",
        }
    return result


def fit_population(
    rows: tuple[PopulationResult, ...],
    *,
    cutoff: datetime,
    family: Family,
    half_life_days: float = 180.0,
    minimum_rows: int = 30,
) -> PopulationArtifact:
    """Closed-form MLE in independent log-home/log-away rate coordinates."""
    if family not in ("GLOBAL_INDEPENDENT_POISSON", "COMPETITION_INDEPENDENT_POISSON"):
        raise ValueError("unsupported population family")
    if cutoff.utcoffset() is None or not math.isfinite(half_life_days) or half_life_days <= 0:
        raise ValueError("aware cutoff and finite positive half-life required")
    rows = tuple(sorted(rows, key=lambda r: (r.kickoff, r.fixture_id)))
    if len({r.fixture_id for r in rows}) != len(rows):
        raise ValueError("duplicate canonical result")
    if any(r.available_at >= cutoff or r.kickoff >= cutoff for r in rows):
        raise ValueError("training evidence must precede cutoff")
    if minimum_rows != 30:
        raise ValueError("population scope policy fixes the reporting minimum at 30")
    audit = support_audit(rows, minimum_rows=minimum_rows)
    scope = tuple(c for c, a in audit.items() if a["status"] == "SUPPORTED")
    fitted = tuple(r for r in rows if r.competition_id in scope)
    if len(fitted) < 60:
        raise ValueError("population training requires 60 supported rows")
    groups: dict[str, list[PopulationResult]] = defaultdict(list)
    for row in fitted:
        groups["GLOBAL" if family == "GLOBAL_INDEPENDENT_POISSON" else row.competition_id].append(
            row
        )
    rates = []
    residual = 0.0
    hessian = math.inf
    for key, group in sorted(groups.items()):
        weights = [
            math.exp(-math.log(2) * (cutoff - r.kickoff).total_seconds() / 86400 / half_life_days)
            for r in group
        ]
        if any(w <= 0 or not math.isfinite(w) for w in weights):
            raise ValueError("recency weights lost finite positive support")
        weight = math.fsum(weights)
        home = math.fsum(w * r.home_goals for r, w in zip(group, weights, strict=True))
        away = math.fsum(w * r.away_goals for r, w in zip(group, weights, strict=True))
        lh, la = home / weight, away / weight
        if not all(math.isfinite(x) and x > 0 for x in (lh, la)):
            raise ValueError("nonfinite population optimum")
        residual = max(residual, abs(weight * lh - home), abs(weight * la - away))
        hessian = min(hessian, home, away)
        rates.append((key, lh, la))
    return PopulationArtifact(
        family,
        cutoff,
        fingerprint([asdict(r) for r in fitted]),
        tuple(rates),
        scope,
        len(fitted),
        len({t for r in fitted for t in (r.home_team_id, r.away_team_id)}),
        half_life_days,
        residual,
        hessian,
    )


def population_probabilities(lambda_home: float, lambda_away: float) -> dict:
    """Use the canonical adaptive Poisson grid directly, with no team effects."""
    config = GoalModelConfiguration()
    if not all(
        math.isfinite(x) and 0 < x <= config.maximum_supported_intensity
        for x in (lambda_home, lambda_away)
    ):
        raise ValueError("population intensity outside numerical support")
    grid = _adaptive_poisson_grid(lambda_home, lambda_away, config)
    if grid is None:
        raise ValueError("score tail could not be bounded")
    maximum, home, away, tail = grid
    mass = math.fsum(h * a for h in home for a in away)
    matrix = tuple(tuple(h * a / mass for a in away) for h in home)
    one, btts, over = _derive_markets(matrix)
    return {
        "lambda_home": lambda_home,
        "lambda_away": lambda_away,
        "one_x_two": asdict(one),
        "btts": asdict(btts),
        "over_under_2_5": asdict(over),
        "score_grid_max": maximum,
        "omitted_joint_tail": tail,
        "normalization_residual": abs(math.fsum(map(math.fsum, matrix)) - 1),
        "model_version": POOLED_MODEL_VERSION,
        "team_effects": "NOT_IN_MODEL",
        "dixon_coles": "NOT_IN_MODEL",
        "calibration": "UNAVAILABLE",
    }


def infer_population(
    artifact: PopulationArtifact,
    *,
    competition_id: str,
    cutoff: datetime,
) -> dict:
    if (
        artifact.model_version != POOLED_MODEL_VERSION
        or artifact.scope_policy != POOLED_SCOPE_POLICY
    ):
        raise ValueError("incompatible population artifact contract")
    if cutoff.utcoffset() is None or artifact.training_cutoff > cutoff:
        raise ValueError("artifact cannot postdate target cutoff")
    if competition_id not in artifact.supported_competitions:
        raise ValueError("population competition scope unavailable")
    key = "GLOBAL" if artifact.family == "GLOBAL_INDEPENDENT_POISSON" else competition_id
    rates = {c: (h, a) for c, h, a in artifact.rates}
    if key not in rates:
        raise ValueError("population parameters missing")
    return population_probabilities(*rates[key])


def route_population(*, valid_b3: bool, qualified_population: bool, compatible: bool) -> str:
    if valid_b3:
        return "CERTIFIED_TEAM_SPECIFIC_B3"
    if qualified_population and compatible:
        return "QUALIFIED_POPULATION_POOLED"
    return "UNAVAILABLE"
