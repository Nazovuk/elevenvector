from __future__ import annotations

import json
import os
import time
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb

from elevenvector_quantitative import discovery_pages as debt_pages
from elevenvector_quantitative import football_scheduler as scheduler
from elevenvector_quantitative import orphan_debt_repair
from elevenvector_quantitative import product_refresh as refresh_module
from elevenvector_quantitative.acquisition import (
    AcquisitionResult,
    AcquisitionStatus,
    CacheEntry,
    CacheState,
    QuotaState,
    TransportResponse,
    response_hash,
)
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.competition_universe import sync_registry
from elevenvector_quantitative.discovery_pages import (
    DISCOVERY_DEBT_ATOMIC_RUNTIME_SECONDS,
    DISCOVERY_DEBT_CHUNK_GOVERNED_ROWS,
    DISCOVERY_DEBT_CHUNK_PROVIDER_ROWS,
    discovery_page_fingerprint,
    register_page_debt,
)
from elevenvector_quantitative.persistence import PostgresAcquisitionStore
from elevenvector_quantitative.product_refresh import ingest_next_discovery_debt
from elevenvector_quantitative.scheduler_budget import (
    SchedulerCursor,
    SchedulerYield,
    start_budget,
)
from elevenvector_quantitative.universe_population import (
    current_registry_version,
)

pytestmark = pytest.mark.database


def test_m1359_migration_preserves_legacy_cache_row_and_rolls_back_cleanly():
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("disposable PostgreSQL required")
    options = conninfo_to_dict(url)
    assert options.get("host") in ("localhost", "127.0.0.1")
    name = "m1359_legacy_" + uuid4().hex
    root = Path(__file__).resolve().parents[2]
    migration = root / "db/migrations/0024_m13_59_immutable_provider_response_versions.sql"
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        target = make_conninfo(url, dbname=name)
        try:
            with psycopg.connect(target, autocommit=True) as connection:
                for path in sorted((root / "db/migrations").glob("*.sql")):
                    if path.name == migration.name:
                        break
                    connection.execute(path.read_text())
                payload = {"data": [{"id": "legacy"}], "pagination": {"totalCount": 1}}
                digest = response_hash(payload)
                connection.execute(
                    """INSERT INTO provider_response_cache
                       (request_fingerprint,provider,operation,payload,response_hash,observed_at,
                        expires_at,status,schema_version,fingerprint_version,retention_state)
                       VALUES ('legacy-fingerprint','highlightly','matches',%s,%s,
                         '2026-09-06T12:00:00Z','2026-09-06T13:00:00Z','SUCCESS_DATA',
                         'acquisition-envelope-v1.0.0','request-fingerprint-v1.0.0','PERMITTED')""",
                    (Jsonb(payload), digest),
                )
                legacy = connection.execute(
                    "SELECT payload,response_hash,observed_at,created_at,updated_at "
                    "FROM provider_response_cache WHERE request_fingerprint='legacy-fingerprint'"
                ).fetchone()

                with connection.transaction(force_rollback=True):
                    connection.execute(migration.read_text())
                    assert connection.execute(
                        "SELECT count(*) FROM provider_response_versions"
                    ).fetchone() == (1,)
                assert connection.execute(
                    "SELECT to_regclass('provider_response_versions')"
                ).fetchone() == (None,)
                assert (
                    connection.execute(
                        "SELECT payload,response_hash,observed_at,created_at,updated_at "
                        "FROM provider_response_cache "
                        "WHERE request_fingerprint='legacy-fingerprint'"
                    ).fetchone()
                    == legacy
                )

                connection.execute(migration.read_text())
                version = connection.execute(
                    "SELECT payload,response_hash,observed_at,created_at "
                    "FROM provider_response_versions "
                    "WHERE request_fingerprint='legacy-fingerprint' AND response_hash=%s",
                    (digest,),
                ).fetchone()
                assert version == legacy[:4]
                assert (
                    connection.execute(
                        "SELECT payload,response_hash,observed_at,created_at,updated_at "
                        "FROM provider_response_cache "
                        "WHERE request_fingerprint='legacy-fingerprint'"
                    ).fetchone()
                    == legacy
                )
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture()
def database():
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("disposable PostgreSQL required")
    options = conninfo_to_dict(url)
    assert options.get("host") in ("localhost", "127.0.0.1")
    name = "m1354_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        target = make_conninfo(url, dbname=name)
        try:
            with psycopg.connect(target, autocommit=True) as connection:
                for path in sorted(
                    (Path(__file__).resolve().parents[2] / "db/migrations").glob("*.sql")
                ):
                    connection.execute(path.read_text())
                sync_registry(connection)
            yield target
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def match(prefix: str, day, number: int, *, completed: bool = False):
    return {
        "id": f"{prefix}-{number}",
        "date": datetime.combine(day, datetime.min.time(), tzinfo=UTC).replace(hour=12).isoformat(),
        "league": {"id": "34824", "name": "Championship", "season": 2026},
        "homeTeam": {"id": f"{prefix}-h-{number}", "name": f"Home {prefix} {number}"},
        "awayTeam": {"id": f"{prefix}-a-{number}", "name": f"Away {prefix} {number}"},
        "state": {
            "description": "Finished" if completed else "Not started",
            "score": {"current": "2 - 1"},
        },
    }


def register_owned_page(connection, day, offset, rows, observed_at):
    fingerprint = discovery_page_fingerprint(day, offset)
    payload = {
        "data": rows,
        "pagination": {"limit": 100, "offset": offset, "totalCount": offset + len(rows)},
    }
    digest = response_hash(payload)
    PostgresAcquisitionStore(connection).put_cache(
        CacheEntry(
            fingerprint,
            "highlightly",
            "matches",
            payload,
            digest,
            observed_at,
            None,
            observed_at + timedelta(minutes=30),
            AcquisitionStatus.SUCCESS_DATA,
        )
    )
    result = AcquisitionResult(
        "highlightly",
        "matches",
        AcquisitionStatus.CACHE_HIT,
        payload,
        observed_at,
        CacheState.HIT,
        fingerprint,
        200,
        QuotaState(),
        0,
        None,
        None,
        response_hash=digest,
    )
    assert register_page_debt(
        connection,
        result,
        day=day,
        offset=offset,
        registry_version=current_registry_version(connection),
    )
    return fingerprint, digest


def retain_empty_page(connection, day, observed_at):
    fingerprint = discovery_page_fingerprint(day, 0)
    payload = {
        "data": [],
        "pagination": {"limit": 100, "offset": 0, "totalCount": 0},
    }
    PostgresAcquisitionStore(connection).put_cache(
        CacheEntry(
            fingerprint,
            "highlightly",
            "matches",
            payload,
            response_hash(payload),
            observed_at,
            None,
            observed_at + timedelta(hours=6),
            AcquisitionStatus.SUCCESS_EMPTY,
        )
    )


