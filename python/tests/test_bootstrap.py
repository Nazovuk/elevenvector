from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from elevenvector_quantitative.acquisition import AcquisitionStatus
from elevenvector_quantitative.bootstrap import (
    BOOTSTRAP_POLICY_VERSION,
    TARGETS,
    BootstrapExecutor,
    BootstrapMode,
    _exact_odds_api_io_alias,
    build_bootstrap_plan,
    parse_args,
    persist_highlightly_fixture,
)
from elevenvector_quantitative.coverage_closure import select_closure_candidates
from elevenvector_quantitative.targeted_history import (
    CandidateFixture,
    SimulationFixture,
    minimum_additional_prior_matches,
    select_targeted_candidates,
    simulate_basic_eligibility,
)


def test_bootstrap_defaults_to_network_free_dry_run() -> None:
    args = parse_args(["--environment", "production", "--date", "2026-08-12"])
    assert not args.live
    report = build_bootstrap_plan(
        report_date=date(2026, 8, 12), window_days=args.window_days
    ).safe_dict()
    assert report["policy_version"] == BOOTSTRAP_POLICY_VERSION
    assert report["mode"] == "DRY_RUN"
    assert report["automatic_paid_operations"] == "BLOCKED"
    assert report["expected_monetary_cost_gbp"] == "0.00"
    assert report["allowed"] is True


def test_bootstrap_plan_reports_provider_units_reserve_and_cache_reuse() -> None:
    plan = build_bootstrap_plan(
        report_date=date(2026, 8, 12),
        window_days=7,
        known_remaining={"highlightly": 60, "odds_api_io": 200, "the_odds_api": None},
        cached_units={
            ("highlightly", "current_fixture_dates"): 2,
            ("odds_api_io", "william_hill_event_discovery"): 1,
        },
        canonical_completed_before=116,
        rich_history_before=18,
    )
    operations = {(item.provider, item.operation): item for item in plan.operations}
    current = operations[("highlightly", "current_fixture_dates")]
    history = operations[("highlightly", "historical_domains")]
    odds_discovery = operations[("odds_api_io", "william_hill_event_discovery")]
    assert current.estimated_units == 8
    assert current.cached_units == 2
    assert current.planned_live_units == 6
    assert history.estimated_units == 6
    assert history.cumulative_planned_live_units == 17
    assert history.projected_allowance_after == 83
    assert history.reserve_after == 43
    assert odds_discovery.planned_live_units == 0
    assert plan.canonical_completed_before == 116
    assert plan.rich_history_before == 18
    assert all(item.monetary_cost_gbp == "0.00" for item in plan.operations)


def test_bootstrap_blocks_reserve_violation_and_invalid_window() -> None:
    blocked = build_bootstrap_plan(
        report_date=date(2026, 8, 12), window_days=7, known_remaining={"highlightly": 30}
    )
    assert blocked.allowed is False
    with pytest.raises(ValueError, match="between 1 and 7"):
        build_bootstrap_plan(report_date=date(2026, 8, 12), window_days=8)


def test_live_execution_requires_explicit_live_flag() -> None:
    assert parse_args([]).live is False
    assert parse_args(["--live"]).live is True
    assert parse_args(["--status-only"]).status_only is True
    with pytest.raises(SystemExit):
        parse_args(["--live", "--status-only"])
    assert (
        build_bootstrap_plan(
            report_date=date(2026, 8, 12), window_days=7, mode=BootstrapMode.LIVE
        ).mode
        is BootstrapMode.LIVE
    )


def test_unobservable_provider_quota_is_honest_but_hard_allowance_is_enforced() -> None:
    plan = build_bootstrap_plan(report_date=date(2026, 8, 12), window_days=7)
    final_highlightly = [item for item in plan.operations if item.provider == "highlightly"][-1]
    assert final_highlightly.known_remaining is None
    assert final_highlightly.reserve_after is None
    assert final_highlightly.projected_allowance_after == 27
    assert final_highlightly.allowed is True


