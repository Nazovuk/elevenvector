from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import product
from uuid import UUID, uuid4

import pytest

from elevenvector_quantitative.decision import (
    BAQ_COMPONENT_KEYS,
    MAX_PRIMARY_SELECTIONS,
    CandidateEvidence,
    CompetitionIdentity,
    CostStatus,
    DailyDecisionRun,
    DecisionError,
    DecisionState,
    EnrichmentNeed,
    EnrichmentProvider,
    FixtureUniverseInput,
    PlanStatus,
    PoolMode,
    ProviderBudget,
    ReasonCode,
    RobustnessTier,
    RunMode,
    ScreenEvidence,
    assess_baq,
    build_s0_universe,
    competition_is_allowed,
    dry_run_report,
    evaluate_candidate,
    plan_s2_enrichment,
    rank_betting_opportunities,
    rank_forecast_confidence,
    reconcile_baq,
    run_daily_pipeline,
    screen_recall,
    screen_s1,
    summarize_costs,
    withdraw_decision,
)
from elevenvector_quantitative.features import PredictionStage
from elevenvector_quantitative.market import (
    CompletionState,
    EvidenceQualityState,
    FreshnessState,
    Market,
    Outcome,
    WilliamHillEvidenceState,
)

NOW = datetime(2026, 8, 12, 9, tzinfo=UTC)


def competition(name: str = "Premier League", *, code: str = "GB-ENG", tier: int = 1):
    return CompetitionIdentity(uuid4(), name, code, tier, "DOMESTIC_LEAGUE", "ACTIVE")


def fixture(*, comp: CompetitionIdentity | None = None, wh=WilliamHillEvidenceState.CONFIRMED):
    return FixtureUniverseInput(
        uuid4(),
        comp or competition(),
        uuid4(),
        uuid4(),
        NOW + timedelta(hours=5),
        "SCHEDULED",
        william_hill_state=wh,
    )


def good_baq():
    return assess_baq(
        evidence_state=WilliamHillEvidenceState.CONFIRMED,
        freshness_state=FreshnessState.FRESH,
        completion_state=CompletionState.COMPLETE,
        identity_valid=True,
        consistency_state=EvidenceQualityState.CONSISTENT,
        timestamp_integrity=True,
        overround_valid=True,
    )


def candidate(*, fixture_id: UUID | None = None, **changes):
    values = dict(
        fixture_id=fixture_id or uuid4(),
        kickoff_at=NOW + timedelta(hours=5),
        market=Market.MATCH_RESULT_1X2,
        outcome=Outcome.HOME,
        prediction_snapshot_id=uuid4(),
        market_intelligence_snapshot_id=uuid4(),
        model_probability=0.58,
        market_fair_probability=0.53,
        offered_odds=1.90,
        edge=0.05,
        expected_value=0.102,
        feq=82.0,
        baq=good_baq(),
        prediction_stage=PredictionStage.PRE_XI,
        calibrated=True,
        production_champion_available=True,
    )
    values.update(changes)
    return CandidateEvidence(**values)


def test_s0_exact_allowlist_and_wh_overlay() -> None:
    assert competition_is_allowed(competition("Championship", code="GB-ENG", tier=2))
    assert competition_is_allowed(competition("Ligue 2", code="FR", tier=2))
    assert competition_is_allowed(competition("2. Bundesliga", code="DE", tier=2))
    assert not competition_is_allowed(competition("League One", code="GB-ENG", tier=3))
    assert not competition_is_allowed(competition("Serie B", code="IT", tier=2))
    inputs = [fixture(wh=state) for state in WilliamHillEvidenceState]
    universe = build_s0_universe(inputs, report_date=NOW.date())
    assert all(item.eligible for item in universe)
    assert {item.fixture.william_hill_state for item in universe} == set(WilliamHillEvidenceState)


def test_s0_rejects_status_identity_and_non_exact_competition() -> None:
    wrong = replace(fixture(), fixture_status="COMPLETED", identity_resolved=False)
    fuzzy = replace(fixture(), competition=replace(competition(), exact_mapping=False))
    results = {
        item.fixture.fixture_id: item
        for item in build_s0_universe([wrong, fuzzy], report_date=NOW.date())
    }
    assert ReasonCode.FIXTURE_STATUS_INVALID in results[wrong.fixture_id].reasons
    assert ReasonCode.IDENTITY_CONFLICT in results[wrong.fixture_id].reasons
    assert results[fuzzy.fixture_id].reasons == (ReasonCode.COMPETITION_EXCLUDED,)


