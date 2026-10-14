"""Real disposable PostgreSQL, committed resume and representative weekend transfers."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from test_football_scheduler_database import bind, match
from test_registry_database import model_artifact

from elevenvector_quantitative import football_scheduler as scheduler
from elevenvector_quantitative.acquisition import TransportResponse
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.competition_universe import sync_registry
from elevenvector_quantitative.ingestion import HistoricalIngestionService
from elevenvector_quantitative.operational_features import operational_engine
from elevenvector_quantitative.registry import ArtifactStatus, ModelArtifact, RegistryService
from elevenvector_quantitative.scheduler_budget import SchedulerCursor, SchedulerYield, start_budget

pytestmark = pytest.mark.database


@pytest.fixture()
def database():
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("disposable PostgreSQL required")
    options = conninfo_to_dict(url)
    assert options.get("host") in ("localhost", "127.0.0.1")
    name = "m1351f_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        target = make_conninfo(url, dbname=name)
        try:
            with psycopg.connect(target, autocommit=True) as c:
                for path in sorted(
                    (Path(__file__).resolve().parents[2] / "db/migrations").glob("*.sql")
                ):
                    c.execute(path.read_text())
                sync_registry(c)
            yield target
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def weekend(c, monkeypatch, count=24, unsupported_pair=False):
    now = datetime.now(UTC)
    prefix = uuid4().hex
    teams = [prefix + str(i) for i in range(32)]
    for i in range(320):
        payload = match(
            prefix,
            now - timedelta(days=45) + timedelta(hours=i),
            number=i,
            state="Finished",
            home=teams[i % 32],
            away=teams[(i + 1) % 32],
        )
        fid = persist_highlightly_fixture(c, payload)
        HistoricalIngestionService(c).ingest_completed_result(
            fixture_id=fid,
            provider="highlightly",
            match=payload,
            observed_at=now - timedelta(hours=1),
        )
    targets = []
    payloads = []
    for i in range(count):
        payload = match(
            prefix,
            now + timedelta(hours=2, minutes=i),
            number=400 + i,
            home=teams[i % 32],
            away=teams[(i + 1) % 32],
        )
        targets.append(persist_highlightly_fixture(c, payload))
        payloads.append(payload)
    bind(c, targets[0])
    comp, home, away = c.execute(
        "SELECT s.competition_id,f.home_team_id,f.away_team_id FROM fixtures f "
        "JOIN competition_seasons s ON s.id=f.competition_season_id WHERE f.id=%s LIMIT 1",
        (targets[0],),
    ).fetchone()
    artifact = model_artifact(
        comp,
        home,
        away,
        status=ArtifactStatus.SHADOW_ELIGIBLE,
        report_id=prefix,
        fingerprint=prefix,
    )
    canonical_teams = c.execute("SELECT id FROM teams ORDER BY id LIMIT 33").fetchall()
    fitted = {
        **artifact.fitted_parameters,
        "attack": {str(r[0]): 0.0 for r in canonical_teams},
        "defence": {str(r[0]): 0.0 for r in canonical_teams},
    }
    if unsupported_pair:
        unsupported = c.execute(
            "SELECT home_team_id FROM fixtures WHERE id=%s LIMIT 1", (targets[3],)
        ).fetchone()[0]
        fitted["attack"].pop(str(unsupported))
        fitted["defence"].pop(str(unsupported))
    # Frozen synthetic parameters, no fitting or production model work.
    artifact = ModelArtifact.create(
        **{
            key: getattr(artifact, key)
            for key in (
                "model_variant",
                "training_cutoff",
                "training_data_fingerprint",
                "feature_schema_version",
                "data_contract_version",
                "data_class",
                "prediction_stage",
                "fitting_configuration",
                "hyperparameters",
                "source_evaluation_report_id",
                "source_evaluation_report_hash",
                "code_commit",
                "status",
            )
        },
        fitted_parameters=fitted,
    )
    RegistryService(c).register_model_artifact(artifact)
    monkeypatch.setattr(scheduler, "B3_HASH", artifact.artifact_hash)
    return now, targets, payloads


def test_cursor_counts_execute_once_even_without_fetch_and_reserves_large_read(database):
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        c.execute("CREATE TABLE payload_test(id int PRIMARY KEY, body text)")
        c.execute("INSERT INTO payload_test VALUES (1,%s)", ("x" * 400_000,))
        start_budget(c, float("inf"))
        cur = c.execute("SELECT id FROM payload_test LIMIT 1")
        before = c.football_budget["bytes"]
        assert cur.fetchone() == (1,)
        assert cur.fetchone() is None
        assert c.football_budget["bytes"] == before
        with pytest.raises(SchedulerYield):
            c.execute("SELECT body FROM payload_test LIMIT 1")
        assert c.football_budget["bytes"] < 10_000  # two-scalar probe, payload never downloaded
        del c.football_budget


def test_same_cutoff_component_reuse_reduces_real_transfer_and_preserves_math(
    database, monkeypatch
):
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        now, targets, _ = weekend(c, monkeypatch)
        # Faithful old pattern: one full closed-component read per fixture.
        # Measure all rows using the SAME repaired meter on both paths; do not
        # confuse reduced JSON dict overhead with eliminated DB payload transfer.
        before_bytes = 0
        old_features = []
        for target in targets[:8]:
            start_budget(c, float("inf"))
            snapshot = operational_engine(c).build_snapshot(
                fixture_id=target, prediction_timestamp=now
            )
            old_features.append(snapshot)
            before_bytes += c.football_budget["bytes"]
        engine = operational_engine(c)
        start_budget(c, float("inf"))
        for target, old in zip(targets[:8], old_features):
            new = engine.build_snapshot(fixture_id=target, prediction_timestamp=now)
            assert new == old
        after_bytes = c.football_budget["bytes"]
        assert before_bytes > 750_000
        assert after_bytes < 600_000
        assert after_bytes < before_bytes / 2
        print(
            json.dumps(
                {
                    "comparison": "same_meter_eight_fixture_inputs",
                    "results": 320,
                    "teams": 32,
                    "due": 24,
                    "before": before_bytes,
                    "after": after_bytes,
                    "reduction_percent": 100 * (before_bytes - after_bytes) / before_bytes,
                }
            )
        )
        del c.football_budget


@pytest.mark.parametrize("resume_phase", ["legacy", "m1351f"])
def test_weekend_committed_continuation_resumes_without_duplicate_materialization(
    database, monkeypatch, resume_phase
):
    with psycopg.connect(database, autocommit=True) as c:
        now, targets, payloads = weekend(c, monkeypatch, unsupported_pair=True)
        import time

        due = scheduler.due_fixtures
        with monkeypatch.context() as scoped:
            scoped.setattr(scheduler, "due_fixtures", lambda conn, at: due(conn, at)[:4])
            initial = scheduler.materialize(c, now, "a" * 40, time.monotonic() + 30)
        assert len(initial) == 4 and sum(bool(r["prediction_id"]) for r in initial) == 2
        original_hashes = c.execute(
            "SELECT id,content_hash FROM feature_snapshots "
            "WHERE fixture_id=ANY(%s) ORDER BY id LIMIT 5",
            (targets,),
        ).fetchall()
        original_predictions = c.execute(
            "SELECT id,content_hash FROM prediction_snapshots "
            "WHERE fixture_id=ANY(%s) ORDER BY id LIMIT 3",
            (targets,),
        ).fetchall()
        c.execute(
            "INSERT INTO football_materialization_attempts"
            "(fixture_id,kickoff_at,artifact_hash,retry_after,state) "
            "SELECT id,kickoff_at,%s,%s,'EVIDENCE_READ_BUDGET_EXCEEDED' "
            "FROM fixtures WHERE id=%s LIMIT 1",
            (scheduler.B3_HASH, now + timedelta(hours=6), targets[4]),
        )
        stale = match("stale-" + uuid4().hex, now - timedelta(days=1))
        stale_id = persist_highlightly_fixture(c, stale)
        stale["state"] = {"description": "Finished", "score": {"current": "1 - 0"}}
        version = c.execute(
            "SELECT registry_version FROM canonical_country_registry "
            "ORDER BY created_at DESC LIMIT 1"
        ).fetchone()[0]
        c.execute(
            "INSERT INTO fixture_discovery_checkpoints(provider,registry_version,discovery_date,"
            "operation_mode,next_offset,total_count,state) "
            "VALUES ('highlightly',%s,%s,'BOOTSTRAP',300,678,'PARTIAL_RESUMABLE')",
            (version, now.date()),
        )
        # Existing production E receipt shape: lifecycle gets first priority.
        c.execute(
            "INSERT INTO football_scheduler_runs(id,trigger_source,code_commit,policy_version,"
            "state,phase,detail) VALUES (%s,'MANUAL_CANONICAL',%s,'football-scheduler-v1.0.0',"
            "'FAILED','features','{}')",
            (uuid4(), "a" * 40),
        )
        if resume_phase == "m1351f":
            # Current F state resumes features, preserving completed lifecycle work.
            c.execute(
                "UPDATE football_scheduler_runs SET state='PARTIAL',detail="
                '\'{"continuation":{"phases":["features","near","far"]}}\'::jsonb'
            )
    from urllib.parse import parse_qs, urlsplit

    class WeekendTransport:
        def __init__(self):
            self.calls = []

        def send(self, request):
            query = parse_qs(urlsplit(request.url).query)
            day, offset = query["date"][0], int(query["offset"][0])
            self.calls.append((day, offset))
            # Provider dates remain physical partitions of one weekly job.
            rows = [row for row in payloads[:14] + [stale] if row["date"][:10] == day]
            outside = (
                [
                    {
                        **payloads[0],
                        "id": f"outside-{day}-{i}",
                        "date": f"{day}T12:00:00Z",
                        "league": {"id": "outside", "name": "Untracked", "season": 2026},
                    }
                    for i in range(86)
                ]
                if day == str(now.date())
                else []
            )
            rows += outside
            payload = {
                "data": rows[offset : offset + 100],
                "pagination": {"totalCount": len(rows), "offset": offset, "limit": 100},
            }
            return TransportResponse(200, {}, json.dumps(payload).encode())

    transport = WeekendTransport()
    from elevenvector_quantitative.features import CutoffSafeEvidenceStore

    def forbidden_full_history(*args, **kwargs):
        raise AssertionError("FULL_HISTORY_READ_REGRESSION")

    monkeypatch.setattr(CutoffSafeEvidenceStore, "completed_matches", forbidden_full_history)
    runs = []
    for _ in range(12):
        # A fresh connection proves COMMIT visibility and no in-memory cursor dependency.
        with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
            result = scheduler.run_football_scheduler(
                c,
                {"ELEVENVECTOR_CODE_COMMIT": "a" * 40, "HIGHLIGHTLY_API_KEY": "test"},
                transport=transport,
            )
            runs.append(result)
            assert result["state"] != "FAILED", result
            assert result["application_bytes"] <= 750_000
            ledger_total = sum(
                v["request_bytes"] + v["response_bytes"]
                for v in c.football_last_budget["trace"].values()
            )
            assert ledger_total == result["application_bytes"]
            saved = c.execute(
                "SELECT detail FROM football_scheduler_runs WHERE id=%s LIMIT 1",
                (result["run_id"],),
            ).fetchone()[0]
            assert saved["application_bytes"] == result["application_bytes"]
            assert saved["continuation"] == result["continuation"]
            counts = c.execute(
                "SELECT count(*),count(DISTINCT fixture_id) FROM feature_snapshots "
                "WHERE fixture_id=ANY(%s) LIMIT 1",
                (targets,),
            ).fetchone()
            if (
                counts == (len(targets), len(targets))
                and result["state"] == "COMPLETE"
                and {p for r in runs for p in r["phases"]}
                == {
                    "debt",
                    "near",
                    "far",
                    "features",
                    "market",
                    "decision",
                    "lifecycle",
                    "statistics",
                }
            ):
                break
    assert counts == (len(targets), len(targets))
    assert any(r.get("result") == "PARTIAL_FORWARD_PROGRESS" for r in runs)
    assert any(r.get("resumed_from") for r in runs[1:])
    assert {p for r in runs for p in r["phases"]} == {
        "debt",
        "near",
        "far",
        "features",
        "market",
        "decision",
        "lifecycle",
        "statistics",
    }
    from elevenvector_quantitative.weekly_bulletin import football_week, provider_dates

    weekly_first = str(provider_dates(*football_week(now))[0])
    expected_first = (stale["date"][:10], 0) if resume_phase == "legacy" else (weekly_first, 0)
    assert transport.calls[0] == expected_first
    assert (str(now.date()), 0) in transport.calls
    # Existing sliding-date offset 300 cannot skip the new weekly inventory.
    assert not any(offset >= 300 for _, offset in transport.calls)
    assert all(len(r["provider_calls"]) <= 4 for r in runs)
    with psycopg.connect(database) as c:
        assert (
            c.execute(
                "SELECT count(*) FROM fixture_current_results WHERE fixture_id=%s LIMIT 1",
                (stale_id,),
            ).fetchone()[0]
            == 1
        )
        for table in ("prediction_snapshots", "prospective_observations"):
            total, unique = c.execute(
                sql.SQL(
                    "SELECT count(*),count(DISTINCT fixture_id) FROM {} "
                    "WHERE fixture_id=ANY(%s) LIMIT 1"
                ).format(sql.Identifier(table)),
                (targets,),
            ).fetchone()
            assert total == unique == len(targets) - 2
        assert (
            c.execute(
                "SELECT id,content_hash FROM feature_snapshots WHERE id=ANY(%s) "
                "ORDER BY id LIMIT 5",
                ([r[0] for r in original_hashes],),
            ).fetchall()
            == original_hashes
        )
        assert (
            c.execute(
                "SELECT id,content_hash FROM prediction_snapshots WHERE id=ANY(%s) "
                "ORDER BY id LIMIT 3",
                ([r[0] for r in original_predictions],),
            ).fetchall()
            == original_predictions
        )
    print(
        json.dumps(
            {
                "resume_phase": resume_phase,
                "first_run_categories": runs[0]["transfer_by_category"],
                "first_run_phases": runs[0]["transfer_by_phase"],
                "first_run_finalization": runs[0]["finalization_bytes"],
                "weekend_runs": [
                    {
                        "state": r["state"],
                        "bytes": r["application_bytes"],
                        "continuation": r["continuation"],
                    }
                    for r in runs
                ],
            }
        )
    )


def test_oversized_write_refused_before_mutation_and_scalar_payload_not_downloaded(database):
    from psycopg.types.json import Jsonb

    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        c.execute("CREATE TABLE budget_write_test(body jsonb)")
        start_budget(c, float("inf"))
        with pytest.raises(SchedulerYield):
            c.execute(
                "INSERT INTO budget_write_test VALUES (%s)", (Jsonb({"body": "x" * 750_000}),)
            )
        with pytest.raises(SchedulerYield):
            c.execute("SELECT repeat('x',750000) AS body LIMIT 1")
        assert c.football_budget["bytes"] < 1000
        del c.football_budget
        assert c.execute("SELECT count(*) FROM budget_write_test LIMIT 1").fetchone()[0] == 0


def test_component_cache_is_cutoff_and_identity_scoped(database, monkeypatch):
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        now, targets, _ = weekend(c, monkeypatch, count=2)
        engine = operational_engine(c)
        start_budget(c, float("inf"))
        first = engine.build_snapshot(fixture_id=targets[0], prediction_timestamp=now)
        engine.build_snapshot(fixture_id=targets[1], prediction_timestamp=now)
        assert c.football_budget["local_cache_hits"] == 1
        engine.build_snapshot(
            fixture_id=targets[0], prediction_timestamp=now + timedelta(seconds=1)
        )
        assert c.football_budget["local_cache_hits"] == 1
        unknown = persist_highlightly_fixture(c, match(uuid4().hex, now + timedelta(hours=2)))
        # A target outside the cached identity component requires a real read;
        # the remaining budget now refuses it rather than returning cached history.
        with pytest.raises(SchedulerYield):
            engine.build_snapshot(fixture_id=unknown, prediction_timestamp=now)
        assert first.fixture_id == targets[0]
        assert c.football_budget["local_cache_hits"] == 1
        del c.football_budget


def test_nested_phase_lock_release_uses_counted_finalization_reserve(database):
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        c.execute("SELECT pg_advisory_lock(135151) LIMIT 1")
        start_budget(c, float("inf"))
        c.football_budget["bytes"] = 717_900
        assert c.execute("SELECT pg_advisory_unlock(135151) LIMIT 1").fetchone()[0]
        assert 717_900 < c.football_budget["bytes"] < 750_000
        assert not c.football_budget["audit"]
        del c.football_budget


def test_deferral_before_any_work_does_not_claim_forward_progress(database, monkeypatch):
    def defer(*args, **kwargs):
        raise SchedulerYield("APPLICATION_BUDGET_CONTINUATION")

    monkeypatch.setattr(scheduler, "discover", defer)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as c:
        result = scheduler.run_football_scheduler(c, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40})
        assert result["state"] == "PARTIAL"
        assert result["result"] == "PARTIAL_BUDGET_DEFERRED"
        assert result["continuation"]["phases"] == [
            "debt",
            "near",
            "features",
            "market",
            "decision",
            "lifecycle",
            "statistics",
            "far",
        ]
        assert result["provider_calls"] == []
