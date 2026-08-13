from __future__ import annotations

from datetime import date

import pytest

from elevenvector_quantitative.bootstrap import (
    BOOTSTRAP_POLICY_VERSION,
    TARGETS,
    BootstrapMode,
    _exact_odds_api_io_alias,
    build_bootstrap_plan,
    parse_args,
    persist_highlightly_fixture,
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


def test_bootstrap_competition_universe_is_exactly_governed() -> None:
    assert [
        (target.canonical_name, target.association_code, target.tier, target.highlightly_league_id)
        for target in TARGETS
    ] == [
        ("Championship", "GB-ENG", 2, "34824"),
        ("2. Bundesliga", "DE", 2, "68013"),
        ("Ligue 2", "FR", 2, "53546"),
        ("K League 1", "KR", 1, "249276"),
        ("Eliteserien", "NO", 1, "88437"),
    ]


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
