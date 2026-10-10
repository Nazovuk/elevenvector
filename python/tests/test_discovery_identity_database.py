from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest

from elevenvector_quantitative.acquisition import (
    AcquisitionRequest,
    AcquisitionResult,
    AcquisitionStatus,
    CacheEntry,
    CacheState,
    QuotaState,
    response_hash,
)
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.competition_universe import sync_registry
from elevenvector_quantitative.discovery_pages import retained_uningested_page
from elevenvector_quantitative.persistence import PostgresAcquisitionStore
from elevenvector_quantitative.product_refresh import _refresh_fixture_horizon
from elevenvector_quantitative.result_lifecycle import ingest_result_page
from elevenvector_quantitative.universe_population import (
    adopt_retained_fixture_checkpoints,
    current_registry_version,
)

pytestmark = pytest.mark.database


@pytest.fixture()
def connection():
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("disposable PostgreSQL required")
    with psycopg.connect(url, autocommit=True) as c:
        with c.transaction(force_rollback=True):
            sync_registry(c)
            yield c


def match(*, kickoff=None):
    suffix = uuid4().hex
    return {
        "id": suffix,
        "date": (kickoff or datetime.now(UTC).replace(hour=12)).isoformat(),
        "league": {"id": "34824", "name": "Championship", "season": 2026},
        "homeTeam": {"id": "h" + suffix, "name": "Home " + suffix},
        "awayTeam": {"id": "a" + suffix, "name": "Away " + suffix},
        "state": {"description": "Not started"},
    }


def bind_registry(c, fixture):
    c.execute(
        "UPDATE canonical_competition_registry SET competition_id=(SELECT s.competition_id "
        "FROM competition_seasons s JOIN fixtures f ON f.competition_season_id=s.id "
        "WHERE f.id=%s) WHERE provider_competition_id='34824'",
        (fixture,),
    )


def owned(c, rows, day, offset=0, *, observed_at=None):
    # Each test resets only its disposable date checkpoint and synthetic cache slot.
    fp = AcquisitionRequest(
        "highlightly",
        "matches",
        "https://soccer.highlightly.net",
        "/matches",
        query={"date": str(day), "limit": 100, "offset": offset},
    ).fingerprint()
    payload = {
        "data": rows,
        "pagination": {"limit": 100, "offset": offset, "totalCount": offset + len(rows)},
    }
    when = observed_at or datetime.now(UTC) - timedelta(hours=2)
    PostgresAcquisitionStore(c).put_cache(
        CacheEntry(
            fp,
            "highlightly",
            "matches",
            payload,
            response_hash(payload),
            when,
            None,
            when + timedelta(minutes=30),
            AcquisitionStatus.SUCCESS_DATA,
        )
    )
    return AcquisitionResult(
        "highlightly",
        "matches",
        AcquisitionStatus.CACHE_HIT,
        payload,
        when,
        CacheState.HIT,
        fp,
        200,
        QuotaState(),
        0,
        None,
        None,
        response_hash=response_hash(payload),
    )


def run(c, day, offset=0):
    def forbidden(**kwargs):
        raise AssertionError("retained-page recovery must not fetch network")

    plan = SimpleNamespace(
        fixture_dates_due=1,
        horizon_start=day,
        horizon_end=datetime.now(UTC) + timedelta(days=8),
        diagnostics={
            "fixture_population": {
                "work": [
                    {
                        "date": str(day),
                        "mode": "BOOTSTRAP",
                        "next_offset": offset,
                        "requests_max": 1,
                    }
                ]
            }
        },
    )
    return _refresh_fixture_horizon(
        c, SimpleNamespace(highlightly=SimpleNamespace(matches=forbidden)), plan
    )


def test_stable_provider_identity_reschedule_lineage_and_distinct_id(connection):
    c = connection
    m = match()
    first = persist_highlightly_fixture(c, m)
    bind_registry(c, first)
    kickoff = datetime.fromisoformat(m["date"])
    m["date"] = (kickoff - timedelta(days=2)).isoformat()
    assert persist_highlightly_fixture(c, m) == first
    assert c.execute(
        "SELECT kickoff_at,original_kickoff_at FROM fixtures WHERE id=%s", (first,)
    ).fetchone() == (kickoff - timedelta(days=2), kickoff)
    assert persist_highlightly_fixture(c, m) == first
    assert (
        c.execute(
            "SELECT count(*) FROM fixture_schedule_observations WHERE fixture_id=%s", (first,)
        ).fetchone()[0]
        == 1
    )
    distinct = {**m, "id": uuid4().hex}
    assert persist_highlightly_fixture(c, distinct) != first
    m["state"] = {"description": "Finished", "score": {"current": "2 - 1"}}
    assert ingest_result_page(c, {"data": [m]}, datetime.now(UTC))["new_results"] == 1
    assert ingest_result_page(c, {"data": [m]}, datetime.now(UTC))["new_results"] == 0