def test_versioned_cache_preserves_exact_debt_response_and_latest_pointer(database):
    day = datetime.now(UTC).date() + timedelta(days=1)
    first_observed = datetime.now(UTC) - timedelta(hours=2)
    second_observed = first_observed + timedelta(hours=1)
    rows_a = [match("version-a", day, 1), {"id": "excluded-a", "league": {"id": "x"}}]
    rows_b = [match("version-b", day, 1), {"id": "excluded-b", "league": {"id": "x"}}]
    with psycopg.connect(database, autocommit=True) as connection:
        seed_registry(connection, "version-seed", day)
        fingerprint, hash_a = register_owned_page(connection, day, 0, rows_a, first_observed)
        payload_b = {
            "data": rows_b,
            "pagination": {"limit": 100, "offset": 0, "totalCount": len(rows_b)},
        }
        hash_b = response_hash(payload_b)
        store = PostgresAcquisitionStore(connection)
        store.put_cache(
            CacheEntry(
                fingerprint,
                "highlightly",
                "matches",
                payload_b,
                hash_b,
                second_observed,
                None,
                second_observed + timedelta(minutes=30),
                AcquisitionStatus.SUCCESS_DATA,
            )
        )

        assert store.get_cache(fingerprint).response_hash == hash_b
        exact_a = store.get_cache_version(fingerprint, hash_a)
        exact_b = store.get_cache_version(fingerprint, hash_b)
        assert exact_a.payload == {
            "data": rows_a,
            "pagination": {"limit": 100, "offset": 0, "totalCount": len(rows_a)},
        }
        assert exact_a.observed_at == first_observed
        assert exact_b.payload == payload_b
        assert connection.execute(
            "SELECT count(*) FROM provider_response_versions WHERE request_fingerprint=%s",
            (fingerprint,),
        ).fetchone() == (2,)

        # Reacquiring identical content is idempotent and cannot move latest backwards.
        store.put_cache(exact_a)
        assert store.get_cache(fingerprint).response_hash == hash_b
        repeated_b = CacheEntry(
            fingerprint,
            "highlightly",
            "matches",
            payload_b,
            hash_b,
            second_observed + timedelta(hours=1),
            None,
            second_observed + timedelta(hours=2),
            AcquisitionStatus.SUCCESS_DATA,
        )
        store.put_cache(repeated_b)
        assert store.get_cache(fingerprint).observed_at == second_observed
        assert store.get_cache_version(fingerprint, hash_b).observed_at == second_observed
        assert connection.execute(
            "SELECT count(*) FROM provider_response_versions WHERE request_fingerprint=%s",
            (fingerprint,),
        ).fetchone() == (2,)

        result = ingest_next_discovery_debt(connection)
        assert result["state"] == "PAGE_TERMINAL"
        assert result["next_row_index"] == 2
        assert result["items"][0]["provider_fixture_id"] == "version-a-1"
        assert connection.execute(
            "SELECT response_hash FROM fixture_discovery_page_ingestions "
            "WHERE request_fingerprint=%s LIMIT 1",
            (fingerprint,),
        ).fetchone() == (hash_a,)

        with pytest.raises(psycopg.Error, match="provider response versions are immutable"):
            connection.execute(
                "UPDATE provider_response_versions SET observed_at=observed_at "
                "WHERE request_fingerprint=%s AND response_hash=%s",
                (fingerprint, hash_a),
            )
        with pytest.raises(psycopg.Error, match="provider response versions are immutable"):
            connection.execute(
                "DELETE FROM provider_response_versions "
                "WHERE request_fingerprint=%s AND response_hash=%s",
                (fingerprint, hash_a),
            )


def test_orphaned_debt_is_quarantined_and_other_scheduler_queues_continue(database, monkeypatch):
    day = datetime.now(UTC).date() - timedelta(days=3)
    observed = datetime.now(UTC) - timedelta(days=3)
    fingerprint = discovery_page_fingerprint(day, 0)
    current_payload = {
        "data": [match("newer", day, 1)],
        "pagination": {"limit": 100, "offset": 0, "totalCount": 1},
    }
    current_hash = response_hash(current_payload)
    missing_hash = "a" * 64
    phases = []
    monkeypatch.setattr(
        scheduler,
        "discover",
        lambda *a, **kw: (
            phases.append("far" if kw.get("far") else "near") or {"state": "NO_WORK", "pages": 0}
        ),
    )
    monkeypatch.setattr(scheduler, "materialize", lambda *a: phases.append("features") or [])
    monkeypatch.setattr(
        scheduler,
        "materialize_decisions",
        lambda *a: (
            phases.append("decision")
            or {"status": "NO_ELIGIBLE_FIXTURES", "continuation_required": False}
        ),
    )
    monkeypatch.setattr(
        scheduler,
        "refresh_results",
        lambda *a, **kw: (
            phases.append("lifecycle") or {"status": "BOUNDED_RUN_COMPLETE", "provider_units": 0}
        ),
    )
    with psycopg.connect(database, autocommit=True) as connection:
        PostgresAcquisitionStore(connection).put_cache(
            CacheEntry(
                fingerprint,
                "highlightly",
                "matches",
                current_payload,
                current_hash,
                observed + timedelta(hours=1),
                None,
                observed + timedelta(hours=2),
                AcquisitionStatus.SUCCESS_DATA,
            )
        )
        registry = current_registry_version(connection)
        connection.execute(
            """INSERT INTO fixture_discovery_ingestion_debts
               (request_fingerprint,response_hash,registry_version,query_date,page_offset,
                page_limit,provider_rows,total_count,source_observed_at,next_row_index,
                canonicalized_rows,excluded_rows,unresolved_rows)
               VALUES (%s,%s,%s,%s,0,100,100,148,%s,12,2,10,0)""",
            (fingerprint, missing_hash, registry, day, observed),
        )

        first = scheduler.run_football_scheduler(connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40})
        assert first["state"] == "COMPLETE"
        assert {
            key: first["phases"]["debt"][key]
            for key in (
                "state",
                "reason",
                "date",
                "offset",
                "rows_processed",
                "next_row_index",
                "provider_rows",
                "remaining_pages",
                "provider_calls",
            )
        } == {
            "state": "ORPHANED_RETAINED_PAYLOAD",
            "reason": "EXACT_RESPONSE_VERSION_MISSING",
            "date": str(day),
            "offset": 0,
            "rows_processed": 0,
            "next_row_index": 12,
            "provider_rows": 100,
            "remaining_pages": 0,
            "provider_calls": 0,
        }
        assert first["phases"]["debt"]["chunks_committed"] == 1
        assert first["phases"]["debt"]["stop_reason"] == "CURRENT_DEBT_TERMINAL"
        assert phases == ["near", "features", "decision", "lifecycle", "far"]
        row = connection.execute(
            "SELECT state,next_row_index,canonicalized_rows,excluded_rows,unresolved_rows,"
            "quarantine_reason,quarantined_at,updated_at "
            "FROM fixture_discovery_ingestion_debts WHERE request_fingerprint=%s "
            "AND response_hash=%s LIMIT 1",
            (fingerprint, missing_hash),
        ).fetchone()
        assert row[:6] == (
            "ORPHANED_RETAINED_PAYLOAD",
            12,
            2,
            10,
            0,
            "EXACT_RESPONSE_VERSION_MISSING",
        )
        assert row[6] is not None
        unchanged_at = row[7]
        assert connection.execute(
            "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes "
            "WHERE request_fingerprint=%s AND response_hash=%s",
            (fingerprint, missing_hash),
        ).fetchone() == (0,)

        phases.clear()
        second = scheduler.run_football_scheduler(
            connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40}
        )
        assert second["state"] == "COMPLETE"
        assert second["phases"]["debt"]["state"] == "NO_WORK"
        assert phases == ["near", "features", "decision", "lifecycle", "far"]
        assert connection.execute(
            "SELECT updated_at FROM fixture_discovery_ingestion_debts "
            "WHERE request_fingerprint=%s AND response_hash=%s",
            (fingerprint, missing_hash),
        ).fetchone() == (unchanged_at,)


