"""Dense operational admission, same-run bulk decisions, and compact receipts."""

import re
import time
from datetime import UTC, datetime, timedelta

import pytest
from psycopg.types.json import Jsonb
from test_football_scheduler_database import market_connection as database_connection
from test_football_scheduler_database import match, seed

from elevenvector_quantitative import football_scheduler as scheduler
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.scheduler_budget import SchedulerCursor, start_budget

pytestmark = pytest.mark.database
s = scheduler
market_connection = database_connection


def dense_cohort(c, monkeypatch):
    fid, future, a = seed(c, monkeypatch, history_count=12)
    conf = dict(a.fitting_configuration)
    conf["diagnostic_padding"] = "x" * 98000
    from elevenvector_quantitative.registry import ModelArtifact, RegistryService

    args = a.identity_content()
    args.pop("artifact_schema_version")
    args.update(
        model_variant=a.model_variant,
        data_class=a.data_class,
        prediction_stage=a.prediction_stage,
        status=a.status,
        training_cutoff=a.training_cutoff,
        fitting_configuration=conf,
    )
    a = ModelArtifact.create(**args)
    RegistryService(c).register_model_artifact(a)
    monkeypatch.setattr(s, "B3_HASH", a.artifact_hash)
    prefix = future["homeTeam"]["id"].removesuffix("h")
    from elevenvector_quantitative.ingestion import HistoricalIngestionService

    for i in range(128):
        m = match(
            prefix, datetime.now(UTC) - timedelta(days=140 - i), number=1000 + i, state="Finished"
        )
        hid = persist_highlightly_fixture(c, m)
        svc = HistoricalIngestionService(c)
        svc.ingest_completed_result(
            fixture_id=hid,
            provider="highlightly",
            match=m,
            observed_at=datetime.now(UTC) - timedelta(minutes=1),
        )
        svc.ingest_completed_statistics(
            fixture_id=hid,
            provider="highlightly",
            provider_fixture_id=m["id"],
            statistics_payload=[
                {
                    "team": {"id": team},
                    "statistics": [
                        {"name": "Shots on target", "value": 5},
                        {"name": "Possession", "value": "52%"},
                        {"name": "Key passes", "value": 9},
                    ],
                }
                for team in (m["homeTeam"]["id"], m["awayTeam"]["id"])
            ],
            observed_at=datetime.now(UTC) - timedelta(minutes=1),
        )
    for i in range(21, 200):
        persist_highlightly_fixture(
            c,
            match(prefix, datetime.fromisoformat(future["date"]) + timedelta(minutes=i), number=i),
        )
    for i in range(200, 330):
        persist_highlightly_fixture(
            c, match(prefix, datetime.now(UTC) + timedelta(hours=60, minutes=i), number=i)
        )
    return fid, future


class LegacyProjectionCursor(SchedulerCursor):
    def _execute_budgeted(self, query, params=None, **kwargs):
        if isinstance(query, str) and "AS evidence_rows" in query:
            # Frozen pre-repair wire projection, with identical CTE/policy/evidence.
            query = re.sub(
                r"SELECT coalesce\(jsonb_agg.*?AS evidence_rows\s+FROM "
                r"\((SELECT .*?)\) bounded LIMIT 1",
                r"\1",
                query,
                flags=re.S,
            )
        return super()._execute_budgeted(query, params, **kwargs)


