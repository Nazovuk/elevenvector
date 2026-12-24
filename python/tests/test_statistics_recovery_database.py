"""Exact genuine, private durable retained evidence on isolated disposable PG17 schemas."""

import json
import os
import time
import tracemalloc
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import errors, sql
from psycopg.types.json import Jsonb

from elevenvector_quantitative import statistics_recovery as recovery
from elevenvector_quantitative.ingestion import HistoricalIngestionService
from elevenvector_quantitative.operational_features import operational_engine

pytestmark = pytest.mark.database
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def recovered_database():
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    export = Path(
        os.environ.get(
            "ELEVENVECTOR_RECOVERY_REPLAY_PATH",
            ROOT / "data/test-evidence/m14-6/retained-replay.json",
        )
    )
    if not url:
        pytest.skip("disposable PG17 required")
    if not export.is_file():
        raise ValueError("M14_6_PRIVATE_REPLAY_CAPTURE_REQUIRED")
    if export.is_symlink() or export.stat().st_mode & 0o077:
        raise ValueError("M14_6_PRIVATE_REPLAY_CAPTURE_PERMISSIONS")
    assert "127.0.0.1" in url
    schema = "recovery_" + uuid4().hex
    rows = json.loads(Path(export).read_text())
    assert len(rows) == 7 and all(r["kind"] == "TERMINAL" for r in rows)
    units = recovery.canonical_units()
    assert len(rows) == 7 and {r["fixture_id"] for r in rows} == set(units)
    for row in rows:
        unit = units[row["fixture_id"]]
        body = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
        assert recovery.response_hash(body) == unit["response_hash"]
        assert row["retained_hash"] == unit["response_hash"]
        assert row["retained_request"] == unit["request_fingerprint"]
        assert row["original_attempt_id"] == next(
            f["original_attempt_id"]
            for f in json.loads(
                (ROOT / "docs/audits/M14_6_RECOVERY_EXECUTION_MANIFEST.json").read_text()
            )["fixtures"]
            if f["fixture_id"] == row["fixture_id"]
        )
        if "result_context" not in row:
            raise ValueError("M14_6_GENUINE_RESULT_CONTEXT_REQUIRED")
    with psycopg.connect(url, autocommit=True) as c:
        c.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        c.execute(sql.SQL("SET search_path TO {},public").format(sql.Identifier(schema)))
        try:
            with c.transaction():
                for path in sorted((ROOT / "db/migrations").glob("[0-9]*.sql")):
                    c.execute(path.read_text())
            for row in rows:
                seed(c, row)
            yield c, rows, schema
        finally:
            c.execute("SET search_path TO public")
            c.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def seed(c, r):
    cid, season = uuid4(), uuid4()
    c.execute(
        "INSERT INTO competitions(id,canonical_name,competition_type) "
        "VALUES(%s,%s,'DOMESTIC_LEAGUE')",
        (cid, r["competition"]),
    )
    c.execute(
        "INSERT INTO competition_seasons(id,competition_id,season_label) VALUES(%s,%s,'2026-27')",
        (season, cid),
    )
    for key, name in (("home_team_id", "home"), ("away_team_id", "away")):
        c.execute(
            "INSERT INTO teams(id,canonical_name,team_class) VALUES(%s,%s,'SENIOR_MEN')",
            (r[key], r[name]),
        )
    c.execute(
        "INSERT INTO fixtures(id,competition_season_id,home_team_id,away_team_id,"
        "kickoff_at,fixture_status) VALUES(%s,%s,%s,%s,%s,'COMPLETED')",
        (r["fixture_id"], season, r["home_team_id"], r["away_team_id"], r["kickoff_at"]),
    )
    unit = recovery.canonical_units()[r["fixture_id"]]
    for team in unit["expected_team_ids"]:
        c.execute(
            "INSERT INTO provider_entity_mappings(provider,entity_type,provider_entity_id,"
            "team_id,mapping_state,confidence,mapping_version) "
            "VALUES('highlightly','TEAM',%s,%s,'VERIFIED',1,'disposable')",
            (team["provider_team_id"], team["team_id"]),
        )
    c.execute(
        "INSERT INTO provider_entity_mappings(provider,entity_type,provider_entity_id,"
        "fixture_id,mapping_state,confidence,mapping_version) "
        "VALUES('highlightly','FIXTURE',%s,%s,'VERIFIED',1,'disposable')",
        (unit["provider_match_id"], r["fixture_id"]),
    )
    c.execute(
        "INSERT INTO process_statistics_work(fixture_id,state,attempts,reason) "
        "VALUES(%s,'TERMINAL',1,'INVALID_SCHEMA')",
        (r["fixture_id"],),
    )
    detail = (
        json.loads(r["original_detail"])
        if isinstance(r["original_detail"], str)
        else r["original_detail"]
    )
    c.execute(
        "INSERT INTO process_statistics_attempts(id,fixture_id,attempt_number,"
        "provider_match_id,started_at,finished_at,request_identity,http_status,state,detail) "
        "VALUES(%s,%s,1,%s,%s,%s,%s,200,'INVALID_SCHEMA',%s)",
        (
            r["original_attempt_id"],
            r["fixture_id"],
            unit["provider_match_id"],
            r["started_at"],
            r["finished_at"],
            unit["request_fingerprint"],
            Jsonb(detail),
        ),
    )
    body = json.loads(r["payload"]) if isinstance(r["payload"], str) else r["payload"]
    c.execute(
        "INSERT INTO provider_response_versions(request_fingerprint,response_hash,provider,"
        "operation,payload,observed_at,expires_at,status,schema_version,fingerprint_version,"
        "retention_state) VALUES(%s,%s,'highlightly','statistics',%s,%s,%s,'SUCCESS_DATA',"
        "'acquisition-envelope-v1.2.0','v1','LOCAL_EPHEMERAL')",
        (
            unit["request_fingerprint"],
            unit["response_hash"],
            Jsonb(body),
            r["retained_at"],
            datetime.now(UTC) + timedelta(days=1),
        ),
    )

    context = r["result_context"]
    c.execute(
        "INSERT INTO fixture_results(fixture_id,home_score,away_score,result_finality,provider,"
        "provider_fixture_id,observed_at,normalizer_version,content_hash) "
        "VALUES(%s,%s,%s,'FINAL','highlightly',%s,%s,'disposable-result-context',%s)",
        (
            r["fixture_id"],
            context["home_score"],
            context["away_score"],
            unit["provider_match_id"],
            context["observed_at"],
            context["content_hash"],
        ),
    )