def test_s1_is_conservative_and_consumes_zero_enrichment() -> None:
    universe = build_s0_universe([fixture()], report_date=NOW.date())[0]
    no_edge = screen_s1(ScreenEvidence(universe, 80, True, -0.01, -0.02, True))
    plausible = screen_s1(ScreenEvidence(universe, 80, True, 0.01, 0.01, True))
    assert not no_edge.retained and no_edge.state is DecisionState.PASS_NO_EDGE
    assert no_edge.estimated_enrichment_units == 0
    assert plausible.retained and plausible.state is DecisionState.WATCH
    assert ReasonCode.UNVALIDATED_HIGH_RECALL_POLICY in plausible.reasons
    assert screen_recall({universe.fixture.fixture_id}, {universe.fixture.fixture_id}) == 1.0
    assert screen_recall(set(), set()) is None


def test_user_selected_pool_bypasses_s1_elimination() -> None:
    universe = build_s0_universe([fixture()], report_date=NOW.date())[0]
    result = screen_s1(ScreenEvidence(universe, 10, False), pool_mode=PoolMode.USER_SELECTED)
    assert result.retained and result.state is DecisionState.WATCH


def test_s2_is_survivor_only_cache_first_and_free_only() -> None:
    survivor, passed = uuid4(), uuid4()
    needs = [
        EnrichmentNeed(
            survivor, "BTTS", "market", EnrichmentProvider.THE_ODDS_API, "btts", False, 1
        ),
        EnrichmentNeed(passed, "BTTS", "market", EnrichmentProvider.THE_ODDS_API, "btts", False, 1),
        EnrichmentNeed(
            survivor, "O/U", "cached", EnrichmentProvider.THE_ODDS_API, "totals", True, 1
        ),
        EnrichmentNeed(
            survivor,
            "paid",
            "blocked",
            EnrichmentProvider.HIGHLIGHTLY,
            "detail",
            False,
            1,
            Decimal("0.01"),
        ),
    ]
    budgets = {
        EnrichmentProvider.THE_ODDS_API: ProviderBudget(EnrichmentProvider.THE_ODDS_API, 10, 20, 5),
        EnrichmentProvider.HIGHLIGHTLY: ProviderBudget(EnrichmentProvider.HIGHLIGHTLY, 10, None, 5),
    }
    plan = plan_s2_enrichment({survivor}, needs, budgets)
    assert len(plan) == 3
    assert [item.status for item in plan] == [
        PlanStatus.PLANNED_FREE,
        PlanStatus.CACHE_HIT,
        PlanStatus.BLOCKED_COST,
    ]
    assert all(item.need.fixture_id == survivor for item in plan)


def test_s2_quota_reserve_blocks_scarce_request() -> None:
    fixture_id = uuid4()
    plan = plan_s2_enrichment(
        {fixture_id},
        [
            EnrichmentNeed(
                fixture_id, "BTTS", "market", EnrichmentProvider.THE_ODDS_API, "btts", False, 2
            )
        ],
        {EnrichmentProvider.THE_ODDS_API: ProviderBudget(EnrichmentProvider.THE_ODDS_API, 0, 6, 5)},
    )
    assert plan[0].status is PlanStatus.BLOCKED_QUOTA


def test_baq_is_separate_and_hard_blocks_market_defects() -> None:
    good = good_baq()
    assert good.score == 100
    assert tuple(good.components) == BAQ_COMPONENT_KEYS
    assert good.weighted_score == 100
    assert good.cap_reasons == ()
    stale = assess_baq(
        evidence_state=WilliamHillEvidenceState.ASSUMED,
        freshness_state=FreshnessState.STALE,
        completion_state=CompletionState.INCOMPLETE,
        identity_valid=False,
        consistency_state=EvidenceQualityState.CONFLICTED,
        timestamp_integrity=False,
        overround_valid=False,
    )
    assert stale.score == 0
    assert stale.weighted_score == 0
    assert ReasonCode.WH_NOT_CONFIRMED in stale.blockers
    assert ReasonCode.TIMESTAMP_INTEGRITY_FAILURE in stale.blockers
    assert stale.cap_reasons == (
        ReasonCode.WH_NOT_CONFIRMED,
        ReasonCode.MARKET_STALE,
        ReasonCode.MARKET_MAPPING_UNRESOLVED,
        ReasonCode.MARKET_CONFLICTED,
        ReasonCode.TIMESTAMP_INTEGRITY_FAILURE,
    )


