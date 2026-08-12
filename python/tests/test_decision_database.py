from __future__ import annotations

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors

from elevenvector_quantitative.decision import (
    CandidateEvidence,
    DailyDecisionRun,
    DecisionService,
    DecisionState,
    PoolMode,
    ReasonCode,
    RunMode,
    assess_baq,
    evaluate_candidate,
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

pytestmark = pytest.mark.database


@pytest.fixture()
def connection():
    database_url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not database_url:
        pytest.skip("ELEVENVECTOR_DATABASE_URL is required for database tests")
    with psycopg.connect(database_url) as database_connection:
        yield database_connection


def seed_fixture(connection) -> tuple[object, datetime]:
    suffix = str(uuid4())
    competition_id = connection.execute(
        """INSERT INTO competitions (
            canonical_name, association_code, competition_type, tier, coverage_status
        ) VALUES (%s, 'GB-ENG', 'DOMESTIC_LEAGUE', 1, 'ACTIVE') RETURNING id""",
        (f"M9 League {suffix}",),
    ).fetchone()[0]
    season_id = connection.execute(
        """INSERT INTO competition_seasons (competition_id, season_label)
        VALUES (%s, '2026-27') RETURNING id""",
        (competition_id,),
    ).fetchone()[0]
    home_id = connection.execute(
        "INSERT INTO teams (canonical_name, team_class) VALUES (%s, 'SENIOR_MEN') RETURNING id",
        (f"Home {suffix}",),
    ).fetchone()[0]
    away_id = connection.execute(
        "INSERT INTO teams (canonical_name, team_class) VALUES (%s, 'SENIOR_MEN') RETURNING id",
        (f"Away {suffix}",),
    ).fetchone()[0]
    kickoff = datetime.now(UTC) + timedelta(hours=6)
    fixture_id = connection.execute(
        """INSERT INTO fixtures (competition_season_id, home_team_id, away_team_id, kickoff_at)
        VALUES (%s,%s,%s,%s) RETURNING id""",
        (season_id, home_id, away_id, kickoff),
    ).fetchone()[0]
    connection.commit()
    return fixture_id, kickoff


def baq():
    return assess_baq(
        evidence_state=WilliamHillEvidenceState.CONFIRMED,
        freshness_state=FreshnessState.FRESH,
        completion_state=CompletionState.COMPLETE,
        identity_valid=True,
        consistency_state=EvidenceQualityState.SINGLE_SOURCE,
        timestamp_integrity=True,
        overround_valid=True,
    )


def test_m9_clean_migration_chain_and_immutable_lifecycle(connection) -> None:
    migrations = {
        row[0] for row in connection.execute("SELECT version FROM schema_migrations").fetchall()
    }
    assert "0007_m9_decision_engine.sql" in migrations
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    }
    assert {"daily_decision_runs", "decision_snapshots", "decision_cost_summaries"} <= tables

    fixture_id, kickoff = seed_fixture(connection)
    now = datetime.now(UTC)
    run = DailyDecisionRun.create(
        report_date=now.date(),
        as_of=now,
        mode=RunMode.RESEARCH,
        pool_mode=PoolMode.AUTOMATIC,
        s0_count=1,
        s1_retained_count=1,
        s2_candidate_count=1,
        candidate_count=1,
        actionable_count=0,
        primary_count=0,
        production_status="NON_PRODUCTION",
    )
    service = DecisionService(connection)
    service.persist_run(run)
    candidate = evaluate_candidate(
        CandidateEvidence(
            fixture_id=fixture_id,
            kickoff_at=kickoff,
            market=Market.MATCH_RESULT_1X2,
            outcome=Outcome.HOME,
            prediction_snapshot_id=uuid4(),
            market_intelligence_snapshot_id=uuid4(),
            model_probability=0.56,
            market_fair_probability=0.51,
            offered_odds=1.95,
            edge=0.05,
            expected_value=0.092,
            feq=80,
            baq=baq(),
            prediction_stage=PredictionStage.EARLY,
            calibrated=True,
            production_champion_available=False,
        ),
        mode=RunMode.RESEARCH,
        as_of=now,
    )
    candidate = replace(
        candidate,
        prediction_snapshot_id=None,
        market_intelligence_snapshot_id=None,
        state=DecisionState.CANDIDATE,
    )
    service.persist_decision(run.id, candidate)
    withdrawn = withdraw_decision(
        candidate, reason=ReasonCode.EDGE_DISAPPEARED, as_of=now + timedelta(minutes=2)
    )
    service.persist_decision(run.id, withdrawn)
    connection.commit()
    rows = connection.execute(
        """SELECT state, previous_decision_id FROM decision_snapshots
        WHERE run_id = %s ORDER BY decided_at""",
        (run.id,),
    ).fetchall()
    assert rows == [("CANDIDATE", None), ("WITHDRAWN", candidate.id)]
    with pytest.raises(errors.RaiseException):
        with connection.transaction():
            connection.execute(
                "UPDATE decision_snapshots SET state='WATCH' WHERE id=%s", (candidate.id,)
            )


def test_database_blocks_actionable_in_no_champion_production_run(connection) -> None:
    fixture_id, kickoff = seed_fixture(connection)
    now = datetime.now(UTC)
    run = DailyDecisionRun.create(
        report_date=now.date(),
        as_of=now,
        mode=RunMode.PRODUCTION,
        pool_mode=PoolMode.AUTOMATIC,
        s0_count=1,
        s1_retained_count=1,
        s2_candidate_count=1,
        candidate_count=1,
        actionable_count=0,
        primary_count=0,
        production_status="NO_PRODUCTION_CHAMPION",
    )
    service = DecisionService(connection)
    service.persist_run(run)
    decision = evaluate_candidate(
        CandidateEvidence(
            fixture_id=fixture_id,
            kickoff_at=kickoff,
            market=Market.MATCH_RESULT_1X2,
            outcome=Outcome.HOME,
            prediction_snapshot_id=None,
            market_intelligence_snapshot_id=None,
            model_probability=0.56,
            market_fair_probability=0.51,
            offered_odds=1.95,
            edge=0.05,
            expected_value=0.092,
            feq=80,
            baq=baq(),
            prediction_stage=PredictionStage.PRE_XI,
            calibrated=True,
            production_champion_available=False,
        ),
        mode=RunMode.PRODUCTION,
        as_of=now,
    )
    assert decision.state is not DecisionState.ACTIONABLE
    service.persist_decision(run.id, decision)
    connection.commit()
    assert connection.execute(
        "SELECT count(*) FROM decision_snapshots WHERE run_id=%s AND state='ACTIONABLE'", (run.id,)
    ).fetchone() == (0,)