def counts(c):
    return tuple(
        c.execute(f"SELECT count(id) FROM {table} LIMIT 1").fetchone()[0]
        for table in ("team_match_statistics",)
    ) + (
        c.execute(
            "SELECT count(recovery_identity) FROM process_statistics_recovery_receipts LIMIT 1"
        ).fetchone()[0],
        c.execute(
            "SELECT count(source_record_id) FROM historical_evidence_availability "
            "WHERE source_domain='TEAM_STATS' LIMIT 1"
        ).fetchone()[0],
    )


def test_seven_genuine_atomic_idempotent_cutoff_feq(recovered_database):
    c, rows, _ = recovered_database
    cutoff = datetime.now(UTC)
    original = c.execute(
        "SELECT id,state,detail FROM process_statistics_attempts ORDER BY id LIMIT 7"
    ).fetchall()
    tracemalloc.start()
    started = time.monotonic()
    results = [recovery.recover_fixture(c, r["fixture_id"]) for r in rows]
    elapsed = time.monotonic() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert sum(r["inserted_rows"] for r in results) == 540
    assert counts(c) == (540, 7, 540)
    possessions = c.execute(
        "SELECT numeric_value,raw_display_value FROM team_match_statistics "
        "WHERE canonical_stat_key='possession' LIMIT 15"
    ).fetchall()
    assert len(possessions) == 14
    for numeric, display in possessions:
        assert float(display.rstrip("%")) == float(numeric)
        assert 0 <= (numeric / 100 if numeric > 1 else numeric) <= 1
    assert (
        c.execute("SELECT count(DISTINCT team_id) FROM team_match_statistics LIMIT 1").fetchone()[0]
        == 14
    )
    assert (
        c.execute(
            "SELECT id,state,detail FROM process_statistics_attempts ORDER BY id LIMIT 7"
        ).fetchall()
        == original
    )
    assert (
        c.execute(
            "SELECT count(fixture_id) FROM process_statistics_work WHERE state='TERMINAL' "
            "AND attempts=1 AND reason='INVALID_SCHEMA' LIMIT 1"
        ).fetchone()[0]
        == 7
    )
    assert all(
        r["provider_calls"] == 0 and r["application_bytes"] <= 750000 and r["runtime_seconds"] < 45
        for r in results
    )
    assert all(recovery.recover_fixture(c, r["fixture_id"])["inserted_rows"] == 0 for r in rows)
    assert counts(c) == (540, 7, 540)
    assert c.execute("SELECT count(id) FROM provider_requests LIMIT 1").fetchone()[0] == 0
    assert not operational_engine(c).evidence.statistic_values(
        tuple(UUID(r["fixture_id"]) for r in rows), cutoff
    )
    eligible = operational_engine(c).evidence.statistic_values(
        tuple(UUID(r["fixture_id"]) for r in rows), datetime.now(UTC)
    )
    assert eligible
    # Future target reuses exact teams; only recovered genuine process observations
    # are admitted. One match must still obey the canonical minimum sample gate.
    r = rows[0]
    target = uuid4()
    season = c.execute(
        "SELECT competition_season_id FROM fixtures WHERE id=%s LIMIT 1", (r["fixture_id"],)
    ).fetchone()[0]
    c.execute(
        "INSERT INTO fixtures(id,competition_season_id,home_team_id,away_team_id,kickoff_at) "
        "VALUES(%s,%s,%s,%s,%s)",
        (
            target,
            season,
            r["home_team_id"],
            r["away_team_id"],
            datetime.now(UTC) + timedelta(days=1),
        ),
    )
    earlier = operational_engine(c).build_snapshot(fixture_id=target, prediction_timestamp=cutoff)
    operational_engine(c).persist(earlier)
    snapshot = operational_engine(c).build_snapshot(
        fixture_id=target, prediction_timestamp=datetime.now(UTC)
    )
    for side in ("home", "away"):
        assert snapshot.feq_inputs[side]["team_process"]["value"] == 0
        assert snapshot.features[side]["process.possession_share"].value is None
        assert snapshot.features[side]["process.possession_share"].sample_count == 1
    assert (
        c.execute(
            "SELECT content_hash FROM feature_snapshots WHERE fixture_id=%s LIMIT 1", (target,)
        ).fetchone()[0]
        == earlier.content_hash
    )
    assert (
        operational_engine(c)
        .build_snapshot(fixture_id=target, prediction_timestamp=cutoff)
        .content_hash
        == earlier.content_hash
    )
    assert c.execute("SELECT count(id) FROM feature_snapshots LIMIT 1").fetchone()[0] == 1
    assert c.execute("SELECT count(id) FROM champion_assignments LIMIT 1").fetchone()[0] == 0
    metrics = {
        "rows": 540,
        "team_groups": 14,
        "receipts": 7,
        "seconds": elapsed,
        "peak_python_bytes": peak,
        "max_transaction_seconds": max(r["runtime_seconds"] for r in results),
        "max_application_bytes": max(r["application_bytes"] for r in results),
        "results": results,
    }
    print(json.dumps(metrics))
    output = os.environ.get("ELEVENVECTOR_RECOVERY_METRICS")
    if output:
        Path(output).write_text(json.dumps(metrics, indent=2))