def test_exact_sep7_manifest_quarantine_rolls_back_and_is_idempotent(database):
    root = Path(__file__).resolve().parents[2]
    manifest_path = root / "docs/qualification/m13_59/production-repair-manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest_digest = orphan_debt_repair.digest(manifest)
    assert (
        root.joinpath("docs/qualification/m13_59/production-repair-manifest.sha256")
        .read_text()
        .strip()
        == manifest_digest
    )
    entry = manifest["entries"][0]
    observed = datetime.fromisoformat(entry["source_observed_at"])
    expires = observed + timedelta(hours=1)
    with psycopg.connect(database, autocommit=True) as connection:
        cache_values = (
            entry["request_fingerprint"],
            entry["expected_latest_response_hash"],
            observed,
            expires,
        )
        connection.execute(
            "INSERT INTO provider_response_cache(request_fingerprint,provider,operation,payload,"
            "response_hash,observed_at,expires_at,status,schema_version,fingerprint_version,"
            "retention_state) VALUES (%s,'highlightly','matches','{}'::jsonb,%s,%s,%s,"
            "'SUCCESS_DATA','acquisition-envelope-v1.0.0','request-fingerprint-v1.0.0',"
            "'PERMITTED')",
            cache_values,
        )
        connection.execute(
            "INSERT INTO provider_response_versions(request_fingerprint,response_hash,provider,"
            "operation,payload,observed_at,expires_at,status,schema_version,fingerprint_version,"
            "retention_state) VALUES (%s,%s,'highlightly','matches','{}'::jsonb,%s,%s,"
            "'SUCCESS_DATA','acquisition-envelope-v1.0.0','request-fingerprint-v1.0.0',"
            "'PERMITTED')",
            cache_values,
        )
        connection.execute(
            "INSERT INTO fixture_discovery_ingestion_debts(request_fingerprint,response_hash,"
            "registry_version,query_date,page_offset,page_limit,provider_rows,total_count,"
            "source_observed_at,next_row_index,canonicalized_rows,excluded_rows,unresolved_rows) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                entry["request_fingerprint"],
                entry["response_hash"],
                entry["registry_version"],
                entry["query_date"],
                entry["page_offset"],
                entry["page_limit"],
                entry["provider_rows"],
                entry["total_count"],
                entry["source_observed_at"],
                entry["expected_cursor"],
                entry["expected_canonicalized_rows"],
                entry["expected_excluded_rows"],
                entry["expected_unresolved_rows"],
            ),
        )
        with connection.transaction(force_rollback=True):
            assert orphan_debt_repair.apply(connection, manifest, manifest_digest) == {
                "state": "APPLIED",
                "writes": 1,
            }
            assert connection.execute(
                "SELECT state FROM fixture_discovery_ingestion_debts "
                "WHERE request_fingerprint=%s AND response_hash=%s",
                (entry["request_fingerprint"], entry["response_hash"]),
            ).fetchone() == ("ORPHANED_RETAINED_PAYLOAD",)
        assert orphan_debt_repair.plan(connection, manifest, manifest_digest) == {
            "state": "PENDING",
            "writes": 1,
        }
        assert orphan_debt_repair.apply(connection, manifest, manifest_digest) == {
            "state": "APPLIED",
            "writes": 1,
        }
        assert orphan_debt_repair.plan(connection, manifest, manifest_digest) == {
            "state": "ALREADY_APPLIED",
            "writes": 0,
        }
        assert orphan_debt_repair.apply(connection, manifest, manifest_digest) == {
            "state": "ALREADY_APPLIED",
            "writes": 0,
        }
        assert connection.execute(
            "SELECT state,next_row_index,canonicalized_rows,excluded_rows,unresolved_rows,"
            "quarantine_reason FROM fixture_discovery_ingestion_debts "
            "WHERE request_fingerprint=%s AND response_hash=%s",
            (entry["request_fingerprint"], entry["response_hash"]),
        ).fetchone() == (
            "ORPHANED_RETAINED_PAYLOAD",
            12,
            2,
            10,
            0,
            "EXACT_RESPONSE_VERSION_MISSING",
        )


class FakeClock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


def seed_registry(connection, prefix, day):
    seed = persist_highlightly_fixture(connection, match(prefix, day, 999))
    connection.execute(
        "UPDATE canonical_competition_registry SET competition_id=(SELECT s.competition_id "
        "FROM fixtures f JOIN competition_seasons s ON s.id=f.competition_season_id "
        "WHERE f.id=%s) WHERE provider_competition_id='34824'",
        (seed,),
    )


def production_rows(prefix, day, governed_count, *, failed_shape=False):
    if failed_shape:
        governed_positions = {round(i * 62 / 19) for i in range(20)} | {63, 80, 90}
        assert len(governed_positions) == governed_count == 23
    else:
        governed_positions = {int(i * 100 / governed_count) for i in range(governed_count)}
        assert len(governed_positions) == governed_count
    rows = []
    governed_number = 0
    for index in range(100):
        if index in governed_positions:
            rows.append(match(prefix, day, governed_number))
            governed_number += 1
        else:
            rows.append({"id": f"outside-{prefix}-{index}", "league": {"id": "outside"}})
    return rows


def debt_position(connection, fingerprint):
    return connection.execute(
        "SELECT next_row_index,state,canonicalized_rows,excluded_rows,unresolved_rows "
        "FROM fixture_discovery_ingestion_debts WHERE request_fingerprint=%s",
        (fingerprint,),
    ).fetchone()


def test_production_shaped_legacy_chunk_reproduces_runtime_rollback(database, monkeypatch):
    prefix = uuid4().hex
    day = datetime.now(UTC).date() - timedelta(days=2)
    observed_at = datetime.now(UTC) - timedelta(days=2, hours=1)
    clock = FakeClock()
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        seed_registry(connection, prefix, day)
        fingerprint, _ = register_owned_page(
            connection,
            day,
            300,
            production_rows(prefix, day, 23, failed_shape=True),
            observed_at,
        )
        monkeypatch.setattr(debt_pages, "DISCOVERY_DEBT_CHUNK_GOVERNED_ROWS", 20)
        monkeypatch.setattr(debt_pages, "DISCOVERY_DEBT_CHUNK_PROVIDER_ROWS", 100)
        monkeypatch.setattr(refresh_module, "runtime_atomic_section", lambda *args: nullcontext())
        original = refresh_module.persist_highlightly_fixture

        def production_latency(*args, **kwargs):
            value = original(*args, **kwargs)
            clock.advance(2.2)
            return value

        monkeypatch.setattr(refresh_module, "persist_highlightly_fixture", production_latency)
        start_budget(connection, clock() + 45, clock=clock)
        connection.football_budget["phase"] = "debt"
        with pytest.raises(SchedulerYield, match="RUNTIME_BUDGET_CONTINUATION"):
            ingest_next_discovery_debt(connection)
        attempted_bytes = connection.football_budget["bytes"]
        del connection.football_budget
        assert debt_position(connection, fingerprint) == (0, "PENDING", 0, 0, 0)
        assert (
            connection.execute(
                "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes "
                "WHERE request_fingerprint=%s",
                (fingerprint,),
            ).fetchone()[0]
            == 0
        )
        assert clock() >= 43
        print(
            json.dumps(
                {
                    "legacy_rows_selected": 63,
                    "modeled_seconds": clock(),
                    "application_bytes_before_rollback": attempted_bytes,
                    "cursor_after_rollback": 0,
                }
            )
        )