class _UnexpectedDatabaseUse:
    def execute(self, *_args: object, **_kwargs: object) -> None:
        raise AssertionError("unapproved competition must be rejected before persistence")


def test_bootstrap_rejects_unapproved_or_identity_mismatched_competitions() -> None:
    database = _UnexpectedDatabaseUse()
    assert (
        persist_highlightly_fixture(
            database,
            {"id": 1, "league": {"id": "not-approved", "name": "Other", "season": 2026}},
        )
        is None
    )
    assert (
        persist_highlightly_fixture(
            database,
            {"id": 2, "league": {"id": "68013", "name": "Wrong name", "season": 2026}},
        )
        is None
    )


def test_bootstrap_competition_universe_is_registry_driven_and_exact() -> None:
    assert len(TARGETS) == 38
    assert len({target.highlightly_league_id for target in TARGETS}) == len(TARGETS)
    assert (
        next(
            target for target in TARGETS if target.canonical_name == "Chinese Super League"
        ).expected_provider_name
        == "Super League"
    )


def test_odds_api_io_aliases_are_exact_and_competition_scoped() -> None:
    assert _exact_odds_api_io_alias(
        canonical_name="Reims",
        provider_name="Stade Reims",
        provider_league_name="France - Ligue 2",
    )
    assert _exact_odds_api_io_alias(
        canonical_name="Pau FC",
        provider_name="Pau FC",
        provider_league_name="France - Ligue 2",
    )
    assert not _exact_odds_api_io_alias(
        canonical_name="Reims",
        provider_name="Stade Reims",
        provider_league_name="England - Championship",
    )
    assert not _exact_odds_api_io_alias(
        canonical_name="Reims",
        provider_name="Reims FC",
        provider_league_name="France - Ligue 2",
    )


class _Rows:
    def __init__(self, values: list[tuple[object, ...]]) -> None:
        self.values = values

    def fetchall(self) -> list[tuple[object, ...]]:
        return self.values


class _MappedMarketConnection:
    def __init__(self, fixture: tuple[object, ...], mapping: tuple[object, ...]) -> None:
        self.fixture = fixture
        self.mapping = mapping

    def execute(self, sql: str, _params: object = None) -> _Rows:
        if "FROM fixtures AS fixture" in sql:
            return _Rows([self.fixture])
        if "FROM provider_entity_mappings" in sql:
            return _Rows([self.mapping])
        raise AssertionError(f"unexpected market SQL: {sql[:80]}")


class _MappedMarketAdapter:
    def __init__(self) -> None:
        self.moneyline_calls = 0

    def william_hill_events(self, **_kwargs: object) -> object:
        raise AssertionError("durable verified mapping must suppress event discovery")

    def william_hill_moneyline(self, *_args: object, **_kwargs: object) -> object:
        self.moneyline_calls += 1
        return SimpleNamespace(status=AcquisitionStatus.NETWORK_DISABLED)


def test_market_execution_reuses_verified_mapping_without_event_discovery() -> None:
    fixture_id, competition_id, home_id, away_id, mapping_id = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    kickoff = datetime(2026, 8, 16, 14, tzinfo=UTC)
    connection = _MappedMarketConnection(
        (
            fixture_id,
            competition_id,
            home_id,
            away_id,
            "Bolton",
            "Preston",
            kickoff,
            "Championship",
        ),
        (mapping_id, "provider-event-1", fixture_id),
    )
    adapter = _MappedMarketAdapter()
    executor = object.__new__(BootstrapExecutor)
    executor.connection = connection
    executor.odds_api_io = adapter

    assert executor._markets((fixture_id,), kickoff.date(), 7) == 0
    assert adapter.moneyline_calls == 1


