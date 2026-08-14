from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from elevenvector_quantitative.competition_universe import COUNTRIES
from elevenvector_quantitative.production_capacity import CapacityInputs, build_capacity_model
from elevenvector_quantitative.universe_population import (
    FixtureCheckpoint,
    PopulationMode,
    PopulationState,
    build_catalogue_plan,
    london_horizon,
    next_page_state,
    plan_fixture_population,
)

NOW = datetime(2026, 8, 14, 12, tzinfo=UTC)


def _complete(day: date, *, refresh_after: datetime, total: int = 250) -> FixtureCheckpoint:
    return FixtureCheckpoint(
        day,
        PopulationMode.BOOTSTRAP,
        300,
        total,
        "COMPLETE",
        NOW - timedelta(hours=1),
        refresh_after,
    )


def test_catalogue_resume_never_reacquires_page_zero_and_preserves_reserve() -> None:
    plan = build_catalogue_plan(acquired_offsets=[0, 200], total_count=551, used_today=78)
    assert plan.missing_offsets == (100, 300, 400, 500)
    assert plan.executable_offsets == (100, 300)
    assert plan.deferred_offsets == (400, 500)

    blocked = build_catalogue_plan(acquired_offsets=[0], total_count=551, used_today=80)
    assert blocked.executable_offsets == ()
    assert blocked.state == "DEFERRED_BY_DEVELOPMENT_QUOTA"


def test_pending_catalogue_evidence_is_not_provider_unavailable() -> None:
    pending = [
        country for country in COUNTRIES if country.tier_one_status == "CATALOGUE_EVIDENCE_PENDING"
    ]
    assert len(COUNTRIES) == 69
    assert len(pending) == 46
    assert not any(
        country.tier_one_status == "PROVIDER_UNAVAILABLE"
        or country.tier_two_status == "PROVIDER_UNAVAILABLE"
        for country in COUNTRIES
    )


def test_bootstrap_and_steady_state_are_distinct_and_cache_valid_skips() -> None:
    horizon = london_horizon(NOW)
    checkpoints = [
        _complete(horizon[0], refresh_after=NOW + timedelta(minutes=1)),
        _complete(horizon[1], refresh_after=NOW - timedelta(minutes=1)),
    ]
    plan = plan_fixture_population(
        as_of=NOW,
        checkpoints=checkpoints,
        persisted_dates=[],
        used_today=0,
    )
    assert horizon[0] in plan.fresh_dates
    stale = next(item for item in plan.work if item.discovery_date == horizon[1])
    assert stale.mode is PopulationMode.STEADY_STATE
    assert stale.reason == "DATE_TTL_EXPIRED"
    missing = next(item for item in plan.work if item.discovery_date == horizon[-1])
    assert missing.mode is PopulationMode.BOOTSTRAP


def test_horizon_roll_adds_exactly_one_new_far_end_date() -> None:
    first = london_horizon(NOW)
    second = london_horizon(NOW + timedelta(days=1))
    assert set(second) - set(first) == {first[-1] + timedelta(days=1)}
    assert set(first) - set(second) == {first[0]}


def test_partial_and_quota_interruption_resume_from_next_offset() -> None:
    horizon = london_horizon(NOW)
    checkpoint = FixtureCheckpoint(
        horizon[0],
        PopulationMode.BOOTSTRAP,
        300,
        703,
        "BLOCKED_DEVELOPMENT_QUOTA",
        NOW,
        None,
    )
    plan = plan_fixture_population(
        as_of=NOW,
        checkpoints=[checkpoint],
        persisted_dates=[],
        used_today=80,
    )
    resumed = next(item for item in plan.work if item.discovery_date == horizon[0])
    assert resumed.next_offset == 300
    assert resumed.reason == "RESUME_DURABLE_CHECKPOINT"
    assert plan.state is PopulationState.BLOCKED_DEVELOPMENT_QUOTA
    assert next_page_state(offset=300, returned=100, total_count=703) == (
        400,
        "PARTIAL_RESUMABLE",
    )
    assert next_page_state(offset=700, returned=3, total_count=703) == (800, "COMPLETE")


def test_capacity_model_is_deterministic_and_rejects_invalid_scope() -> None:
    first = build_capacity_model()
    second = build_capacity_model()
    assert first == second
    assert first["fixture_volume"] == {
        "typical_weekday": 54,
        "typical_weekend": 268,
        "peak_day": 291,
        "seven_day_horizon": 803,
        "monthly_activations": 3493,
    }
    assert first["database"]["12_month_bytes"] == 1_373_277_184

    try:
        build_capacity_model(
            CapacityInputs(active_competitions_observed=38, maximum_target_competitions=37)
        )
    except ValueError as error:
        assert "maximum target" in str(error)
    else:
        raise AssertionError("invalid capacity scope was accepted")