def test_selected_subchunk_commits_then_deadline_gate_preserves_progress(database, monkeypatch):
    prefix = uuid4().hex
    day = datetime.now(UTC).date() - timedelta(days=2)
    observed_at = datetime.now(UTC) - timedelta(days=2, hours=1)
    clock = FakeClock()
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        seed_registry(connection, prefix, day)
        fingerprint, _ = register_owned_page(
            connection,
            day,
            300,
            production_rows(prefix, day, 23, failed_shape=True),
            observed_at,
        )
        original = refresh_module.persist_highlightly_fixture

        def production_latency(*args, **kwargs):
            value = original(*args, **kwargs)
            clock.advance(2.2)
            return value

        monkeypatch.setattr(refresh_module, "persist_highlightly_fixture", production_latency)
        start_budget(connection, clock() + 45, clock=clock)
        connection.football_budget["phase"] = "debt"
        first = ingest_next_discovery_debt(connection)
        assert first["canonicalized"] == DISCOVERY_DEBT_CHUNK_GOVERNED_ROWS
        assert 0 < first["rows_processed"] <= DISCOVERY_DEBT_CHUNK_PROVIDER_ROWS
        committed = debt_position(connection, fingerprint)
        outcomes = connection.execute(
            "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes "
            "WHERE request_fingerprint=%s",
            (fingerprint,),
        ).fetchone()[0]
        assert committed[0] == outcomes == first["next_row_index"]

        clock.value = 34
        with pytest.raises(SchedulerYield, match="RUNTIME_BUDGET_CONTINUATION"):
            ingest_next_discovery_debt(connection)
        assert debt_position(connection, fingerprint) == committed
        assert (
            connection.execute(
                "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes "
                "WHERE request_fingerprint=%s",
                (fingerprint,),
            ).fetchone()[0]
            == outcomes
        )


@pytest.mark.parametrize("ceiling", [1, 2, 3, 5, 8, 10])
def test_candidate_governed_ceiling_costs_and_convergence(database, monkeypatch, ceiling):
    prefix = uuid4().hex
    day = datetime.now(UTC).date() - timedelta(days=2)
    observed_at = datetime.now(UTC) - timedelta(days=2, hours=1)
    modeled_seconds = 1.0 + 2.15 * ceiling
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        seed_registry(connection, prefix, day)
        fingerprint, _ = register_owned_page(
            connection,
            day,
            300,
            production_rows(prefix, day, 23, failed_shape=True),
            observed_at,
        )
        monkeypatch.setattr(debt_pages, "DISCOVERY_DEBT_CHUNK_GOVERNED_ROWS", ceiling)
        monkeypatch.setattr(debt_pages, "DISCOVERY_DEBT_CHUNK_PROVIDER_ROWS", 100)
        durations = []
        byte_counts = []
        read_calls = []
        write_calls = []
        cursors = []
        while debt_position(connection, fingerprint)[1] == "PENDING":
            start_budget(connection, float("inf"))
            connection.football_budget["phase"] = "debt"
            started = time.perf_counter()
            result = ingest_next_discovery_debt(connection)
            durations.append(time.perf_counter() - started)
            byte_counts.append(connection.football_budget["bytes"])
            trace = list(connection.football_budget["trace"].values())
            write_categories = {
                "fixture_persistence",
                "retained_response_writes",
                "feature_snapshot_writes",
                "lifecycle_persistence",
                "prospective_observation_writes",
                "prediction_materialization",
            }
            read_calls.append(
                sum(v["calls"] for v in trace if v["category"] not in write_categories)
            )
            write_calls.append(sum(v["calls"] for v in trace if v["category"] in write_categories))
            cursors.append(result["next_row_index"])
            del connection.football_budget
        assert cursors == sorted(cursors)
        assert cursors[-1] == 100
        assert (
            connection.execute(
                "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes "
                "WHERE request_fingerprint=%s",
                (fingerprint,),
            ).fetchone()[0]
            == 100
        )
        print(
            json.dumps(
                {
                    "candidate": ceiling,
                    "modeled_seconds": modeled_seconds,
                    "robust_under_10_seconds": (
                        modeled_seconds < DISCOVERY_DEBT_ATOMIC_RUNTIME_SECONDS
                    ),
                    "local_max_seconds": max(durations),
                    "max_application_bytes": max(byte_counts),
                    "max_reads": max(read_calls),
                    "max_writes": max(write_calls),
                    "runs": len(cursors),
                    "rollback": False,
                }
            )
        )
    assert DISCOVERY_DEBT_CHUNK_GOVERNED_ROWS == 3


def test_failure_injections_rollback_all_atomic_state(database, monkeypatch):
    prefix = uuid4().hex
    day = datetime.now(UTC).date() - timedelta(days=10)
    observed_at = datetime.now(UTC) - timedelta(days=10, hours=1)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        seed_registry(connection, prefix, day)
        start_budget(connection, float("inf"))
        connection.football_budget["phase"] = "debt"
        original_persist = refresh_module.persist_highlightly_fixture
        original_receipt = refresh_module.record_page_ingestion_evidence

        scenarios = []
        for index, mode in enumerate(("before_first_write", "mid_row", "before_commit")):
            fixture_day = day + timedelta(days=index)
            fingerprint, _ = register_owned_page(
                connection,
                fixture_day,
                index * 100,
                [match(f"{prefix}-{mode}", fixture_day, index)],
                observed_at + timedelta(minutes=index),
            )
            if mode == "before_first_write":
                monkeypatch.setattr(
                    refresh_module,
                    "persist_highlightly_fixture",
                    lambda *args: (_ for _ in ()).throw(RuntimeError("before first write")),
                )
            elif mode == "mid_row":

                def after_domain_write(*args, **kwargs):
                    original_persist(*args, **kwargs)
                    raise RuntimeError("mid row")

                monkeypatch.setattr(
                    refresh_module, "persist_highlightly_fixture", after_domain_write
                )
            else:
                monkeypatch.setattr(
                    refresh_module,
                    "record_page_ingestion_evidence",
                    lambda *args: (_ for _ in ()).throw(RuntimeError("before commit")),
                )
            with pytest.raises(RuntimeError):
                ingest_next_discovery_debt(connection)
            assert debt_position(connection, fingerprint) == (0, "PENDING", 0, 0, 0)
            assert (
                connection.execute(
                    "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes "
                    "WHERE request_fingerprint=%s",
                    (fingerprint,),
                ).fetchone()[0]
                == 0
            )
            monkeypatch.setattr(refresh_module, "persist_highlightly_fixture", original_persist)
            monkeypatch.setattr(refresh_module, "record_page_ingestion_evidence", original_receipt)
            assert ingest_next_discovery_debt(connection)["state"] == "PAGE_TERMINAL"
            scenarios.append(mode)

        fixture_day = day + timedelta(days=3)
        fingerprint, _ = register_owned_page(
            connection,
            fixture_day,
            300,
            [match(f"{prefix}-outcome", fixture_day, 3)],
            observed_at + timedelta(minutes=3),
        )
        connection.execute(
            """CREATE FUNCTION m1356_refuse_cursor() RETURNS trigger LANGUAGE plpgsql AS $$
               BEGIN RAISE EXCEPTION 'after outcomes before cursor'; END $$"""
        )
        connection.execute(
            "CREATE TRIGGER m1356_refuse_cursor BEFORE UPDATE ON "
            "fixture_discovery_ingestion_debts FOR EACH ROW EXECUTE FUNCTION m1356_refuse_cursor()"
        )
        with pytest.raises(psycopg.Error, match="after outcomes before cursor"):
            ingest_next_discovery_debt(connection)
        assert debt_position(connection, fingerprint) == (0, "PENDING", 0, 0, 0)
        assert (
            connection.execute(
                "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes "
                "WHERE request_fingerprint=%s",
                (fingerprint,),
            ).fetchone()[0]
            == 0
        )
        connection.execute("DROP TRIGGER m1356_refuse_cursor ON fixture_discovery_ingestion_debts")
        connection.execute("DROP FUNCTION m1356_refuse_cursor()")
        assert ingest_next_discovery_debt(connection)["state"] == "PAGE_TERMINAL"
        scenarios.append("after_outcomes_before_cursor")
        assert connection.execute(
            "SELECT count(DISTINCT canonical_fixture_id),count(*) FROM "
            "fixture_discovery_ingestion_row_outcomes WHERE outcome='CANONICALIZED'"
        ).fetchone() == (4, 4)
        print(json.dumps({"failure_injections": scenarios, "atomic": True}))