def test_baq_reconciliation_rejects_unknown_non_finite_and_out_of_range_components() -> None:
    assessment = good_baq()
    assert reconcile_baq(assessment.components, assessment.blockers) == (100, 100, ())
    for components in (
        {**assessment.components, "unknown": 10.0},
        {**assessment.components, "quote_freshness": float("nan")},
        {**assessment.components, "market_identity": 101.0},
    ):
        with pytest.raises(DecisionError):
            reconcile_baq(components, assessment.blockers)


def test_baq_v1_outputs_are_unchanged_across_all_policy_inputs() -> None:
    for evidence_state, freshness, completion, identity, consistency, timing, overround in product(
        WilliamHillEvidenceState,
        FreshnessState,
        CompletionState,
        (False, True),
        EvidenceQualityState,
        (False, True),
        (False, True),
    ):
        result = assess_baq(
            evidence_state=evidence_state,
            freshness_state=freshness,
            completion_state=completion,
            identity_valid=identity,
            consistency_state=consistency,
            timestamp_integrity=timing,
            overround_valid=overround,
        )
        expected = sum(
            result.components[key] * weight
            for key, weight in {
                "bookmaker_confirmation": 0.20,
                "quote_freshness": 0.25,
                "market_completeness": 0.15,
                "market_identity": 0.20,
                "provider_consistency": 0.10,
                "prediction_quote_timestamp_integrity": 0.10,
            }.items()
        )
        if evidence_state is not WilliamHillEvidenceState.CONFIRMED:
            expected = min(expected, 50)
        if freshness not in {FreshnessState.FRESH, FreshnessState.AGING}:
            expected = min(expected, 40)
        if not identity:
            expected = 0
        if consistency is EvidenceQualityState.CONFLICTED:
            expected = min(expected, 60)
        if not timing:
            expected = 0
        assert result.score == round(expected, 6)


@pytest.mark.parametrize(
    ("changes", "state"),
    [
        ({"identity_valid": False}, DecisionState.PASS_DATA),
        ({"feq": 20.0}, DecisionState.PASS_DATA),
        (
            {
                "baq": assess_baq(
                    evidence_state=WilliamHillEvidenceState.ASSUMED,
                    freshness_state=FreshnessState.FRESH,
                    completion_state=CompletionState.COMPLETE,
                    identity_valid=True,
                    consistency_state=EvidenceQualityState.SINGLE_SOURCE,
                    timestamp_integrity=True,
                    overround_valid=True,
                )
            },
            DecisionState.PASS_MARKET,
        ),
        ({"edge": -0.01, "expected_value": -0.01}, DecisionState.PASS_NO_EDGE),
        ({"calibrated": False}, DecisionState.PASS_UNCERTAINTY),
        ({"prediction_stage": PredictionStage.EARLY}, DecisionState.CANDIDATE),
        ({}, DecisionState.ACTIONABLE),
        ({"kickoff_at": NOW - timedelta(minutes=1)}, DecisionState.EXPIRED),
    ],
)
def test_decision_states(changes, state) -> None:
    assert (
        evaluate_candidate(candidate(**changes), mode=RunMode.PRODUCTION, as_of=NOW).state is state
    )


def test_current_no_champion_production_is_never_actionable() -> None:
    decision = evaluate_candidate(
        candidate(production_champion_available=False), mode=RunMode.PRODUCTION, as_of=NOW
    )
    assert decision.state is DecisionState.WATCH
    assert decision.reason_codes == (ReasonCode.NO_PRODUCTION_CHAMPION,)
    research = evaluate_candidate(
        candidate(production_champion_available=False), mode=RunMode.RESEARCH, as_of=NOW
    )
    assert research.state is DecisionState.ACTIONABLE
    assert research.mode is RunMode.RESEARCH


