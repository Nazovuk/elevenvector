from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest

from elevenvector_quantitative.acquisition import (
    AcquisitionRequest,
    AcquisitionStatus,
    CacheEntry,
    TransportResponse,
    response_hash,
)
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.competition_universe import sync_registry
from elevenvector_quantitative.persistence import PostgresAcquisitionStore
from elevenvector_quantitative.result_lifecycle import (
    ingest_result_page,
    pending_dates,
    refresh_results,
)

pytestmark = pytest.mark.database


@pytest.fixture()
def connection():
    url = os.environ.get("ELEVENVECTOR_DATABASE_URL")
    if not url:
        pytest.skip("local PostgreSQL required")
    with psycopg.connect(url) as connection:
        connection.execute("SELECT 1")
        sync_registry(connection)
        yield connection
        connection.rollback()


def match(connection, *, age=2, state="Not started"):
    suffix = uuid4().hex
    value = {
        "id": f"m1342-{suffix}",
        "date": (datetime.now(UTC) - timedelta(days=age)).isoformat(),
        "state": {"description": state},
        "league": {"id": "34824", "name": "Championship", "season": 2026},
        "homeTeam": {"id": f"h-{suffix}", "name": f"Home {suffix}"},
        "awayTeam": {"id": f"a-{suffix}", "name": f"Away {suffix}"},
    }
    fixture_id = persist_highlightly_fixture(connection, value)
    connection.execute(
        """UPDATE canonical_competition_registry SET competition_id=(
           SELECT competition_id FROM competition_seasons s JOIN fixtures f
           ON f.competition_season_id=s.id WHERE f.id=%s)
           WHERE provider_competition_id='34824'""",
        (fixture_id,),
    )
    return value, fixture_id


class Transport:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status
        self.calls = 0

    def send(self, request):
        assert "/matches?" in request.url and "date=" in request.url
        assert "TeamId" not in request.url
        self.calls += 1
        return TransportResponse(self.status, {}, json.dumps(self.payload).encode())


def test_global_result_ingestion_idempotency_and_terminal_suppression(connection):
    m, fixture_id = match(connection)
    now = datetime.now(UTC)
    day = datetime.fromisoformat(m["date"]).date()
    assert any(r["date"] == day for r in pending_dates(connection, now))
    # No prospective observation is needed, unlike the old outcomes collector.
    m["state"] = {"description": "Finished", "score": {"current": "2 - 1"}}
    payload = {"data": [m], "pagination": {"totalCount": 1}}
    transport = Transport(payload)
    result = refresh_results(
        connection,
        {"HIGHLIGHTLY_API_KEY": "test"},
        as_of=now,
        query_date=day,
        max_requests=1,
        transport=transport,
    )
    assert result["new_results"] == 1 and transport.calls == 1
    assert not any(r["date"] == day for r in pending_dates(connection, now))
    first = connection.execute(
        "SELECT id,observed_at,content_hash FROM fixture_results WHERE fixture_id=%s", (fixture_id,)
    ).fetchall()
    assert len(first) == 1 and first[0][1] >= now
    assert ingest_result_page(connection, payload, now + timedelta(hours=1))["new_results"] == 0
    second = connection.execute(
        "SELECT id,observed_at,content_hash FROM fixture_results WHERE fixture_id=%s", (fixture_id,)
    ).fetchall()
    assert second == first
    assert (
        refresh_results(
            connection,
            {"HIGHLIGHTLY_API_KEY": "test"},
            as_of=now,
            query_date=day,
            transport=transport,
        )["pages"]
        == []
    )
    assert transport.calls == 1