@pytest.mark.parametrize("stage", ["ingestion", "availability", "receipt"])
def test_failure_atomic_rollback_restart(recovered_database, monkeypatch, stage):
    c, rows, _ = recovered_database
    fid = rows[0]["fixture_id"]
    if stage == "receipt":
        c.execute(
            "CREATE FUNCTION fail_receipt() RETURNS trigger AS $$ BEGIN RAISE EXCEPTION "
            "'disposable receipt crash'; END; $$ LANGUAGE plpgsql"
        )
        c.execute(
            "CREATE TRIGGER fail_receipt BEFORE INSERT ON process_statistics_recovery_receipts "
            "FOR EACH ROW EXECUTE FUNCTION fail_receipt()"
        )
    else:
        name = "_persist_statistics" if stage == "ingestion" else "_persist_historical_availability"
        old = getattr(HistoricalIngestionService, name)
        calls = []

        def fail(self, *args, **kwargs):
            result = old(self, *args, **kwargs)
            calls.append(1)
            if stage == "ingestion" or len(calls) == 35:
                raise RuntimeError("disposable crash")
            return result

        monkeypatch.setattr(HistoricalIngestionService, name, fail)
    with pytest.raises((RuntimeError, errors.RaiseException)):
        recovery.recover_fixture(c, fid)
    assert counts(c) == (0, 0, 0)
    monkeypatch.undo()
    if stage == "receipt":
        c.execute("DROP TRIGGER fail_receipt ON process_statistics_recovery_receipts")
    assert recovery.recover_fixture(c, fid)["inserted_rows"] > 0
    assert recovery.recover_fixture(c, fid)["inserted_rows"] == 0