def test_m10_lineup_gate_and_selective_s2_enrichment() -> None:
    missing = evaluate_candidate(
        candidate(lineup_required=True, xi_evidence_available=False),
        mode=RunMode.PRODUCTION,
        as_of=NOW,
    )
    assert missing.state is DecisionState.WATCH
    assert missing.reason_codes == (ReasonCode.LINEUP_EVIDENCE_REQUIRED,)
    uncertain = evaluate_candidate(
        candidate(lineup_required=True, lineup_uncertainty=0.8),
        mode=RunMode.PRODUCTION,
        as_of=NOW,
    )
    assert uncertain.state is DecisionState.PASS_UNCERTAINTY
    survivor, eliminated = uuid4(), uuid4()
    plan = plan_s2_enrichment(
        {survivor},
        [
            EnrichmentNeed(
                survivor,
                "PLAYER_XI",
                "lineup readiness",
                EnrichmentProvider.HIGHLIGHTLY,
                "fixture-lineups",
                True,
                1,
            ),
            EnrichmentNeed(
                eliminated,
                "PLAYER_XI",
                "not a survivor",
                EnrichmentProvider.HIGHLIGHTLY,
                "fixture-lineups",
                False,
                1,
            ),
        ],
        {EnrichmentProvider.HIGHLIGHTLY: ProviderBudget(EnrichmentProvider.HIGHLIGHTLY)},
    )
    assert len(plan) == 1
    assert plan[0].status is PlanStatus.CACHE_HIT


def test_robustness_does_not_fabricate_r3_or_lower_bound() -> None:
    decision = evaluate_candidate(candidate(), mode=RunMode.PRODUCTION, as_of=NOW)
    assert decision.robustness_tier is RobustnessTier.R2
    assert decision.odds_break_even == pytest.approx(1 / 0.58)
    assert not hasattr(decision, "p_lower")


def test_ranking_maximum_not_quota_and_one_primary_per_fixture() -> None:
    shared = uuid4()
    decisions = [
        evaluate_candidate(
            candidate(fixture_id=shared, market=Market.MATCH_RESULT_1X2, outcome=Outcome.HOME),
            mode=RunMode.PRODUCTION,
            as_of=NOW,
        ),
        evaluate_candidate(
            candidate(
                fixture_id=shared,
                market=Market.BTTS,
                outcome=Outcome.YES,
                edge=0.08,
                expected_value=0.15,
            ),
            mode=RunMode.PRODUCTION,
            as_of=NOW,
        ),
    ] + [evaluate_candidate(candidate(), mode=RunMode.PRODUCTION, as_of=NOW) for _ in range(6)]
    ranked = rank_betting_opportunities(decisions)
    assert len(ranked.primary) == MAX_PRIMARY_SELECTIONS
    assert len({item.fixture_id for item in ranked.primary}) == len(ranked.primary)
    assert any(ReasonCode.SAME_FIXTURE_SECONDARY in item.reason_codes for item in ranked.secondary)
    two = rank_betting_opportunities(decisions[:1] + decisions[2:3])
    assert len(two.primary) == 2
    assert not rank_betting_opportunities([]).primary


def test_ranking_is_not_probability_or_ev_alone_and_is_deterministic() -> None:
    high_probability = evaluate_candidate(
        candidate(
            model_probability=0.80, offered_odds=1.30, edge=0.04, expected_value=0.04, feq=72
        ),
        mode=RunMode.PRODUCTION,
        as_of=NOW,
    )
    supported = evaluate_candidate(
        candidate(
            model_probability=0.50, offered_odds=2.20, edge=0.05, expected_value=0.10, feq=90
        ),
        mode=RunMode.PRODUCTION,
        as_of=NOW,
    )
    first = rank_betting_opportunities([high_probability, supported]).primary
    second = rank_betting_opportunities([supported, high_probability]).primary
    assert first == second
    assert first[0].fixture_id == supported.fixture_id


def test_forecast_and_betting_rankings_are_separate() -> None:
    poor_price = evaluate_candidate(
        candidate(model_probability=0.78, edge=-0.01, expected_value=-0.02, feq=95),
        mode=RunMode.PRODUCTION,
        as_of=NOW,
    )
    value = evaluate_candidate(
        candidate(model_probability=0.48, feq=80), mode=RunMode.PRODUCTION, as_of=NOW
    )
    assert rank_forecast_confidence([poor_price, value])[0].fixture_id == poor_price.fixture_id
    assert [
        item.fixture_id for item in rank_betting_opportunities([poor_price, value]).primary
    ] == [value.fixture_id]