def test_sep6_sep7_equivalent_convergence_and_queue_fairness(database, monkeypatch):
    prefix = uuid4().hex
    today = datetime.now(UTC).date()
    observed_at = datetime.now(UTC) - timedelta(days=2, hours=1)
    pages = []
    with psycopg.connect(database, autocommit=True) as connection:
        seed_registry(connection, prefix, today)
        for suffix, day, offset, governed in (
            ("sep6", today - timedelta(days=2), 300, 23),
            ("sep7", today - timedelta(days=1), 0, 27),
        ):
            pages.append(
                register_owned_page(
                    connection,
                    day,
                    offset,
                    production_rows(f"{prefix}-{suffix}", day, governed),
                    observed_at + timedelta(minutes=len(pages)),
                )[0]
            )

    opportunities = {"near": [], "features": [], "decision": [], "lifecycle": [], "far": []}
    cycle_number = 0

    def discover(*args, **kwargs):
        opportunities["far" if kwargs.get("far") else "near"].append(cycle_number)
        return {"pages": 0, "units": 0, "state": "FRESH"}

    def materialize(*args):
        opportunities["features"].append(cycle_number)
        return []

    def materialize_decisions(*args):
        opportunities["decision"].append(cycle_number)
        return {"status": "NO_ELIGIBLE_FIXTURES", "continuation_required": False}

    def lifecycle(*args, **kwargs):
        opportunities["lifecycle"].append(cycle_number)
        return {"status": "BOUNDED_RUN_COMPLETE", "new_results": 0}

    monkeypatch.setattr(scheduler, "discover", discover)
    monkeypatch.setattr(scheduler, "materialize", materialize)
    monkeypatch.setattr(scheduler, "materialize_decisions", materialize_decisions)
    monkeypatch.setattr(scheduler, "refresh_results", lifecycle)
    cycles = []
    for cycle_number in range(1, 31):
        with psycopg.connect(
            database, autocommit=True, cursor_factory=SchedulerCursor
        ) as connection:
            pending = connection.execute(
                "SELECT request_fingerprint,next_row_index FROM "
                "fixture_discovery_ingestion_debts WHERE state='PENDING' "
                "ORDER BY source_observed_at,query_date,page_offset LIMIT 1"
            ).fetchone()
            started = time.perf_counter()
            run = scheduler.run_football_scheduler(
                connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40}
            )
            assert run["state"] != "FAILED", run
            duration = time.perf_counter() - started
            debt_result = run["phases"]["debt"]
            assert pending is not None
            assert debt_result["next_row_index"] > pending[1]
            assert debt_result["rows_processed"] <= scheduler.DEBT_PHASE_PROVIDER_ROW_LIMIT
            assert all(
                chunk["provider_rows_scanned"] <= DISCOVERY_DEBT_CHUNK_PROVIDER_ROWS
                and chunk["governed_rows_committed"] <= DISCOVERY_DEBT_CHUNK_GOVERNED_ROWS
                for chunk in debt_result["chunks"]
            )
            assert run["application_bytes"] <= 750_000
            assert run["provider_calls"] == []
            cycles.append(
                {
                    "cycle": cycle_number,
                    "fingerprint": pending[0][:12],
                    "start": pending[1],
                    "end": debt_result["next_row_index"],
                    "governed": debt_result["canonicalized"] + debt_result["unresolved"],
                    "excluded": debt_result["excluded"],
                    "bytes": run["application_bytes"],
                    "seconds": duration,
                    "result": run.get("result"),
                }
            )
            if (
                connection.execute(
                    "SELECT count(*) FROM fixture_discovery_ingestion_debts WHERE state='PENDING'"
                ).fetchone()[0]
                == 0
            ):
                break
    assert cycle_number < 30
    for values in opportunities.values():
        assert values
        assert values[0] <= scheduler.MAX_ELIGIBLE_PHASE_WAIT_CYCLES
        assert all(
            later - earlier <= scheduler.MAX_ELIGIBLE_PHASE_WAIT_CYCLES
            for earlier, later in zip(values, values[1:])
        )
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        assert [debt_position(connection, fingerprint)[:2] for fingerprint in pages] == [
            (100, "TERMINAL"),
            (100, "TERMINAL"),
        ]
        assert connection.execute(
            """SELECT count(*) FILTER (WHERE outcome='CANONICALIZED'),
                      count(*) FILTER (WHERE outcome='EXCLUDED'),
                      count(*) FILTER (WHERE outcome='UNRESOLVED')
               FROM fixture_discovery_ingestion_row_outcomes"""
        ).fetchone() == (50, 150, 0)
        assert (
            connection.execute(
                "SELECT count(DISTINCT source_observed_at) FROM "
                "fixture_discovery_ingestion_row_outcomes"
            ).fetchone()[0]
            == 2
        )
        before = connection.execute(
            "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes"
        ).fetchone()[0]
        repeat = ingest_next_discovery_debt(connection)
        after = connection.execute(
            "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes"
        ).fetchone()[0]
        assert repeat["state"] == "NO_WORK"
        assert before == after == 200
    print(json.dumps({"cycles": cycles, "queue_max_gap": 1, "repeat_writes": 0}))


def patch_non_debt_scheduler_phases(monkeypatch):
    monkeypatch.setattr(
        scheduler,
        "discover",
        lambda *args, **kwargs: {"state": "NO_WORK", "pages": 0, "provider_calls": 0},
    )
    monkeypatch.setattr(scheduler, "materialize", lambda *args: [])
    monkeypatch.setattr(
        scheduler,
        "materialize_decisions",
        lambda *args: {
            "status": "NO_ELIGIBLE_FIXTURES",
            "continuation_required": False,
            "provider_calls": 0,
        },
    )
    monkeypatch.setattr(
        scheduler,
        "refresh_results",
        lambda *args, **kwargs: {
            "status": "BOUNDED_RUN_COMPLETE",
            "new_results": 0,
            "provider_units": 0,
        },
    )


