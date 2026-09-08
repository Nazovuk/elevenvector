from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from elevenvector_quantitative import football_scheduler as scheduler
from elevenvector_quantitative.acquisition import (
    AcquisitionResult,
    AcquisitionStatus,
    CacheEntry,
    CacheState,
    QuotaState,
    response_hash,
)
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.competition_universe import sync_registry
from elevenvector_quantitative.discovery_pages import (
    discovery_page_fingerprint,
    register_page_debt,
)
from elevenvector_quantitative.persistence import PostgresAcquisitionStore
from elevenvector_quantitative.product_refresh import ingest_next_discovery_debt
from elevenvector_quantitative.scheduler_budget import SchedulerCursor
from elevenvector_quantitative.universe_population import current_registry_version

pytestmark = pytest.mark.database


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


def test_rollover_debt_chunk_rollback_idempotency_and_scheduler_fairness(database, monkeypatch):
    prefix = uuid4().hex
    today = datetime.now(UTC).date()
    observed_at = datetime.now(UTC) - timedelta(days=2, hours=1)
    first_day, second_day = today - timedelta(days=2), today - timedelta(days=1)
    with psycopg.connect(database, autocommit=True) as connection:
        seed = persist_highlightly_fixture(connection, match(prefix, today, 999))
        connection.execute(
            "UPDATE canonical_competition_registry SET competition_id=(SELECT s.competition_id "
            "FROM fixtures f JOIN competition_seasons s ON s.id=f.competition_season_id "
            "WHERE f.id=%s) WHERE provider_competition_id='34824'",
            (seed,),
        )
        pages = []
        for page_number, day in enumerate((first_day, second_day)):
            governed = [
                match(prefix, day, page_number * 100 + i, completed=page_number == 0 and i == 0)
                for i in range(25)
            ]
            if page_number == 1:
                governed[-1]["date"] = "invalid"
            excluded = [
                {"id": f"outside-{page_number}-{i}", "league": {"id": "outside"}} for i in range(75)
            ]
            pages.append(
                register_owned_page(
                    connection,
                    day,
                    page_number * 100,
                    governed + excluded,
                    observed_at,
                )
            )

        # The first chunk caps expensive governed rows. An injected page-finalization
        # failure rolls the remaining cheap rows back to the exact prior cursor.
        assert ingest_next_discovery_debt(connection)["rows_processed"] == 20
        import elevenvector_quantitative.product_refresh as refresh_module

        original_receipt = refresh_module.record_page_ingestion_evidence
        monkeypatch.setattr(
            refresh_module,
            "record_page_ingestion_evidence",
            lambda *args: (_ for _ in ()).throw(RuntimeError("receipt failure")),
        )
        with pytest.raises(RuntimeError, match="receipt failure"):
            ingest_next_discovery_debt(connection)
        assert (
            connection.execute(
                "SELECT next_row_index FROM fixture_discovery_ingestion_debts "
                "WHERE request_fingerprint=%s",
                (pages[0][0],),
            ).fetchone()[0]
            == 20
        )
        assert (
            connection.execute(
                "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes "
                "WHERE request_fingerprint=%s",
                (pages[0][0],),
            ).fetchone()[0]
            == 20
        )
        monkeypatch.setattr(refresh_module, "record_page_ingestion_evidence", original_receipt)
        assert ingest_next_discovery_debt(connection)["state"] == "PAGE_TERMINAL"

        result_time = connection.execute(
            """SELECT result.observed_at FROM fixture_results result
               JOIN provider_entity_mappings mapping ON mapping.fixture_id=result.fixture_id
               WHERE mapping.provider='highlightly' AND mapping.entity_type='FIXTURE'
                 AND mapping.provider_entity_id=%s LIMIT 1""",
            (f"{prefix}-0",),
        ).fetchone()[0]
        assert result_time == observed_at

    monkeypatch.setattr(
        scheduler,
        "discover",
        lambda *args, **kwargs: {"pages": 0, "units": 0, "state": "FRESH"},
    )
    monkeypatch.setattr(scheduler, "materialize", lambda *args: [])
    monkeypatch.setattr(
        scheduler,
        "refresh_results",
        lambda *args, **kwargs: {"status": "BOUNDED_RUN_COMPLETE", "new_results": 0},
    )
    runs = []
    for _ in range(2):
        with psycopg.connect(
            database, autocommit=True, cursor_factory=SchedulerCursor
        ) as connection:
            run = scheduler.run_football_scheduler(
                connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40}
            )
            runs.append(run)
            assert run["application_bytes"] <= 750_000
            assert run["provider_calls"] == []
            assert set(run["phases"]) == {"debt", "near", "features", "lifecycle", "far"}
    assert [run["phases"]["debt"]["rows_processed"] for run in runs] == [20, 80]
    assert all(run["result"] == "PARTIAL_FORWARD_PROGRESS" for run in runs[:-1])

    with psycopg.connect(database, autocommit=True, cursor_factory=SchedulerCursor) as connection:
        before = connection.execute(
            "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes"
        ).fetchone()[0]
        repeat = scheduler.run_football_scheduler(
            connection, {"ELEVENVECTOR_CODE_COMMIT": "a" * 40}
        )
        after = connection.execute(
            "SELECT count(*) FROM fixture_discovery_ingestion_row_outcomes"
        ).fetchone()[0]
        assert repeat["state"] == "COMPLETE"
        assert repeat["result"] == "NO_WORK"
        assert repeat["phases"]["debt"]["state"] == "NO_WORK"
        assert before == after == 200
        assert (
            connection.execute(
                "SELECT count(*) FROM fixture_discovery_ingestion_debts WHERE state='TERMINAL'"
            ).fetchone()[0]
            == 2
        )
        assert (
            connection.execute("SELECT count(*) FROM fixture_discovery_page_ingestions").fetchone()[
                0
            ]
            == 2
        )
        assert connection.execute(
            """SELECT count(*) FILTER (WHERE outcome='CANONICALIZED'),
                      count(*) FILTER (WHERE outcome='EXCLUDED'),
                      count(*) FILTER (WHERE outcome='UNRESOLVED')
               FROM fixture_discovery_ingestion_row_outcomes"""
        ).fetchone() == (49, 150, 1)
    print(
        json.dumps(
            {
                "debt_runs": [
                    {
                        "rows": run["phases"]["debt"]["rows_processed"],
                        "bytes": run["application_bytes"],
                    }
                    for run in runs
                ],
                "idempotent_repeat_bytes": repeat["application_bytes"],
            }
        )
    )


def test_full_horizon_converges_from_retained_pages_without_starving_other_queues(
    database, monkeypatch
):
    now = datetime.now(UTC)
    london_today = now.astimezone(ZoneInfo("Europe/London")).date()
    horizon = [london_today + timedelta(days=offset) for offset in range(8)]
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
            complete = connection.execute(
                """SELECT count(*) FROM fixture_discovery_checkpoints
                   WHERE registry_version=%s AND discovery_date=ANY(%s)
                     AND state='COMPLETE'""",
                (current_registry_version(connection), horizon),
            ).fetchone()[0]
            trajectory.append((complete, result["application_bytes"]))
            assert result["application_bytes"] <= 750_000
            assert result["provider_calls"] == []
            if complete == 8:
                break
    assert trajectory[-1][0] == 8
    assert [point[0] for point in trajectory] == sorted(point[0] for point in trajectory)
    assert len(lifecycle_calls) == len(feature_calls) == len(trajectory)
    assert max(value for _, value in trajectory) <= 750_000
    print(json.dumps({"horizon_trajectory": trajectory}))