def test_shadow_never_emits_production_actionability() -> None:
    decision = evaluate_candidate(candidate(), mode=RunMode.SHADOW, as_of=NOW)
    assert decision.state is DecisionState.CANDIDATE
    assert decision.reason_codes == (ReasonCode.SHADOW_OBSERVATIONAL_ONLY,)
    assert not rank_betting_opportunities([decision]).primary


def test_withdrawal_creates_new_immutable_lifecycle_record() -> None:
    initial = evaluate_candidate(candidate(), mode=RunMode.PRODUCTION, as_of=NOW)
    withdrawn = withdraw_decision(
        initial, reason=ReasonCode.PRICE_BELOW_POLICY, as_of=NOW + timedelta(minutes=5)
    )
    assert withdrawn.id != initial.id
    assert withdrawn.previous_decision_id == initial.id
    assert withdrawn.state is DecisionState.WITHDRAWN


def test_cost_summary_light_normal_stress() -> None:
    provider = EnrichmentProvider.THE_ODDS_API
    fixture_id = uuid4()
    need = EnrichmentNeed(fixture_id, "BTTS", "market", provider, "btts", False, 1)
    for remaining, expected in [(50, CostStatus.OK), (6, CostStatus.RESERVE_PRESSURE)]:
        budgets = {provider: ProviderBudget(provider, 10, remaining, 5)}
        plan = plan_s2_enrichment({fixture_id}, [need], budgets)
        assert summarize_costs(budgets, plan)[0].status is expected
    blocked = plan_s2_enrichment(
        {fixture_id},
        [replace(need, expected_monetary_cost_gbp=Decimal("1.00"))],
        {provider: ProviderBudget(provider, 10, 50, 5)},
    )
    summary = summarize_costs({provider: ProviderBudget(provider, 10, 50, 5)}, blocked)[0]
    assert summary.status is CostStatus.BLOCKED
    assert summary.monetary_cost_gbp == Decimal("0.00")


def test_daily_run_enforces_top_five_and_no_champion() -> None:
    run = DailyDecisionRun.create(
        report_date=NOW.date(),
        as_of=NOW,
        mode=RunMode.PRODUCTION,
        pool_mode=PoolMode.AUTOMATIC,
        s0_count=10,
        s1_retained_count=4,
        s2_candidate_count=3,
        candidate_count=2,
        actionable_count=0,
        primary_count=0,
        production_status="NO_PRODUCTION_CHAMPION",
    )
    assert run.primary_count == 0
    with pytest.raises(DecisionError):
        DailyDecisionRun.create(
            report_date=NOW.date(),
            as_of=NOW,
            mode=RunMode.RESEARCH,
            pool_mode=PoolMode.AUTOMATIC,
            s0_count=10,
            s1_retained_count=10,
            s2_candidate_count=10,
            candidate_count=10,
            actionable_count=10,
            primary_count=6,
            production_status="NON_PRODUCTION",
        )


def test_dry_run_is_local_free_only_and_no_champion() -> None:
    report = dry_run_report(report_date=date(2026, 8, 12), mode=RunMode.PRODUCTION, as_of=NOW)
    assert report["acquisition_mode"] == "FREE_ONLY"
    assert report["paid_operation"] == "NO_AUTOMATIC_PAID_OPERATION"
    assert report["production_status"] == "NO_PRODUCTION_CHAMPION"
    assert report["actionable_primary_count"] == 0


def test_end_to_end_pipeline_is_deterministic_and_no_champion_abstains() -> None:
    source = fixture()
    universe = build_s0_universe([source], report_date=NOW.date())[0]
    screen = ScreenEvidence(universe, 85, True, 0.05, 0.10, True)
    evidence = candidate(fixture_id=source.fixture_id, production_champion_available=False)
    arguments = dict(
        report_date=NOW.date(),
        as_of=NOW,
        mode=RunMode.PRODUCTION,
        pool_mode=PoolMode.AUTOMATIC,
        fixtures=[source],
        screen_evidence={source.fixture_id: screen},
        enrichment_needs=[],
        candidate_evidence=[evidence],
        budgets={},
    )
    first = run_daily_pipeline(**arguments)
    second = run_daily_pipeline(**arguments)
    assert first == second
    assert first.run.production_status == "NO_PRODUCTION_CHAMPION"
    assert first.decisions[0].state is DecisionState.WATCH
    assert first.betting_ranking.primary == ()