def test_current_date_priority_matches_production_backlog_and_returns_to_history(
    database, monkeypatch
):
    prefix = uuid4().hex
    now = datetime.now(UTC)
    today = now.astimezone(ZoneInfo("Europe/London")).date()
    observed = now - timedelta(days=5)
    patch_non_debt_scheduler_phases(monkeypatch)

    with psycopg.connect(database, autocommit=True) as connection:
        seed_registry(connection, prefix, today - timedelta(days=100))
        oldest, _ = register_owned_page(
            connection,
            today - timedelta(days=3),
            0,
            [
                match(f"{prefix}-oldest", today - timedelta(days=3), index)
                if index in {0, 6, 12, 18, 24, 30, 36, 48, 53, 58, 59}
                else {"id": f"outside-{prefix}-oldest-{index}", "league": {"id": "outside"}}
                for index in range(100)
            ],
            observed,
        )
        for _ in range(5):
            ingest_next_discovery_debt(connection)
        assert debt_position(connection, oldest) == (59, "PENDING", 10, 49, 0)

        for sequence, day, count in (
            (1, today - timedelta(days=2), 0),
            (2, today - timedelta(days=1), 0),
            (3, today, 7),
            (4, today + timedelta(days=1), 0),
            (5, today + timedelta(days=2), 0),
            (6, today + timedelta(days=3), 0),
        ):
            rows = (
                production_rows(f"{prefix}-{sequence}", day, count)
                if count
                else [
                    {"id": f"outside-{prefix}-{sequence}-{index}", "league": {"id": "outside"}}
                    for index in range(100 if sequence < 6 else 68)
                ]
            )
            register_owned_page(
                connection,
                day,
                0,
                rows,
                observed + timedelta(hours=sequence),
            )

    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        first = scheduler.run_football_scheduler(connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40})
        selected = first["phases"]["debt"]
        assert selected["selection_policy"] == "INVENTORY"
        assert selected["date"] == str(today)
        assert selected["canonicalized"] == 7
        assert selected["provider_calls"] == 0
        assert first["provider_calls"] == []
        assert first["application_bytes"] <= 750_000
        visible = connection.execute(
            """SELECT count(*) FROM fixtures fixture
               JOIN competition_seasons season ON season.id=fixture.competition_season_id
               JOIN canonical_competition_registry registry
                 ON registry.competition_id=season.competition_id
                AND registry.registry_version=(
                  SELECT registry_version FROM canonical_country_registry
                  ORDER BY created_at DESC,registry_version DESC LIMIT 1)
                AND registry.product_enabled AND registry.registry_status='ACTIVE'
               WHERE fixture.kickoff_at >= (%s::date::timestamp AT TIME ZONE 'Europe/London')
                 AND fixture.kickoff_at < ((%s::date+1)::timestamp AT TIME ZONE 'Europe/London')""",
            (today, today),
        ).fetchone()[0]
        assert visible == 7

        second = scheduler.run_football_scheduler(
            connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40}
        )
        next_inventory = second["phases"]["debt"]
        assert next_inventory["selection_policy"] == "INVENTORY"
        assert next_inventory["date"] == str(today + timedelta(days=1))
        assert next_inventory["provider_calls"] == 0
        assert debt_position(connection, oldest)[0] == 59
        assert second["provider_calls"] == []


def test_current_debt_survives_expired_lifecycle_operation_and_history_runs_next(
    database, monkeypatch
):
    prefix = uuid4().hex
    now = datetime.now(UTC)
    today = now.astimezone(ZoneInfo("Europe/London")).date()
    clock = FakeClock()
    patch_non_debt_scheduler_phases(monkeypatch)

    with psycopg.connect(database, autocommit=True) as connection:
        seed_registry(connection, prefix, today - timedelta(days=100))
        register_owned_page(
            connection,
            today - timedelta(days=2),
            0,
            production_rows(f"{prefix}-history", today - timedelta(days=2), 1),
            now - timedelta(days=3),
        )
        fingerprint, _ = register_owned_page(
            connection,
            today,
            0,
            [
                match(prefix, today, index)
                if index < 7
                else {"id": f"outside-{prefix}-{index}", "league": {"id": "outside"}}
                for index in range(100)
            ],
            now - timedelta(hours=1),
        )

    rows_committed = 0
    delay_current = True

    def debt_chunk(connection):
        nonlocal rows_committed
        result = ingest_next_discovery_debt(connection)
        if delay_current and result.get("date") == str(today):
            rows_committed += result.get("rows_processed", 0)
            if rows_committed >= 68:
                clock.value = 39.0
        return result

    def measured_feature_read(connection, *_args):
        # Reproduce the production application's ~520 KB consumed-byte class.
        padding = max(0, 500_000 - connection.football_budget["bytes"])
        connection.execute("SELECT repeat('x', %s) LIMIT 1", (padding,)).fetchone()
        return []

    def measured_discovery_read(connection, *_args, far=False):
        if not far:
            padding = max(0, 300_000 - connection.football_budget["bytes"])
            connection.execute("SELECT repeat('x', %s) LIMIT 1", (padding,)).fetchone()
        return {"state": "NO_WORK", "pages": 0, "provider_calls": 0}

    attempted = []

    def late_lifecycle(_connection, _environment, *, transport, **_kwargs):
        # Lifecycle passed phase admission at 39s; its first operation is later.
        clock.value = 40.5
        for candidate in range(2):
            attempted.append(candidate)
            transport.send(SimpleNamespace(url="https://soccer.highlightly.net/matches"))
        return {"status": "BOUNDED_RUN_COMPLETE"}

    monkeypatch.setattr(scheduler, "ingest_next_discovery_debt", debt_chunk)
    monkeypatch.setattr(scheduler, "discover", measured_discovery_read)
    monkeypatch.setattr(scheduler, "materialize", measured_feature_read)
    monkeypatch.setattr(scheduler, "refresh_results", late_lifecycle)

    blocked_urls = []
    blocked_transport = SimpleNamespace(send=lambda request: blocked_urls.append(request.url))
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        first = scheduler.run_football_scheduler(
            connection,
            {"ELEVENVECTOR_CODE_COMMIT": "a" * 40},
            clock=clock,
            transport=blocked_transport,
        )
        committed = debt_position(connection, fingerprint)
        visible = connection.execute(
            "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes "
            "WHERE request_fingerprint=%s AND outcome='CANONICALIZED' LIMIT 1",
            (fingerprint,),
        ).fetchone()[0]

    assert first["state"] == "PARTIAL"  # The HTTP adapter maps PARTIAL to 200.
    assert first["phases"]["debt"]["selection_policy"] == "INVENTORY"
    assert first["phases"]["debt"]["canonicalized"] == 7
    assert first["phases"]["debt"]["rows_processed"] >= 68
    assert committed[0] >= 68 and committed[2] == 7
    assert visible == 7
    # The qualified 16-fixture decision reservation now refuses this already
    # byte-heavy run before its runtime admission check. Lifecycle still proves
    # the original expired-runtime behavior below.
    assert first["deferred"]["decision"] == "APPLICATION_BUDGET_CONTINUATION"
    assert first["deferred"]["lifecycle"] == "RUNTIME_BUDGET_CONTINUATION"
    assert {row["phase"] for row in first["fairness"]["owed_after"]} >= {"lifecycle"}
    assert attempted == [0]
    assert blocked_urls == []
    assert first["provider_calls"] == []
    assert 500_000 <= first["application_bytes"] <= 750_000, {
        "phases": first["phases"].keys(),
        "deferred": first["deferred"],
        "bytes": first["application_bytes"],
    }

    delay_current = False
    clock.value = 0.0
    monkeypatch.setattr(scheduler, "materialize", lambda *_args: [])
    monkeypatch.setattr(
        scheduler,
        "refresh_results",
        lambda *_args, **_kwargs: {"status": "BOUNDED_RUN_COMPLETE", "new_results": 0},
    )
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        second = scheduler.run_football_scheduler(
            connection,
            {"ELEVENVECTOR_CODE_COMMIT": "a" * 40},
            clock=clock,
        )
    assert second["phases"]["debt"]["selection_policy"] == "INVENTORY"
    assert second["phases"]["debt"]["date"] == str(today)
    assert second["provider_calls"] == []