def test_existing_provider_id_cannot_change_team_or_season(connection):
    c = connection
    m = match()
    first = persist_highlightly_fixture(c, m)
    with pytest.raises(ValueError, match="immutable identity"):
        persist_highlightly_fixture(c, {**m, "league": {**m["league"], "season": 2025}})
    with pytest.raises(ValueError, match="unresolved"):
        persist_highlightly_fixture(
            c, {**m, "awayTeam": {"id": "unknown-" + uuid4().hex, "name": "Wrong"}}
        )
    assert (
        c.execute(
            "SELECT count(*) FROM fixture_schedule_observations WHERE fixture_id=%s", (first,)
        ).fetchone()[0]
        == 0
    )


def test_failed_page_rolls_back_fixtures_receipt_checkpoint_and_reuses_expired_cache(
    connection, monkeypatch
):
    import elevenvector_quantitative.product_refresh as module

    c = connection
    one = match()
    seed = persist_highlightly_fixture(c, one)
    bind_registry(c, seed)
    day = datetime.fromisoformat(one["date"]).date()
    c.execute("DELETE FROM fixture_discovery_checkpoints WHERE discovery_date=%s", (day,))
    rows = [match(), match()]
    result = owned(c, rows, day)
    original = module.persist_highlightly_fixture

    def failing(conn, m):
        if m["id"] == rows[1]["id"]:
            raise ValueError("injected canonical failure")
        return original(conn, m)

    monkeypatch.setattr(module, "persist_highlightly_fixture", failing)
    with pytest.raises(ValueError, match="injected"):
        run(c, day)
    assert (
        c.execute(
            "SELECT count(*) FROM provider_entity_mappings WHERE provider_entity_id=ANY(%s)",
            ([r["id"] for r in rows],),
        ).fetchone()[0]
        == 0
    )
    assert (
        c.execute(
            "SELECT count(*) FROM fixture_discovery_checkpoints WHERE discovery_date=%s", (day,)
        ).fetchone()[0]
        == 0
    )
    assert (
        c.execute(
            "SELECT count(*) FROM fixture_discovery_page_ingestions WHERE response_hash=%s",
            (result.response_hash,),
        ).fetchone()[0]
        == 0
    )
    monkeypatch.setattr(module, "persist_highlightly_fixture", original)
    items, metrics, _ = run(c, day)
    assert len(items) == 2 and metrics["units"] == 0
    assert (
        c.execute(
            "SELECT state FROM fixture_discovery_checkpoints WHERE discovery_date=%s", (day,)
        ).fetchone()[0]
        == "COMPLETE"
    )
    assert retained_uningested_page(c, day, 0, current_registry_version(c)) is None
    # Registry publication changes eligibility, not canonical UUIDs.
    ids = [i.fixture_id for i in items]
    with c.transaction(force_rollback=True):
        c.execute(
            "INSERT INTO canonical_country_registry "
            "(registry_version,country_name,country_code,confederation,tier_one_status,"
            "tier_two_status,status_reason,audited_at) SELECT 'test-'||%s,country_name,"
            "country_code,confederation,tier_one_status,tier_two_status,status_reason,audited_at "
            "FROM canonical_country_registry WHERE registry_version=%s",
            (uuid4().hex, current_registry_version(c)),
        )
        assert [persist_highlightly_fixture(c, r) for r in rows] == ids


def test_checkpoint_adoption_does_not_equate_fetched_with_ingested(connection):
    c = connection
    as_of = datetime(2026, 10, 10, 12, tzinfo=UTC)
    row = match(kickoff=as_of)
    day = datetime.fromisoformat(row["date"]).date()
    result = owned(c, [row], day, observed_at=as_of - timedelta(hours=2))
    c.execute("DELETE FROM fixture_discovery_checkpoints WHERE discovery_date=%s", (day,))
    c.execute(
        "INSERT INTO provider_requests(provider,endpoint,operation,request_fingerprint,"
        "result_state,request_metadata) VALUES "
        "('highlightly','/matches','matches',%s,'SUCCEEDED',%s::jsonb)",
        (
            result.fingerprint,
            __import__("json").dumps(
                {"path": "/matches", "query": {"date": str(day), "limit": 100, "offset": 0}}
            ),
        ),
    )
    adopt_retained_fixture_checkpoints(c, as_of=as_of)
    assert c.execute(
        "SELECT state,next_offset FROM fixture_discovery_checkpoints WHERE discovery_date=%s",
        (day,),
    ).fetchone() == ("PARTIAL_RESUMABLE", 0)