@pytest.mark.parametrize("legacy", [True, False])
def test_dense_zero_admission_and_repair(market_connection, monkeypatch, legacy):
    c = market_connection
    target, _ = dense_cohort(c, monkeypatch)
    if legacy:
        c.cursor_factory = LegacyProjectionCursor
    start_budget(c, time.monotonic() + 45)
    c.football_budget["bytes"] = 90_000  # Observed decision/authority traffic.
    result = scheduler.materialize(c, datetime.now(UTC), "a" * 40, time.monotonic() + 43)
    receipt = c.football_feature_receipt
    if legacy:
        assert result == []
        assert receipt["executed"] == 0
        assert "APPLICATION_BUDGET_CONTINUATION" in receipt["defer_reasons"]
    else:
        assert len(result) >= 4
        assert receipt["first_feature_services"] == len(result)
        assert receipt["shadow_inserts"] == len(result)
        assert receipt["prospective_inserts"] == len(result)
    assert c.football_budget["bytes"] <= 750_000
    print(
        {
            "case": "dense_legacy" if legacy else "dense_repaired",
            "receipt": receipt,
            "bytes": c.football_budget["bytes"],
        }
    )


def test_dense_eight_services(market_connection, monkeypatch):
    c = market_connection
    dense_cohort(c, monkeypatch)
    start_budget(c, time.monotonic() + 45)
    result = scheduler.materialize(c, datetime.now(UTC), "a" * 40, time.monotonic() + 43)
    assert len(result) == 8
    assert c.football_feature_receipt["first_feature_services"] == 8
    assert c.football_budget["bytes"] <= 750_000
    print({"case": "dense_eight", "bytes": c.football_budget["bytes"]})


def test_dense_same_run_decisions_and_closed_inventory(market_connection, monkeypatch):
    from uuid import uuid4

    from elevenvector_quantitative.universe_population import current_registry_version
    from elevenvector_quantitative.weekly_bulletin import football_week

    c = market_connection
    dense_cohort(c, monkeypatch)
    now = datetime.now(UTC)
    begin, end = football_week(now)
    c.execute(
        "INSERT INTO weekly_fixture_bulletins(week_start,week_end,registry_version,"
        "provider_date,chunk,chunk_a_complete,chunk_b_complete,status,partitions_completed) "
        "VALUES (%s,%s,%s,%s,'B',true,true,'COMPLETE',8)",
        (begin.date(), end.date(), current_registry_version(c), begin.date()),
    )
    c.execute(
        "INSERT INTO football_scheduler_runs(id,trigger_source,code_commit,policy_version,"
        "state,phase,detail) VALUES (%s,'QSTASH_SCHEDULE_CLAIMED',%s,%s,'PARTIAL','features',%s)",
        (
            uuid4(),
            "a" * 40,
            scheduler.POLICY_VERSION,
            Jsonb({"continuation": {"phases": ["decision", "features"]}}),
        ),
    )

    class NoProvider:
        def send(self, request):
            raise AssertionError("closed inventory replay must not acquire provider data")

    result = scheduler.run_football_scheduler(
        c, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40}, transport=NoProvider()
    )
    assert result["state"] != "FAILED", result
    assert result["phases"]["decision"]["fixtures_attempted"] == 16
    assert result["phases"]["decision"]["snapshots_inserted"] == 48
    assert result["feature_service"]["first_feature_services"] >= 4
    assert result["provider_calls"] == []
    assert result["application_bytes"] <= 750_000
    assert (
        c.execute("SELECT status FROM weekly_fixture_bulletins LIMIT 1").fetchone()[0] == "COMPLETE"
    )
    print(
        {
            "case": "same_run",
            "first": result["feature_service"]["first_feature_services"],
            "decisions": 16,
            "inserts": 48,
            "bytes": result["application_bytes"],
        }
    )


