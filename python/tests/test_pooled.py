from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from elevenvector_quantitative.pooled import (
    PopulationResult,
    fit_population,
    infer_population,
    population_probabilities,
    route_population,
    support_audit,
)

T = datetime(2026, 1, 1, tzinfo=UTC)


def rows():
    return tuple(
        PopulationResult(str(i), "league", "home", "away", T, T + timedelta(hours=8), 2, 1)
        for i in range(60)
    )


def test_closed_form_certificate_and_deterministic_order():
    a = fit_population(rows(), cutoff=T + timedelta(days=1), family="GLOBAL_INDEPENDENT_POISSON")
    b = fit_population(
        tuple(reversed(rows())), cutoff=T + timedelta(days=1), family="GLOBAL_INDEPENDENT_POISSON"
    )
    assert a.artifact_hash == b.artifact_hash
    assert a.rates[0][1:] == pytest.approx((2, 1))
    assert a.maximum_gradient_residual < 1e-10
    assert a.minimum_hessian_eigenvalue > 0
    assert "attack" not in a.__dataclass_fields__


def test_zero_goal_competition_does_not_poison_supported_scope():
    bad = tuple(
        replace(r, fixture_id="bad" + r.fixture_id, competition_id="bad", away_goals=0)
        for r in rows()
    )
    sparse = tuple(
        replace(r, fixture_id="sparse" + r.fixture_id, competition_id="sparse") for r in rows()[:2]
    )
    assert support_audit(bad + sparse)["bad"]["status"] == "UNSUPPORTED"
    assert support_audit(bad + sparse)["sparse"]["status"] == "STATISTICALLY_SPARSE"
    a = fit_population(
        rows() + bad + sparse,
        cutoff=T + timedelta(days=1),
        family="COMPETITION_INDEPENDENT_POISSON",
    )
    assert a.supported_competitions == ("league",)
    with pytest.raises(ValueError, match="scope"):
        infer_population(a, competition_id="unseen", cutoff=T + timedelta(days=2))


def test_temporal_duplicate_and_score_rejection():
    for data, cutoff in [
        (rows(), T + timedelta(hours=8)),
        (rows() + rows()[:1], T + timedelta(days=1)),
    ]:
        with pytest.raises(ValueError):
            fit_population(data, cutoff=cutoff, family="GLOBAL_INDEPENDENT_POISSON")
    with pytest.raises(ValueError):
        replace(rows()[0], home_goals=None)
    with pytest.raises(ValueError):
        replace(rows()[0], available_at=T)


def test_coherent_population_probabilities_and_extremes():
    p = population_probabilities(1.5, 1.5)
    assert p["one_x_two"]["home"] == pytest.approx(p["one_x_two"]["away"])
    assert sum(p["one_x_two"].values()) == pytest.approx(1)
    for key in ("btts", "over_under_2_5"):
        assert sum(p[key].values()) == pytest.approx(1)
    assert p["omitted_joint_tail"] <= 1e-8
    assert p["normalization_residual"] <= 1e-10
    assert p["team_effects"] == "NOT_IN_MODEL"
    for value in (0, float("nan"), float("inf"), 8.01):
        with pytest.raises(ValueError):
            population_probabilities(value, 1)


def test_b3_priority_and_research_gate():
    assert (
        route_population(valid_b3=True, qualified_population=True, compatible=True)
        == "CERTIFIED_TEAM_SPECIFIC_B3"
    )
    assert (
        route_population(valid_b3=False, qualified_population=False, compatible=True)
        == "UNAVAILABLE"
    )
    assert (
        route_population(valid_b3=False, qualified_population=True, compatible=True)
        == "QUALIFIED_POPULATION_POOLED"
    )


def test_weighted_mle_and_frozen_scope_policy():
    old = rows()[:30]
    recent = tuple(
        replace(
            r,
            fixture_id="recent" + r.fixture_id,
            kickoff=T + timedelta(days=180),
            available_at=T + timedelta(days=180, hours=8),
            home_goals=4,
        )
        for r in rows()[:30]
    )
    cutoff = T + timedelta(days=181)
    a = fit_population(old + recent, cutoff=cutoff, family="GLOBAL_INDEPENDENT_POISSON")
    assert a.rates[0][1] == pytest.approx(10 / 3)
    with pytest.raises(ValueError, match="fixes"):
        fit_population(rows(), cutoff=cutoff, family="GLOBAL_INDEPENDENT_POISSON", minimum_rows=1)
    with pytest.raises(ValueError, match="postdate"):
        infer_population(a, competition_id="league", cutoff=T + timedelta(days=180))