def test_persisted_cache_replay_keeps_source_time_without_network(connection):
    m, fid = match(connection)
    now = datetime.now(UTC)
    observed = now - timedelta(minutes=5)
    day = datetime.fromisoformat(m["date"]).date()
    m["state"] = {"description": "Finished", "score": {"current": "2 - 1"}}
    payload = {"data": [m], "pagination": {"totalCount": 1}}
    request = AcquisitionRequest(
        "highlightly",
        "matches",
        "https://soccer.highlightly.net",
        "/matches",
        query={"date": str(day), "limit": 100, "offset": 0},
    )
    store = PostgresAcquisitionStore(connection)
    entry = CacheEntry(
        request.fingerprint(),
        "highlightly",
        "matches",
        payload,
        response_hash(payload),
        observed,
        None,
        now + timedelta(minutes=20),
        AcquisitionStatus.SUCCESS_DATA,
        schema_version="acquisition-envelope-v1.0.0",
        retention_state="PERMITTED",
    )
    store.put_cache(entry)

    class NoNetwork:
        def send(self, request):
            raise AssertionError("cache replay must not use a provider")

    result = refresh_results(
        connection,
        {"HIGHLIGHTLY_API_KEY": "test"},
        as_of=now,
        query_date=day,
        max_requests=1,
        transport=NoNetwork(),
    )
    assert result["pages"][0]["status"] == "CACHE_HIT" and result["new_results"] == 1
    row = connection.execute(
        "SELECT id,observed_at,created_at FROM fixture_results WHERE fixture_id=%s LIMIT 1", (fid,)
    ).fetchone()
    assert row[1] == observed
    ingested = connection.execute(
        "SELECT ingested_at,model_available_at FROM historical_evidence_availability "
        "WHERE source_record_id=%s LIMIT 1",
        (row[0],),
    ).fetchone()
    assert ingested[0] >= now  # Operational ingestion does not replace evidence time.
    assert ingested[1] == datetime.fromisoformat(m["date"]) + timedelta(hours=8)
    assert connection.execute(
        "SELECT observed_at FROM fixture_result_refresh_checkpoints WHERE query_date=%s LIMIT 1",
        (day,),
    ).fetchone() == (observed,)
    usage = connection.execute(
        "SELECT occurred_at,actual_units FROM usage_ledger ORDER BY occurred_at DESC LIMIT 1"
    ).fetchone()
    assert usage[0] >= now and usage[1] == 0
    assert store.get_cache(request.fingerprint()) == entry
    assert ingest_result_page(connection, payload, observed)["new_results"] == 0
    assert (
        connection.execute(
            "SELECT id,observed_at,created_at FROM fixture_results WHERE fixture_id=%s LIMIT 1",
            (fid,),
        ).fetchone()
        == row
    )


def test_date_page_resumes_and_terminal_dates_never_enter_queue(connection):
    m, _ = match(connection)
    _, cancelled = match(connection, age=3, state="Cancelled")
    _, abandoned = match(connection, age=4, state="Abandoned")
    day = datetime.fromisoformat(m["date"]).date()
    now = datetime.now(UTC)
    transport = Transport({"data": [m], "pagination": {"totalCount": 150}})
    result = refresh_results(
        connection,
        {"HIGHLIGHTLY_API_KEY": "test"},
        as_of=now,
        query_date=day,
        max_requests=1,
        transport=transport,
    )
    assert result["pages"][0]["state"] == "PARTIAL"
    cp = connection.execute(
        "SELECT next_offset,state FROM fixture_result_refresh_checkpoints WHERE query_date=%s",
        (day,),
    ).fetchone()
    assert cp == (100, "PARTIAL")
    pending = pending_dates(connection, now)
    assert len(pending) == 1 and pending[0]["date"] == day
    assert cancelled != abandoned


def test_missing_score_and_identity_conflict_roll_back_without_false_finality(connection):
    m, fixture_id = match(connection)
    m["state"] = {"description": "Finished"}
    assert ingest_result_page(connection, {"data": [m]}, datetime.now(UTC))["unresolved"] == 1
    assert (
        connection.execute(
            "SELECT fixture_status FROM fixtures WHERE id=%s", (fixture_id,)
        ).fetchone()[0]
        == "SCHEDULED"
    )
    m["state"]["score"] = {"current": "1 - 0"}
    m["homeTeam"]["id"] = "different-team"
    assert ingest_result_page(connection, {"data": [m]}, datetime.now(UTC))["unresolved"] == 1
    assert (
        connection.execute(
            "SELECT count(*) FROM fixture_results WHERE fixture_id=%s", (fixture_id,)
        ).fetchone()[0]
        == 0
    )


def test_provider_error_stops_after_one_attempt(connection):
    m, _ = match(connection)
    day = datetime.fromisoformat(m["date"]).date()
    transport = Transport({}, status=429)
    result = refresh_results(
        connection,
        {"HIGHLIGHTLY_API_KEY": "test"},
        as_of=datetime.now(UTC),
        query_date=day,
        transport=transport,
    )
    assert transport.calls == 1
    assert result["pages"][0]["status"] == "RATE_LIMITED"
    assert result["new_results"] == 0