@pytest.mark.parametrize(
    "before",
    [
        datetime(2026, 10, 10, 22, 59, 59, tzinfo=UTC),  # BST midnight is 23:00 UTC.
        datetime(2026, 1, 15, 23, 59, 59, tzinfo=UTC),  # GMT midnight is UTC midnight.
    ],
)
def test_checkpoint_adoption_excludes_previous_london_day_after_rollover(connection, before):
    from elevenvector_quantitative.universe_population import london_horizon

    c = connection
    day = london_horizon(before)[0]
    row = match(kickoff=before)
    result = owned(c, [row], day, observed_at=before - timedelta(hours=2))
    c.execute("DELETE FROM fixture_discovery_checkpoints WHERE discovery_date=%s", (day,))
    c.execute(
        "INSERT INTO provider_requests(provider,endpoint,operation,request_fingerprint,"
        "result_state,request_metadata) VALUES "
        "('highlightly','/matches','matches',%s,'SUCCEEDED',%s::jsonb)",
        (
            result.fingerprint,
            __import__("json").dumps(
                {"path": "/matches", "query": {"date": str(day), "limit": 100, "offset": 0}}
            ),
        ),
    )
    assert adopt_retained_fixture_checkpoints(c, as_of=before) == 1
    assert c.execute(
        "SELECT state,next_offset FROM fixture_discovery_checkpoints WHERE discovery_date=%s",
        (day,),
    ).fetchone() == ("PARTIAL_RESUMABLE", 0)
    # Rollover changes horizon membership, never evidence identity or completion.
    c.execute("DELETE FROM fixture_discovery_checkpoints WHERE discovery_date=%s", (day,))
    after = before + timedelta(seconds=1)
    assert london_horizon(after)[0] == day + timedelta(days=1)
    assert adopt_retained_fixture_checkpoints(c, as_of=after) == 0
    assert c.execute(
        "SELECT count(*) FROM fixture_discovery_checkpoints WHERE discovery_date=%s", (day,)
    ).fetchone() == (0,)
    assert c.execute(
        "SELECT response_hash FROM provider_response_cache WHERE request_fingerprint=%s LIMIT 1",
        (result.fingerprint,),
    ).fetchone() == (result.response_hash,)


def test_checkpoint_failure_rolls_back_ingestion_receipt_and_canonical_rows(
    connection, monkeypatch
):
    import elevenvector_quantitative.product_refresh as module

    c = connection
    seed = match()
    bind_registry(c, persist_highlightly_fixture(c, seed))
    row = match()
    day = datetime.fromisoformat(row["date"]).date()
    c.execute("DELETE FROM fixture_discovery_checkpoints WHERE discovery_date=%s", (day,))
    result = owned(c, [row], day)

    def fail(*args, **kwargs):
        raise RuntimeError("checkpoint injection")

    monkeypatch.setattr(module, "_checkpoint_fixture_page", fail)
    with pytest.raises(RuntimeError, match="checkpoint injection"):
        run(c, day)
    assert (
        c.execute(
            "SELECT count(*) FROM provider_entity_mappings WHERE provider_entity_id=%s",
            (row["id"],),
        ).fetchone()[0]
        == 0
    )
    assert (
        c.execute(
            "SELECT count(*) FROM fixture_discovery_page_ingestions WHERE response_hash=%s",
            (result.response_hash,),
        ).fetchone()[0]
        == 0
    )


def test_checkpoint_without_ingestion_is_rejected(connection):
    from elevenvector_quantitative.product_refresh import _checkpoint_fixture_page

    with pytest.raises(ValueError, match="requires committed"):
        _checkpoint_fixture_page(
            connection,
            day=datetime.now(UTC).date(),
            mode="BOOTSTRAP",
            next_offset=100,
            total_count=100,
            state="COMPLETE",
            observed_at=datetime.now(UTC),
            refresh_after=None,
            fingerprint="uncommitted",
        )


def test_exact_team_name_ambiguity_does_not_create_fixture(connection):
    c = connection
    m = match()
    for _ in range(2):
        c.execute(
            "INSERT INTO teams(canonical_name,country_code,team_class) "
            "VALUES (%s,'GB-ENG','SENIOR_MEN')",
            (m["homeTeam"]["name"],),
        )
    with pytest.raises(ValueError, match="ambiguous"):
        persist_highlightly_fixture(c, m)


def test_schedule_audit_is_append_only(connection):
    c = connection
    m = match()
    fid = persist_highlightly_fixture(c, m)
    m["date"] = (datetime.fromisoformat(m["date"]) + timedelta(hours=1)).isoformat()
    persist_highlightly_fixture(c, m)
    with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
        with c.transaction():
            c.execute("DELETE FROM fixture_schedule_observations WHERE fixture_id=%s", (fid,))