def test_current_inventory_precedes_historical_fifo_without_starving_it(database, monkeypatch):
    prefix = uuid4().hex
    now = datetime.now(UTC)
    today = now.astimezone(ZoneInfo("Europe/London")).date()
    observed = now - timedelta(days=3)
    patch_non_debt_scheduler_phases(monkeypatch)

    with psycopg.connect(database, autocommit=True) as connection:
        seed_registry(connection, prefix, today - timedelta(days=100))
        for sequence, day in enumerate((today - timedelta(days=2), today - timedelta(days=1))):
            register_owned_page(
                connection,
                day,
                0,
                [match(f"{prefix}-history-{sequence}", day, 1)],
                observed + timedelta(minutes=sequence),
            )
        register_owned_page(
            connection,
            today,
            0,
            [match(f"{prefix}-current-0", today, 1)],
            observed + timedelta(hours=1),
        )

    sequence = []
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        for opportunity in range(5):
            if opportunity in {1, 3}:
                register_owned_page(
                    connection,
                    today,
                    opportunity * 100,
                    [match(f"{prefix}-current-{opportunity}", today, opportunity + 1)],
                    observed + timedelta(hours=opportunity + 1),
                )
            run = scheduler.run_football_scheduler(
                connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40}
            )
            debt = run["phases"]["debt"]
            sequence.append((debt["selection_policy"], debt["date"]))
            assert debt["provider_calls"] == 0
            assert run["provider_calls"] == []
            assert run["application_bytes"] <= 750_000

        assert sequence == [
            ("INVENTORY", str(today)),
            ("INVENTORY", str(today)),
            ("HISTORICAL", str(today - timedelta(days=2))),
            ("INVENTORY", str(today)),
            ("HISTORICAL", str(today - timedelta(days=1))),
        ]
        assert connection.execute(
            "SELECT count(*) FROM fixture_discovery_ingestion_debts WHERE state='PENDING'"
        ).fetchone() == (0,)


def test_weekly_bulletin_recovers_all_pages_ahead_of_historical_backlog(database, monkeypatch):
    prefix = uuid4().hex
    now = datetime.now(UTC)
    today = now.astimezone(ZoneInfo("Europe/London")).date()
    from elevenvector_quantitative.weekly_bulletin import football_week, provider_dates

    dates = provider_dates(*football_week(now))
    totals = {str(day): n for day, n in zip(dates, (1, 157, 68, 0, 150, 1, 0, 100), strict=False)}
    historical = today - timedelta(days=10)

    class FixtureTransport:
        def __init__(self):
            self.calls = []

        def send(self, request):
            query = parse_qs(urlsplit(request.url).query)
            day = query["date"][0]
            offset = int(query["offset"][0])
            self.calls.append((day, offset))
            total = totals[day]
            count = min(100, max(0, total - offset))
            rows = [
                match(f"{prefix}-{day}", date.fromisoformat(day), offset)
                if index == 0 and count and day in {str(dates[1]), str(dates[5])}
                else {
                    "id": f"outside-{day}-{offset}-{index}",
                    "date": f"{day}T12:00:00Z",
                    "league": {"id": "outside"},
                }
                for index in range(count)
            ]
            payload = {
                "data": rows,
                "pagination": {"limit": 100, "offset": offset, "totalCount": total},
            }
            return TransportResponse(200, {}, json.dumps(payload).encode())

    with psycopg.connect(database, autocommit=True) as connection:
        seed_registry(connection, prefix, historical)
        old, _ = register_owned_page(
            connection,
            historical,
            0,
            [{"id": f"historical-{i}", "league": {"id": "outside"}} for i in range(100)],
            now - timedelta(days=10),
        )

    monkeypatch.setattr(scheduler, "materialize", lambda *_: [])
    monkeypatch.setattr(
        scheduler,
        "materialize_decisions",
        lambda *_: {"status": "NO_ELIGIBLE_FIXTURES", "continuation_required": False},
    )
    monkeypatch.setattr(
        scheduler,
        "refresh_results",
        lambda *_args, **_kwargs: {"status": "BOUNDED_RUN_COMPLETE", "provider_units": 0},
    )
    transport = FixtureTransport()
    first_complete_cycle = None
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        for cycle in range(1, 25):
            before = len(transport.calls)
            run = scheduler.run_football_scheduler(
                connection,
                {"ELEVENVECTOR_CODE_COMMIT": "a" * 40, "HIGHLIGHTLY_API_KEY": "test"},
                transport=transport,
            )
            assert run["state"] != "FAILED", run
            assert len(transport.calls) - before <= 4
            assert run["application_bytes"] <= 750_000
            state = connection.execute(
                "SELECT status FROM weekly_fixture_bulletins LIMIT 1"
            ).fetchone()
            if state and state[0] == "COMPLETE":
                first_complete_cycle = cycle
                break
        assert first_complete_cycle is not None
        assert first_complete_cycle <= 24
        assert (str(dates[1]), 100) in transport.calls
        assert (str(dates[4]), 100) in transport.calls
        assert len(transport.calls) == sum(
            max(1, (n + 99) // 100) + int(n > 0 and n % 100 == 0) for n in totals.values()
        )
        assert (
            connection.execute(
                "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes "
                "WHERE outcome='CANONICALIZED' LIMIT 1"
            ).fetchone()[0]
            >= 2
        )
        assert debt_position(connection, old)[1] in {"PENDING", "TERMINAL"}
        fixture = connection.execute(
            """SELECT fixture.id,fixture.kickoff_at
               FROM fixtures fixture JOIN provider_entity_mappings mapping
                 ON mapping.fixture_id=fixture.id
              WHERE mapping.provider='highlightly' AND mapping.entity_type='FIXTURE'
                AND mapping.provider_entity_id=%s LIMIT 1""",
            (f"{prefix}-{dates[5]}-0",),
        ).fetchone()
        assert fixture is not None
        fixture_id, kickoff = fixture
        assert fixture_id in {
            row[0] for row in scheduler.due_fixtures(connection, kickoff - timedelta(hours=47))
        }


def test_historical_background_slot_survives_continuous_horizon_debt(database, monkeypatch):
    now = datetime.now(UTC)
    today = now.astimezone(ZoneInfo("Europe/London")).date()
    patch_non_debt_scheduler_phases(monkeypatch)
    outside = [{"id": f"outside-{i}", "league": {"id": "outside"}} for i in range(100)]
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        seed_registry(connection, uuid4().hex, today - timedelta(days=5))
        old, _ = register_owned_page(
            connection, today - timedelta(days=5), 0, outside, now - timedelta(days=5)
        )
        modes = []
        for cycle in range(4):
            register_owned_page(
                connection,
                today + timedelta(days=cycle),
                0,
                outside,
                now + timedelta(seconds=cycle),
            )
            run = scheduler.run_football_scheduler(
                connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40}
            )
            modes.append(run["phases"]["debt"]["selection_policy"])
        assert modes == ["INVENTORY", "INVENTORY", "INVENTORY", "HISTORICAL"]
        assert 0 < debt_position(connection, old)[0] <= 24


def test_bounded_refresh_adds_late_fixture_and_updates_postponement(database):
    now = datetime.now(UTC)
    day = now.astimezone(ZoneInfo("Europe/London")).date() + timedelta(days=1)
    prefix = uuid4().hex
    with psycopg.connect(database, autocommit=True) as connection:
        seed_registry(connection, prefix, day)
        original = match(prefix, day, 0)
        register_owned_page(connection, day, 0, [original], now - timedelta(hours=2))
        assert ingest_next_discovery_debt(connection)["state"] == "PAGE_TERMINAL"
        original_id = connection.execute(
            "SELECT fixture_id FROM provider_entity_mappings "
            "WHERE provider='highlightly' AND entity_type='FIXTURE' "
            "AND provider_entity_id=%s LIMIT 1",
            (original["id"],),
        ).fetchone()[0]
        postponed = {
            **original,
            "date": (datetime.fromisoformat(original["date"]) + timedelta(hours=1)).isoformat(),
            "state": {"description": "Postponed", "score": {"current": "2 - 1"}},
        }
        late = match(prefix, day, 1)
        register_owned_page(connection, day, 0, [postponed, late], now - timedelta(hours=1))
        result = ingest_next_discovery_debt(connection)
        assert result["state"] == "PAGE_TERMINAL"
        assert result["canonicalized"] == 2
        assert connection.execute(
            "SELECT fixture_status,kickoff_at FROM fixtures WHERE id=%s LIMIT 1", (original_id,)
        ).fetchone() == ("POSTPONED", datetime.fromisoformat(postponed["date"]))
        assert connection.execute(
            "SELECT count(*) FROM fixture_schedule_observations WHERE fixture_id=%s LIMIT 1",
            (original_id,),
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT count(DISTINCT fixture_id) FROM provider_entity_mappings "
            "WHERE provider='highlightly' AND entity_type='FIXTURE' "
            "AND provider_entity_id=ANY(%s) LIMIT 1",
            ([original["id"], late["id"]],),
        ).fetchone() == (2,)