def historical_versions(connection):
    """Preserve two older publications of each seeded competition, as in production."""
    from elevenvector_quantitative.universe_population import current_registry_version

    current = current_registry_version(connection)
    columns = (
        "registry_competition_id,competition_id,canonical_name,provider_name,country_name,"
        "country_code,confederation,tier,provider,provider_competition_id,active_season,"
        "available_seasons,competition_class,registry_status,classification_reason,confidence,"
        "product_enabled,fixture_discovery_enabled,history_enabled,model_eligible,market_eligible,"
        "audited_at"
    )
    for version in ("historical-a", "historical-b"):
        connection.execute(
            f"INSERT INTO canonical_competition_registry (registry_version,{columns}) "
            f"SELECT %s,{columns} FROM canonical_competition_registry WHERE registry_version=%s",
            (version, current),
        )
        connection.execute(
            """INSERT INTO canonical_country_registry
               (registry_version,country_name,country_code,confederation,tier_one_status,
                tier_two_status,status_reason,audited_at,created_at)
               SELECT %s,country_name,country_code,confederation,tier_one_status,
                      tier_two_status,status_reason,audited_at,CURRENT_TIMESTAMP-interval '1 day'
               FROM canonical_country_registry WHERE registry_version=%s""",
            (version, current),
        )
    assert current_registry_version(connection) == current
    return current


def registry_history_signature(connection):
    return connection.execute(
        """SELECT md5(string_agg(to_jsonb(g)::text,',' ORDER BY registry_version,
                  registry_competition_id)) FROM canonical_competition_registry g"""
    ).fetchone()[0]


def test_historical_versions_do_not_multiply_live_ingestion_and_stay_immutable(connection):
    m, fixture_id = match(connection)
    current = historical_versions(connection)
    before = registry_history_signature(connection)
    assert (
        connection.execute(
            "SELECT count(*) FROM canonical_competition_registry "
            "WHERE provider_competition_id='34824'"
        ).fetchone()[0]
        == 3
    )
    m["state"] = {"description": "Finished", "score": {"current": "3 - 1"}}
    observed = datetime.now(UTC)
    assert ingest_result_page(connection, {"data": [m]}, observed)["new_results"] == 1
    assert (
        ingest_result_page(connection, {"data": [m]}, observed + timedelta(hours=1))["new_results"]
        == 0
    )
    assert connection.execute(
        "SELECT count(*),min(observed_at) FROM fixture_results WHERE fixture_id=%s", (fixture_id,)
    ).fetchone() == (1, observed)
    assert registry_history_signature(connection) == before
    assert current not in ("historical-a", "historical-b")


def test_two_current_identity_rows_still_fail_closed(connection):
    m, fixture_id = match(connection)
    historical_versions(connection)
    # A second active alias for the same canonical home team causes genuine current join ambiguity.
    connection.execute(
        """INSERT INTO provider_entity_mappings
           (provider,entity_type,provider_entity_id,team_id,mapping_state,mapping_version,
            confidence,evidence)
           SELECT provider,entity_type,%s,team_id,mapping_state,mapping_version,confidence,evidence
           FROM provider_entity_mappings WHERE provider='highlightly' AND entity_type='TEAM'
             AND provider_entity_id=%s AND valid_to IS NULL""",
        ("alternate-" + uuid4().hex, m["homeTeam"]["id"]),
    )
    m["state"] = {"description": "Finished", "score": {"current": "2 - 0"}}
    assert ingest_result_page(connection, {"data": [m]}, datetime.now(UTC))["unresolved"] == 1
    assert (
        connection.execute(
            "SELECT count(*) FROM fixture_results WHERE fixture_id=%s", (fixture_id,)
        ).fetchone()[0]
        == 0
    )


def test_current_scope_controls_both_planning_and_ingestion(connection):
    m, fixture_id = match(connection)
    current = historical_versions(connection)
    connection.execute(
        """UPDATE canonical_competition_registry SET registry_status='REVIEW_REQUIRED',
           product_enabled=false,fixture_discovery_enabled=false
           WHERE registry_version=%s AND provider_competition_id='34824'""",
        (current,),
    )
    # Historical ACTIVE rows cannot resurrect current disabled scope.
    assert pending_dates(connection, datetime.now(UTC)) == []
    m["state"] = {"description": "Finished", "score": {"current": "2 - 0"}}
    assert ingest_result_page(connection, {"data": [m]}, datetime.now(UTC))["new_results"] == 0
    assert (
        connection.execute(
            "SELECT fixture_status FROM fixtures WHERE id=%s", (fixture_id,)
        ).fetchone()[0]
        == "SCHEDULED"
    )


def test_postponed_result_is_not_manufactured_with_multiple_versions(connection):
    m, fixture_id = match(connection)
    historical_versions(connection)
    before = registry_history_signature(connection)
    m["state"] = {"description": "Postponed"}
    assert ingest_result_page(connection, {"data": [m]}, datetime.now(UTC))["new_results"] == 0
    assert (
        connection.execute(
            "SELECT count(*) FROM fixture_results WHERE fixture_id=%s", (fixture_id,)
        ).fetchone()[0]
        == 0
    )
    assert registry_history_signature(connection) == before