def test_targeted_history_minimum_team_history_is_explicit() -> None:
    cutoff = datetime(2026, 8, 14, tzinfo=UTC)
    assert minimum_additional_prior_matches([], cutoff) == 3
    assert minimum_additional_prior_matches([cutoff - timedelta(days=7)], cutoff) == 2
    assert (
        minimum_additional_prior_matches(
            [cutoff - timedelta(days=21), cutoff - timedelta(days=14), cutoff - timedelta(days=7)],
            cutoff,
        )
        == 0
    )


def _candidate(index: int, home: str, away: str) -> CandidateFixture:
    kickoff = datetime(2025, 1, index + 1, 15, tzinfo=UTC)
    return CandidateFixture(
        str(index),
        "Ligue 2",
        home,
        away,
        kickoff,
        kickoff + timedelta(hours=8),
        {"id": str(index)},
        datetime(2026, 8, 13, tzinfo=UTC),
    )


def test_targeted_selection_deduplicates_and_is_incremental() -> None:
    candidates = (
        _candidate(1, "A", "B"),
        _candidate(2, "A", "B"),
        _candidate(3, "A", "B"),
        _candidate(4, "A", "B"),
        _candidate(4, "A", "B"),
    )
    selected = select_targeted_candidates(
        existing=(),
        candidates=candidates,
        upcoming_team_keys=frozenset({"A", "B"}),
        threshold=1,
    )
    assert len({item.provider_fixture_id for item in selected}) == len(selected)
    result = simulate_basic_eligibility(
        [
            SimulationFixture(
                item.provider_fixture_id,
                item.competition,
                item.home_team_key,
                item.away_team_key,
                item.kickoff,
                item.model_available_at,
            )
            for item in selected
        ],
        frozenset({"A", "B"}),
    )
    assert result.eligible_count == 1
    assert result.covered_upcoming_team_keys == frozenset({"A", "B"})
    assert (
        select_targeted_candidates(
            existing=tuple(
                SimulationFixture(
                    item.provider_fixture_id,
                    item.competition,
                    item.home_team_key,
                    item.away_team_key,
                    item.kickoff,
                    item.model_available_at,
                )
                for item in selected
            ),
            candidates=(_candidate(5, "A", "B"),),
            upcoming_team_keys=frozenset({"A", "B"}),
            threshold=1,
        )
        == ()
    )


def test_targeted_simulation_blocks_target_future_and_simultaneous_leakage() -> None:
    kickoff = datetime(2025, 2, 1, 15, tzinfo=UTC)
    fixtures = [
        SimulationFixture(
            str(index),
            "Ligue 2",
            "A",
            "B",
            kickoff,
            kickoff + timedelta(hours=8),
        )
        for index in range(4)
    ]
    result = simulate_basic_eligibility(fixtures, frozenset({"A", "B"}))
    assert result.eligible_count == 0
    assert result.covered_upcoming_team_keys == frozenset()


def test_coverage_closure_selection_is_target_complete_and_reverse_minimal() -> None:
    candidates = tuple(_candidate(index, "A", "B") for index in range(1, 6))
    selected = select_closure_candidates(
        existing=(), candidates=candidates, target_team_keys=frozenset({"A", "B"})
    )
    result = simulate_basic_eligibility(
        tuple(
            SimulationFixture(
                item.provider_fixture_id,
                item.competition,
                item.home_team_key,
                item.away_team_key,
                item.kickoff,
                item.model_available_at,
            )
            for item in selected
        ),
        frozenset({"A", "B"}),
    )
    assert result.covered_upcoming_team_keys == frozenset({"A", "B"})
    for removed in selected:
        trial = tuple(item for item in selected if item is not removed)
        trial_result = simulate_basic_eligibility(
            tuple(
                SimulationFixture(
                    item.provider_fixture_id,
                    item.competition,
                    item.home_team_key,
                    item.away_team_key,
                    item.kickoff,
                    item.model_available_at,
                )
                for item in trial
            ),
            frozenset({"A", "B"}),
        )
        assert trial_result.covered_upcoming_team_keys != frozenset({"A", "B"})