def test_fixture_lock_overlap_scheduler_and_immutable_receipt(recovered_database):
    c, rows, schema = recovered_database
    fid = rows[0]["fixture_id"]
    with psycopg.connect(os.environ["ELEVENVECTOR_DATABASE_URL"], autocommit=True) as other:
        other.execute(sql.SQL("SET search_path TO {},public").format(sql.Identifier(schema)))
        # Real scheduler global lock is independent. Its selector never admits
        # TERMINAL work; recovery must not pause or globally block the scheduler.
        other.execute(
            "SELECT pg_advisory_lock(hashtext('elevenvector-football-scheduler')) LIMIT 1"
        )
        with other.transaction():
            other.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0)) LIMIT 1",
                (f"{recovery.EXECUTOR_VERSION}:{fid}",),
            )
            with pytest.raises(ValueError, match="FIXTURE_BUSY"):
                recovery.recover_fixture(c, fid)
            assert counts(c) == (0, 0, 0)
        assert recovery.recover_fixture(c, fid)["inserted_rows"] > 0
        assert (
            other.execute(
                "SELECT count(fixture_id) FROM process_statistics_work "
                "WHERE state IN('PENDING','RETRY') AND attempts<3 LIMIT 1"
            ).fetchone()[0]
            == 0
        )
        for statement in (
            "DELETE FROM process_statistics_recovery_receipts",
            "UPDATE process_statistics_recovery_receipts SET outcome=outcome",
        ):
            with pytest.raises(errors.RaiseException):
                c.execute(statement)


@pytest.mark.parametrize(
    "failure", ["hash", "manifest", "team", "terminal", "existing", "retained"]
)
def test_fail_closed_without_provider_fallback(recovered_database, monkeypatch, failure):
    c, rows, _ = recovered_database
    r = rows[0]
    fid = r["fixture_id"]
    if failure == "hash":
        monkeypatch.setattr(recovery, "response_hash", lambda body: "0" * 64)
    if failure == "manifest":
        with pytest.raises(ValueError, match="NOT_ALLOWLISTED"):
            recovery.recover_fixture(c, uuid4())
        return
    if failure == "team":
        c.execute(
            "UPDATE provider_entity_mappings SET mapping_state='AUTO_PROVISIONAL' WHERE team_id=%s",
            (r["home_team_id"],),
        )
    if failure == "terminal":
        c.execute("UPDATE process_statistics_work SET state='RETRY' WHERE fixture_id=%s", (fid,))
    if failure == "existing":
        body = json.loads(r["payload"]) if isinstance(r["payload"], str) else r["payload"]
        HistoricalIngestionService(c).ingest_completed_statistics(
            fixture_id=UUID(fid),
            provider="highlightly",
            provider_fixture_id=recovery.canonical_units()[fid]["provider_match_id"],
            statistics_payload=body,
            observed_at=datetime.now(UTC),
            durable_availability=True,
        )
    if failure == "retained":
        monkeypatch.setattr(recovery, "response_hash", lambda body: None)
    before = counts(c)
    with pytest.raises(ValueError):
        recovery.recover_fixture(c, fid)
    assert counts(c) == before
    assert c.execute("SELECT count(id) FROM provider_requests LIMIT 1").fetchone()[0] == 0


