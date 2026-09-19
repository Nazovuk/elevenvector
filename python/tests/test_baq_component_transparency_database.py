"""M13.100 disposable PostgreSQL BAQ component qualification."""

from __future__ import annotations

import hashlib
import importlib.util
import os
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb

from elevenvector_quantitative.decision import (
    BAQ_COMPONENT_KEYS,
    BAQ_COMPONENT_SCHEMA_VERSION,
    BAQ_POLICY_VERSION,
    CandidateEvidence,
    DailyDecisionRun,
    DecisionError,
    DecisionService,
    PoolMode,
    RunMode,
    assess_baq,
    evaluate_candidate,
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
ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db/migrations/0030_m13_100_baq_component_transparency.sql"


@contextmanager
def disposable_database(prefix: str):
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("disposable PostgreSQL required")
    options = conninfo_to_dict(url)
    assert options.get("host") in ("localhost", "127.0.0.1")
    name = prefix + uuid4().hex
    with psycopg.connect(url, autocommit=True) as admin:
        version = admin.execute("SHOW server_version_num").fetchone()[0]
        assert int(version) // 10000 == 17
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        target = make_conninfo(url, dbname=name)
        try:
            yield target
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def migration_module():
    path = ROOT / "tools/db/migrate.py"
    spec = importlib.util.spec_from_file_location("m13100_migrate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def apply_before_m13_100(connection: psycopg.Connection) -> None:
    migrate = migration_module()
    connection.execute(migrate.MIGRATION_TABLE_SQL)
    for path in migrate.migration_files():
        if path == MIGRATION:
            break
        connection.execute(path.read_text(encoding="utf-8"))
        connection.execute(
            "INSERT INTO schema_migrations(version,checksum) VALUES (%s,%s)",
            (path.name, migrate.checksum(path)),
        )


def seed_fixture(connection: psycopg.Connection):
    suffix = uuid4().hex
    competition = connection.execute(
        """INSERT INTO competitions(canonical_name,competition_type)
           VALUES (%s,'DOMESTIC_LEAGUE') RETURNING id""",
        (f"BAQ League {suffix}",),
    ).fetchone()[0]
    season = connection.execute(
        """INSERT INTO competition_seasons(competition_id,season_label)
           VALUES (%s,'2026-27') RETURNING id""",
        (competition,),
    ).fetchone()[0]
    home = connection.execute(
        "INSERT INTO teams(canonical_name,team_class) VALUES (%s,'SENIOR_MEN') RETURNING id",
        (f"BAQ Home {suffix}",),
    ).fetchone()[0]
    away = connection.execute(
        "INSERT INTO teams(canonical_name,team_class) VALUES (%s,'SENIOR_MEN') RETURNING id",
        (f"BAQ Away {suffix}",),
    ).fetchone()[0]
    kickoff = datetime(2026, 10, 1, 18, tzinfo=UTC)
    fixture = connection.execute(
        """INSERT INTO fixtures(competition_season_id,home_team_id,away_team_id,kickoff_at)
           VALUES (%s,%s,%s,%s) RETURNING id""",
        (season, home, away, kickoff),
    ).fetchone()[0]
    return fixture, kickoff


def seed_run(connection: psycopg.Connection, as_of: datetime):
    run = DailyDecisionRun.create(
        report_date=as_of.date(),
        as_of=as_of,
        mode=RunMode.SHADOW,
        pool_mode=PoolMode.AUTOMATIC,
        s0_count=1,
        s1_retained_count=1,
        s2_candidate_count=0,
        candidate_count=1,
        actionable_count=0,
        primary_count=0,
        production_status="NON_PRODUCTION",
    )
    DecisionService(connection).persist_run(run)
    return run


def assessment(*, freshness=FreshnessState.FRESH, identity=True):
    return assess_baq(
        evidence_state=WilliamHillEvidenceState.CONFIRMED,
        freshness_state=freshness,
        completion_state=CompletionState.COMPLETE,
        identity_valid=identity,
        consistency_state=EvidenceQualityState.SINGLE_SOURCE,
        timestamp_integrity=True,
        overround_valid=True,
    )


def decision(fixture, kickoff, as_of, baq):
    return evaluate_candidate(
        CandidateEvidence(
            fixture_id=fixture,
            kickoff_at=kickoff,
            market=Market.MATCH_RESULT_1X2,
            outcome=Outcome.HOME,
            prediction_snapshot_id=None,
            market_intelligence_snapshot_id=None,
            model_probability=None,
            market_fair_probability=None,
            offered_odds=None,
            edge=None,
            expected_value=None,
            feq=None,
            baq=baq,
            prediction_stage=PredictionStage.EARLY,
            calibrated=False,
            production_champion_available=False,
        ),
        mode=RunMode.SHADOW,
        as_of=as_of,
    )


def test_legacy_migration_is_forward_only_repeatable_and_preserves_rows():
    with disposable_database("m13100_legacy_") as target:
        with psycopg.connect(target, autocommit=True) as connection:
            apply_before_m13_100(connection)
            fixture, _ = seed_fixture(connection)
            as_of = datetime(2026, 9, 20, 12, tzinfo=UTC)
            run = seed_run(connection, as_of)
            legacy_id = uuid4()
            connection.execute(
                """INSERT INTO decision_snapshots(
                       id,run_id,schema_version,fixture_id,market,outcome,
                       decision_policy_version,mode,stage,state,reason_codes,
                       robustness_tier,baq,correlation_group,decided_at,content_hash)
                   VALUES (%s,%s,'decision-snapshot-v1.0.0',%s,'MATCH_RESULT_1X2','HOME',
                           'decision-v1.0.0-provisional-research','SHADOW','S4','PASS_DATA',
                           '[]'::jsonb,'R0',75,'fixture:legacy',%s,%s)""",
                (legacy_id, run.id, fixture, as_of, uuid4().hex),
            )
            before = connection.execute(
                "SELECT id,baq,state,reason_codes FROM decision_snapshots WHERE id=%s", (legacy_id,)
            ).fetchone()
            connection.execute(MIGRATION.read_text(encoding="utf-8"))
            after = connection.execute(
                """SELECT id,baq,state,reason_codes,baq_component_status,baq_components
                   FROM decision_snapshots WHERE id=%s""",
                (legacy_id,),
            ).fetchone()
            assert after[:4] == before
            assert after[4:] == (None, None)
            connection.execute(
                "INSERT INTO schema_migrations(version,checksum) VALUES (%s,%s)",
                (MIGRATION.name, hashlib.sha256(MIGRATION.read_bytes()).hexdigest()),
            )
            migration_module().apply_migrations(target)
            assert "UPDATE " not in MIGRATION.read_text(encoding="utf-8").upper()


def test_component_persistence_reconciliation_replay_temporal_and_immutability():
    with disposable_database("m13100_evidence_") as target:
        migrate = migration_module()
        migrate.apply_migrations(target)
        migrate.apply_migrations(target)
        with psycopg.connect(target) as connection:
            fixture, kickoff = seed_fixture(connection)
            first_at = datetime(2026, 9, 20, 12, tzinfo=UTC)
            run = seed_run(connection, first_at)
            service = DecisionService(connection)
            first = decision(fixture, kickoff, first_at, assessment())
            service.persist_decision(run.id, first)
            service.persist_decision(run.id, first)
            connection.commit()

            row = connection.execute(
                """SELECT baq,baq_component_status,baq_policy_version,
                          baq_component_schema_version,baq_components,
                          baq_weighted_score,baq_reason_codes,baq_cap_reason_codes
                   FROM decision_snapshots WHERE id=%s""",
                (first.id,),
            ).fetchone()
            assert float(row[0]) == first.baq == 99
            assert row[1:4] == ("COMPONENT_AWARE", BAQ_POLICY_VERSION, BAQ_COMPONENT_SCHEMA_VERSION)
            assert set(row[4]) == set(BAQ_COMPONENT_KEYS)
            assert float(row[5]) == 99
            assert row[6:] == ([], [])
            assert connection.execute(
                "SELECT count(*) FROM decision_snapshots WHERE content_hash=%s",
                (first.content_hash,),
            ).fetchone() == (1,)

            capped_at = first_at + timedelta(minutes=1)
            capped_run = seed_run(connection, capped_at)
            capped = decision(
                fixture,
                kickoff,
                capped_at,
                assessment(freshness=FreshnessState.STALE),
            )
            service.persist_decision(capped_run.id, capped)
            connection.commit()
            assert capped.baq_weighted_score == 74
            assert capped.baq == 40
            assert [reason.value for reason in capped.baq_cap_reason_codes] == ["MARKET_STALE"]

            unavailable_id = uuid4()
            connection.execute(
                """INSERT INTO decision_snapshots(
                       id,run_id,schema_version,fixture_id,market,outcome,
                       decision_policy_version,mode,stage,state,reason_codes,
                       robustness_tier,baq,correlation_group,decided_at,content_hash,
                       baq_component_status,baq_policy_version,baq_component_schema_version,
                       baq_reason_codes,baq_cap_reason_codes,baq_unavailable_reason)
                   VALUES (%s,%s,'decision-snapshot-v1.1.0',%s,'MATCH_RESULT_1X2','DRAW',
                       'decision-v1.0.0-provisional-research','SHADOW','S4','PASS_MARKET',
                       '[\"MARKET_INCOMPLETE\"]'::jsonb,'R0',0,'fixture:unavailable',%s,%s,
                       'COMPONENTS_UNAVAILABLE_FOR_CANONICAL_REASON',%s,%s,
                       '[\"MARKET_INCOMPLETE\"]'::jsonb,'[]'::jsonb,'SOURCE_COMPONENTS_UNAVAILABLE')""",
                (
                    unavailable_id,
                    capped_run.id,
                    fixture,
                    capped_at,
                    uuid4().hex,
                    BAQ_POLICY_VERSION,
                    BAQ_COMPONENT_SCHEMA_VERSION,
                ),
            )
            assert connection.execute(
                """SELECT baq_component_status,baq_components,baq_unavailable_reason
                   FROM decision_snapshots WHERE id=%s""",
                (unavailable_id,),
            ).fetchone() == (
                "COMPONENTS_UNAVAILABLE_FOR_CANONICAL_REASON",
                None,
                "SOURCE_COMPONENTS_UNAVAILABLE",
            )
            connection.commit()

            original = connection.execute(
                "SELECT baq,baq_components FROM decision_snapshots WHERE id=%s", (first.id,)
            ).fetchone()
            assert original[0] == 99 and original[1] == first.baq_components
            with pytest.raises(errors.RaiseException):
                connection.execute(
                    "UPDATE decision_snapshots SET baq_components='{}'::jsonb WHERE id=%s",
                    (first.id,),
                )
            connection.rollback()

            with pytest.raises(DecisionError, match="canonical six"):
                service.persist_decision(
                    run.id,
                    replace(first, baq_components={**first.baq_components, "unknown": 1.0}),
                )
            with pytest.raises(DecisionError, match="aggregate"):
                service.persist_decision(run.id, replace(first, baq=98.0))

            with pytest.raises(errors.CheckViolation):
                connection.execute(
                    """INSERT INTO decision_snapshots(
                           id,run_id,schema_version,fixture_id,market,outcome,
                           decision_policy_version,mode,stage,state,reason_codes,
                           robustness_tier,baq,correlation_group,decided_at,content_hash,
                           baq_component_status,baq_policy_version,baq_component_schema_version,
                           baq_components,baq_weighted_score,baq_reason_codes,baq_cap_reason_codes)
                       VALUES (%s,%s,'decision-snapshot-v1.1.0',%s,'MATCH_RESULT_1X2','HOME',
                           'decision-v1.0.0-provisional-research','SHADOW','S4','PASS_DATA',
                           '[]'::jsonb,'R0',100,'fixture:malformed',%s,%s,
                           'COMPONENT_AWARE',%s,%s,%s,100,'[]'::jsonb,'[]'::jsonb)""",
                    (
                        uuid4(),
                        run.id,
                        fixture,
                        first_at,
                        uuid4().hex,
                        BAQ_POLICY_VERSION,
                        BAQ_COMPONENT_SCHEMA_VERSION,
                        Jsonb({**first.baq_components, "unknown": 1.0}),
                    ),
                )
            connection.rollback()

            with connection.transaction(force_rollback=True):
                rollback_at = capped_at + timedelta(minutes=1)
                rollback_run = seed_run(connection, rollback_at)
                rollback_decision = decision(
                    fixture, kickoff, rollback_at, assessment(identity=False)
                )
                service.persist_decision(rollback_run.id, rollback_decision)
                assert connection.execute(
                    "SELECT count(*) FROM decision_snapshots WHERE id=%s", (rollback_decision.id,)
                ).fetchone() == (1,)
            assert connection.execute(
                "SELECT count(*) FROM decision_snapshots WHERE decided_at=%s",
                (capped_at + timedelta(minutes=1),),
            ).fetchone() == (0,)

            checksum = connection.execute(
                "SELECT checksum FROM schema_migrations WHERE version=%s", (MIGRATION.name,)
            ).fetchone()
            assert checksum == (hashlib.sha256(MIGRATION.read_bytes()).hexdigest(),)