def test_mixed_selector_counts_and_first_attempt_priority(market_connection, monkeypatch):
    c = market_connection
    dense_cohort(c, monkeypatch)
    now = datetime.now(UTC)
    candidates = c.execute(
        "SELECT id,kickoff_at FROM fixtures WHERE fixture_status='SCHEDULED' "
        "AND kickoff_at<=%s ORDER BY kickoff_at,id LIMIT 180",
        (now + timedelta(hours=48),),
    ).fetchall()
    for index, (fixture, kickoff) in enumerate(candidates[:30]):
        # Twenty known immutable contexts; ten legitimate now-due history retries.
        c.execute(
            "INSERT INTO football_materialization_attempts"
            "(fixture_id,kickoff_at,artifact_hash,retry_after,state) VALUES (%s,%s,%s,%s,%s)",
            (
                fixture,
                kickoff,
                scheduler.B3_HASH,
                kickoff if index < 20 else now - timedelta(minutes=1),
                "ARTIFACT_OR_FEATURE_INCOMPATIBLE"
                if index < 20
                else "EVIDENCE_COMPONENT_RESULT_BOUND",
            ),
        )
    counts = scheduler.feature_selection_counts(c, now)
    assert counts["window_eligible"] == counts["policy_eligible"] == 180
    assert counts["serviceable_first_service"] == 150
    assert counts["retry_candidates"] == 10
    assert counts["rejected_retry_policy"] == 20
    assert counts["immutable_incompatible_skips"] == 20
    assert 180 == 150 + 10 + 20
    # Unattempted service precedes the ten earlier but already-attempted retries.
    assert scheduler.due_fixtures(c, now)[0][0] == candidates[30][0]


def test_serviceable_zero_selection_is_explicit(market_connection, monkeypatch):
    c = market_connection
    seed(c, monkeypatch)
    monkeypatch.setattr(scheduler, "due_fixtures", lambda *args: [])
    result = scheduler.materialize(c, datetime.now(UTC), "a" * 40, time.monotonic() + 43)
    assert result == []
    assert c.football_feature_receipt["serviceable_first_service"] > 0
    assert c.football_feature_receipt["status"] == "FEATURE_SERVICE_NO_PROGRESS"
    from test_scheduler_runtime_admission_database import seed_continuation

    seed_continuation(c, ["features"])
    # The live queue also reconsiders discovery; isolate this feature receipt test.
    monkeypatch.setattr(scheduler, "discover", lambda *args, **kwargs: {"pages": 0})
    run = scheduler.run_football_scheduler(c, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40})
    assert run["state"] == "PARTIAL", str(run)
    assert run["result"] == "FEATURE_SERVICE_NO_PROGRESS"
    persisted = c.execute(
        "SELECT detail->>'result' FROM football_scheduler_runs WHERE id=%s LIMIT 1",
        (run["run_id"],),
    ).fetchone()[0]
    assert persisted == "FEATURE_SERVICE_NO_PROGRESS"


def test_dense_projection_preserves_canonical_features(market_connection, monkeypatch):
    from elevenvector_quantitative.features import FeatureEngine
    from elevenvector_quantitative.operational_features import operational_engine

    c = market_connection
    fixture, _ = dense_cohort(c, monkeypatch)
    cutoff = datetime.now(UTC)
    canonical = FeatureEngine(c).build_snapshot(fixture_id=fixture, prediction_timestamp=cutoff)
    bounded = operational_engine(c).build_snapshot(fixture_id=fixture, prediction_timestamp=cutoff)
    assert canonical.features == bounded.features
    assert canonical.data_class == bounded.data_class
    assert canonical.feq_inputs == bounded.feq_inputs
    assert canonical.missingness_metadata == bounded.missingness_metadata