def test_current_horizon_orphan_is_not_reacquired_automatically(database):
    now = datetime.now(UTC)
    from elevenvector_quantitative.weekly_bulletin import football_week, provider_dates

    today = provider_dates(*football_week(now))[0]
    with psycopg.connect(database, autocommit=True) as connection:
        seed_registry(connection, uuid4().hex, today)
        connection.execute(
            """INSERT INTO fixture_discovery_ingestion_debts
               (request_fingerprint,response_hash,registry_version,query_date,page_offset,
                page_limit,provider_rows,total_count,source_observed_at,state,
                quarantine_reason,quarantined_at)
               VALUES (%s,%s,%s,%s,0,100,100,157,%s,'ORPHANED_RETAINED_PAYLOAD',
                       'EXACT_RESPONSE_VERSION_MISSING',CURRENT_TIMESTAMP)""",
            (
                discovery_page_fingerprint(today, 0),
                "f" * 64,
                current_registry_version(connection),
                today,
                now,
            ),
        )
        sent = []
        transport = SimpleNamespace(calls=[], send=lambda request: sent.append(request.url))
        result = scheduler.discover(connection, {}, now, transport)
        assert result["status"] == "BLOCKED_ORPHANED_RETAINED_PAYLOAD"
        assert sent == []


def test_multichunk_phase_yields_on_runtime_and_resumes_committed_cursor(database, monkeypatch):
    prefix = uuid4().hex
    day = datetime.now(UTC).date() - timedelta(days=2)
    observed_at = datetime.now(UTC) - timedelta(days=2, hours=1)
    clock = FakeClock()
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        seed_registry(connection, prefix, day)
        fingerprint, _ = register_owned_page(
            connection,
            day,
            0,
            production_rows(prefix, day, 23, failed_shape=True),
            observed_at,
        )
        original = refresh_module.persist_highlightly_fixture

        def governed_latency(*args, **kwargs):
            value = original(*args, **kwargs)
            clock.advance(2.2)
            return value

        monkeypatch.setattr(refresh_module, "persist_highlightly_fixture", governed_latency)
        monkeypatch.setattr(scheduler, "DEBT_SUBCHUNK_APPLICATION_ESTIMATE", 1)
        start_budget(connection, clock() + 45, clock=clock)
        connection.football_budget["phase"] = "debt"
        first = scheduler.service_retained_debt(connection, [], set())
        committed = debt_position(connection, fingerprint)
        assert first["chunks_committed"] > 1
        assert first["stop_reason"] == "RUNTIME_BUDGET_CONTINUATION"
        assert 0 < committed[0] < 100
        assert committed[0] == first["next_row_index"]
        del connection.football_budget

        monkeypatch.setattr(refresh_module, "persist_highlightly_fixture", original)
        clock.value = 0
        start_budget(connection, clock() + 45, clock=clock)
        connection.football_budget["phase"] = "debt"
        resumed = scheduler.service_retained_debt(connection, [], set())
        assert resumed["cursor_start"] == committed[0]
        assert debt_position(connection, fingerprint)[:2] == (100, "TERMINAL")
        assert resumed["provider_calls"] == 0
        assert connection.football_budget["bytes"] <= 750_000
        del connection.football_budget


def test_multichunk_phase_preserves_budget_and_owed_phase_reserve(database, monkeypatch):
    cursor = 0

    def bounded_chunk(connection):
        nonlocal cursor
        connection.football_budget["bytes"] += 70_000
        start = cursor
        cursor += 12
        return {
            "state": "CHUNK_COMMITTED",
            "date": "2026-09-10",
            "offset": 0,
            "rows_processed": cursor - start,
            "next_row_index": cursor,
            "provider_rows": 100,
            "canonicalized": 3,
            "excluded": 9,
            "unresolved": 0,
            "remaining_pages": 1,
        }

    monkeypatch.setattr(scheduler, "ingest_next_discovery_debt", bounded_chunk)
    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        start_budget(connection, float("inf"))
        connection.football_budget["phase"] = "debt"
        connection.football_budget["bytes"] = 400_000
        result = scheduler.service_retained_debt(connection, ["lifecycle", "far"], {"lifecycle"})
        assert result["chunks_committed"] == 1
        assert result["next_row_index"] == 12
        assert result["stop_reason"] == "APPLICATION_BUDGET_CONTINUATION"
        assert 470_000 < result["application_bytes_after"] < 472_000
        assert result["application_bytes_after"] <= 750_000
        assert result["runtime_headroom_before_next_admission"] > 10
        del connection.football_budget

        cursor = 0
        start_budget(connection, float("inf"))
        connection.football_budget["phase"] = "debt"
        connection.football_budget["bytes"] = 400_000
        near_limit = scheduler.service_retained_debt(connection, [], set())
        assert near_limit["chunks_committed"] == 4
        assert near_limit["next_row_index"] == 48
        assert near_limit["stop_reason"] == "APPLICATION_BUDGET_CONTINUATION"
        assert 680_000 < near_limit["application_bytes_after"] < 682_000
        assert near_limit["application_bytes_after"] <= 750_000
        del connection.football_budget


def test_full_week_converges_from_retained_pages_without_starving_other_queues(
    database, monkeypatch
):
    now = datetime.now(UTC)
    from elevenvector_quantitative.weekly_bulletin import football_week, provider_dates

    horizon = provider_dates(*football_week(now))
    with psycopg.connect(database, autocommit=True) as connection:
        for day in horizon:
            retain_empty_page(connection, day, now)

    lifecycle_calls = []
    feature_calls = []
    monkeypatch.setattr(
        scheduler,
        "refresh_results",
        lambda *args, **kwargs: (
            lifecycle_calls.append(1) or {"status": "BOUNDED_RUN_COMPLETE", "new_results": 0}
        ),
    )
    monkeypatch.setattr(scheduler, "materialize", lambda *args: feature_calls.append(1) or [])
    monkeypatch.setattr(
        scheduler,
        "materialize_decisions",
        lambda *args: {"status": "NO_ELIGIBLE_FIXTURES", "continuation_required": False},
    )

    class ForbiddenTransport:
        def send(self, request):
            raise AssertionError("retained horizon page must not be refetched")

    trajectory = []
    for _ in range(20):
        with psycopg.connect(
            database, autocommit=True, cursor_factory=SchedulerCursor
        ) as connection:
            result = scheduler.run_football_scheduler(
                connection,
                {"ELEVENVECTOR_CODE_COMMIT": "a" * 40, "HIGHLIGHTLY_API_KEY": "unused"},
                transport=ForbiddenTransport(),
            )
            complete, weekly_state = connection.execute(
                "SELECT partitions_completed,status FROM weekly_fixture_bulletins LIMIT 1"
            ).fetchone()
            trajectory.append((complete, result["application_bytes"]))
            assert result["application_bytes"] <= 750_000
            assert result["provider_calls"] == []
            if weekly_state == "COMPLETE":
                break
    assert trajectory[-1][0] == len(horizon)
    assert [point[0] for point in trajectory] == sorted(point[0] for point in trajectory)
    assert len(lifecycle_calls) == len(feature_calls) == len(trajectory)
    assert max(value for _, value in trajectory) <= 750_000
    print(json.dumps({"horizon_trajectory": trajectory}))
