"""Training-only finite support for the unchanged penalized Poisson B3 stage."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .research import ResearchSample, _sample_weights, provisional_shadow_fit_samples

FINITE_SUPPORT_POLICY_VERSION = "b3-finite-competition-support-v1.0.0"


@dataclass(frozen=True)
class FiniteSupportScope:
    samples: tuple[ResearchSample, ...]
    excluded: tuple[ResearchSample, ...]
    competitions: tuple[dict[str, Any], ...]


def finite_support_scope(
    samples: Sequence[ResearchSample],
    *,
    available_by: datetime,
    half_life_days: float = 30.0,
    l2_penalty: float = 1.0,
) -> FiniteSupportScope:
    """Positive home AND away score support is necessary and sufficient.

    Positive L2 bounds every team effect on each objective sublevel. With those
    effects bounded, positive score totals bound both unpenalized competition
    channels. Thus sublevels are compact and a finite unique minimum exists.
    No connectivity or fixture-count threshold is needed with this L2 penalty.
    Numerical weight underflow is an explicit error, never a scope exclusion.
    """
    if not math.isfinite(l2_penalty) or l2_penalty <= 0:
        raise ValueError("finite-support policy requires positive finite team L2")
    if not math.isfinite(half_life_days) or half_life_days <= 0:
        raise ValueError("finite-support policy requires positive finite half-life")
    eligible = provisional_shadow_fit_samples(samples)
    if not eligible:
        raise ValueError("finite-support policy requires eligible training evidence")
    if available_by.tzinfo is None or any(s.target_observed_at > available_by for s in eligible):
        raise ValueError("finite-support scope cannot use unavailable training outcomes")
    weights = _sample_weights(eligible, half_life_days)
    if any(not math.isfinite(w) or w <= 0 for w in weights):
        raise ValueError("nonpositive/nonfinite recency weight: numerical support is unavailable")
    grouped = defaultdict(list)
    for sample, weight in zip(eligible, weights, strict=True):
        grouped[sample.competition_id].append((sample, weight))
    audit = []
    admitted = set()
    for competition, rows in sorted(grouped.items(), key=lambda item: str(item[0])):
        home = sum(s.actual_home_goals for s, _ in rows)
        away = sum(s.actual_away_goals for s, _ in rows)
        reasons = [
            reason
            for total, reason in (
                (home, "ZERO_HOME_GOAL_SUPPORT"),
                (away, "ZERO_AWAY_GOAL_SUPPORT"),
            )
            if total == 0
        ]
        if not reasons:
            admitted.add(competition)
        audit.append(
            {
                "competition_id": str(competition),
                "competition": rows[0][0].competition_name,
                "eligible_fixtures": len(rows),
                "teams": len({t for s, _ in rows for t in (s.home_team_id, s.away_team_id)}),
                "total_home_goals": home,
                "total_away_goals": away,
                "weighted_home_goals": math.fsum(w * s.actual_home_goals for s, w in rows),
                "weighted_away_goals": math.fsum(w * s.actual_away_goals for s, w in rows),
                "home_score_support": sorted({s.actual_home_goals for s, _ in rows}),
                "away_score_support": sorted({s.actual_away_goals for s, _ in rows}),
                "status": "FAIL" if reasons else "PASS",
                "reasons": reasons,
                "policy_version": FINITE_SUPPORT_POLICY_VERSION,
            }
        )
    return FiniteSupportScope(
        tuple(s for s in eligible if s.competition_id in admitted),
        tuple(s for s in eligible if s.competition_id not in admitted),
        tuple(audit),
    )