def test_capacity_fitting_dense_deadline_replay(market_connection, monkeypatch):
    c = market_connection
    dense_cohort(c, monkeypatch)
    begin = datetime.now(UTC)
    targets = c.execute(
        "SELECT id FROM fixtures WHERE fixture_status='SCHEDULED' ORDER BY kickoff_at,id LIMIT 100"
    ).fetchall()
    ids = [r[0] for r in targets]
    c.execute(
        "UPDATE fixtures SET kickoff_at=%s WHERE fixture_status='SCHEDULED'",
        (begin + timedelta(hours=100),),
    )
    c.execute(
        "UPDATE fixtures SET kickoff_at=%s WHERE id=ANY(%s)", (begin + timedelta(hours=48), ids)
    )
    original = scheduler.due_fixtures
    monkeypatch.setattr(scheduler, "due_fixtures", lambda c, now: original(c, now)[:4])
    serviced = set()
    for hour in range(25):
        now = begin + timedelta(hours=hour)
        start_budget(c, time.monotonic() + 45)
        results = scheduler.materialize(c, now, "a" * 40, time.monotonic() + 43)
        assert len(results) == 4
        assert c.football_budget["bytes"] <= 750_000
        serviced.update(r["fixture_id"] for r in results)
    assert serviced == {str(i) for i in ids}
    assert (
        c.execute(
            "SELECT count(*) FROM football_materialization_attempts "
            "WHERE fixture_id=ANY(%s) AND attempted_at<kickoff_at LIMIT 1",
            (ids,),
        ).fetchone()[0]
        == 100
    )
    print(
        {
            "case": "dense_deadlines",
            "fixtures": 100,
            "first_services_per_hour": 4,
            "scheduler_caused_deadline_misses": 0,
            "maximum_eligible_wait_hours": 24,
        }
    )


def test_window_stage_and_changed_context_are_separate(market_connection, monkeypatch):
    c = market_connection
    fixture, _, _ = seed(c, monkeypatch)
    now = datetime.now(UTC)
    near = now + timedelta(minutes=5)
    c.execute("UPDATE fixtures SET kickoff_at=%s WHERE id=%s", (near, fixture))
    counts = scheduler.feature_selection_counts(c, now)
    assert counts["window_eligible"] == 1
    assert counts["policy_eligible"] == 0
    assert counts["rejected_stage"] == 1
    assert scheduler.due_fixtures(c, now) == []
    kickoff = now + timedelta(hours=12)
    c.execute("UPDATE fixtures SET kickoff_at=%s WHERE id=%s", (kickoff, fixture))
    c.execute(
        "INSERT INTO football_materialization_attempts"
        "(fixture_id,kickoff_at,artifact_hash,retry_after,state) VALUES (%s,%s,%s,%s,%s)",
        (fixture, kickoff, scheduler.B3_HASH, kickoff, "ARTIFACT_OR_FEATURE_INCOMPATIBLE"),
    )
    assert scheduler.due_fixtures(c, now) == []
    # Both contexts invalidate the immutable suppression without policy expansion.
    current_hash = scheduler.B3_HASH
    monkeypatch.setattr(scheduler, "B3_HASH", "b" * 64)
    assert scheduler.due_fixtures(c, now)[0][0] == fixture
    monkeypatch.setattr(scheduler, "B3_HASH", current_hash)
    c.execute(
        "UPDATE fixtures SET kickoff_at=%s WHERE id=%s", (kickoff + timedelta(hours=1), fixture)
    )
    assert scheduler.due_fixtures(c, now)[0][0] == fixture


def test_immutable_insert_counts_exclude_identical_retry(market_connection, monkeypatch):
    from elevenvector_quantitative.registry import CompatibilityError

    c = market_connection
    fixture, _, _ = seed(c, monkeypatch)
    now = datetime.now(UTC)

    def incompatible(*args, **kwargs):
        raise CompatibilityError("data class is incompatible with model artifact")

    monkeypatch.setattr(scheduler, "infer_with_artifact", incompatible)
    scheduler.materialize(c, now, "a" * 40, time.monotonic() + 43)
    assert c.football_feature_receipt["inserted"] == 1
    assert c.football_feature_receipt["first_feature_services"] == 1
    c.execute(
        "UPDATE football_materialization_attempts SET retry_after=%s WHERE fixture_id=%s",
        (now, fixture),
    )
    scheduler.materialize(c, now, "a" * 40, time.monotonic() + 43)
    assert c.football_feature_receipt["executed"] == 1
    assert c.football_feature_receipt["inserted"] == 0
    assert c.football_feature_receipt["first_feature_services"] == 0
    assert c.football_feature_receipt["prospective_inserts"] == 0