def test_corrupted_bytes_and_invalid_manifest_fail_before_mutation(
    recovered_database, monkeypatch, tmp_path
):
    c, rows, _ = recovered_database
    fid = rows[0]["fixture_id"]

    # Corrupt the actual retained JSON returned by the database, not its stored
    # asserted hash. A local wrapper models storage/transfer corruption.
    class CorruptConnection:
        info = c.info
        cursor_factory = c.cursor_factory

        def transaction(self):
            return c.transaction()

        def execute(self, query, params=None):
            cursor = c.execute(query, params)
            if query.startswith("SELECT payload,observed_at"):
                row = list(cursor.fetchone())
                row[0][0]["statistics"][0]["value"] = "999999"

                class OneRow:
                    def fetchone(self):
                        return tuple(row)

                return OneRow()
            return cursor

    with pytest.raises(ValueError, match="RETAINED_INTEGRITY"):
        recovery.recover_fixture(CorruptConnection(), fid)
    assert counts(c) == (0, 0, 0)
    manifest = json.loads(recovery.MANIFEST.read_text())
    manifest["fixtures"][0]["provider_match_id"] = "123"
    altered = tmp_path / "manifest.json"
    altered.write_text(json.dumps(manifest))
    monkeypatch.setattr(recovery, "MANIFEST", altered)
    with pytest.raises(ValueError, match="ALLOWLIST_INTEGRITY"):
        recovery.recover_fixture(c, fid)
    assert counts(c) == (0, 0, 0)


def test_backend_crash_rolls_back_and_new_connection_restarts(recovered_database, monkeypatch):
    c, rows, schema = recovered_database
    fid = rows[0]["fixture_id"]
    old = HistoricalIngestionService._persist_historical_availability
    calls = []

    def terminate(self, *args, **kwargs):
        result = old(self, *args, **kwargs)
        calls.append(1)
        if len(calls) == 35:
            c.execute(
                "SELECT pg_terminate_backend(%s) LIMIT 1", (self.connection.info.backend_pid,)
            )
        return result

    monkeypatch.setattr(HistoricalIngestionService, "_persist_historical_availability", terminate)
    with psycopg.connect(os.environ["ELEVENVECTOR_DATABASE_URL"], autocommit=True) as worker:
        worker.execute(sql.SQL("SET search_path TO {},public").format(sql.Identifier(schema)))
        with pytest.raises(psycopg.OperationalError):
            recovery.recover_fixture(worker, fid)
    assert counts(c) == (0, 0, 0)
    monkeypatch.undo()
    assert recovery.recover_fixture(c, fid)["inserted_rows"] > 0
    assert recovery.recover_fixture(c, fid)["inserted_rows"] == 0


@pytest.mark.parametrize("limit", ["MAX_BYTES", "MAX_RUNTIME"])
def test_recovery_resource_bound_rolls_back(recovered_database, monkeypatch, limit):
    from elevenvector_quantitative.scheduler_budget import SchedulerYield

    c, rows, _ = recovered_database
    monkeypatch.setattr(recovery, limit, 0)
    with pytest.raises((ValueError, SchedulerYield)):
        recovery.recover_fixture(c, rows[0]["fixture_id"])
    assert counts(c) == (0, 0, 0)
    assert not hasattr(c, "football_budget")


def test_no_hosted_execution_or_den_bosch_inclusion(recovered_database):
    from types import SimpleNamespace

    from elevenvector_quantitative.db_safety import DatabaseSafetyError

    c, _, _ = recovered_database
    hosted = SimpleNamespace(
        info=SimpleNamespace(host="example.neon.tech"), cursor_factory=c.cursor_factory
    )
    with pytest.raises(DatabaseSafetyError):
        recovery.recover_fixture(hosted, next(iter(recovery.canonical_units())))
    with pytest.raises(ValueError, match="NOT_ALLOWLISTED"):
        recovery.recover_fixture(c, "38e8fd17-31c6-4ab6-a8fe-999ef17ac1e6")
    assert counts(c) == (0, 0, 0)
