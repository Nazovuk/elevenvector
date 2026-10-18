"""Bounded publication and opt-in exact retained-response qualification on PG17."""

import json
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg import errors
from test_football_scheduler_database import bind, match
from test_process_statistics_database import LocalTransport, completed, service
from test_process_statistics_database import market_connection as database_connection
from test_statistics_cardinality import statistics_body

from elevenvector_quantitative.acquisition import response_hash
from elevenvector_quantitative.bootstrap import persist_highlightly_fixture
from elevenvector_quantitative.ingestion import HistoricalIngestionService
from elevenvector_quantitative.operational_features import operational_engine
from elevenvector_quantitative.process_statistics import validate_statistics
from elevenvector_quantitative.shadow import ShadowService
from elevenvector_quantitative.statistics_contract import (
    MAX_STATISTICS_PER_TEAM,
    MAX_UNPUBLISHED_STATISTICS_ROWS,
)

pytestmark = pytest.mark.database
market_connection = database_connection
REPLAY_IDS = [
    "1348349012",
    "1319170775",
    "1272056862",
    "1321764623",
    "1271646680",
    "1362918983",
    "1321413160",
    "1298624231",
]


def retained_case(provider_id):
    path = os.environ.get("ELEVENVECTOR_STATISTICS_REPLAY_PATH")
    if not path:
        pytest.skip("exact retained statistics export required for genuine replay")
    rows = json.loads(Path(path).read_text())
    row = next(r for r in rows if r["provider_match_id"] == provider_id)
    body = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
    assert response_hash(body) == row["response_hash"]
    return row, body


def local_fixture(c, case, body):
    # Only fixture scaffolding is reconstructed locally. The provider statistics
    # payload below is exact, hash-verified, unmodified retained evidence.
    m = match("replay-" + uuid4().hex, datetime.fromisoformat(case["kickoff_at"]))
    m["id"] = case["provider_match_id"]
    m["homeTeam"], m["awayTeam"] = body[0]["team"], body[1]["team"]
    fid = persist_highlightly_fixture(c, m)
    bind(c, fid)
    c.execute(
        "UPDATE fixtures SET created_at=(SELECT activated_at FROM "
        "process_statistics_activation WHERE policy_version='process-statistics-v1') "
        "-interval '1 minute' WHERE id=%s",
        (fid,),
    )
    m["state"]["description"] = "Finished"
    HistoricalIngestionService(c).ingest_completed_result(
        fixture_id=fid, provider="highlightly", match=m, observed_at=datetime.now(UTC)
    )
    return fid, m


def counts(c, fid):
    return c.execute(
        "SELECT count(t.id),count(a.source_record_id) FROM team_match_statistics t "
        "LEFT JOIN historical_evidence_availability a ON a.source_domain='TEAM_STATS' "
        "AND a.source_record_id=t.id WHERE t.fixture_id=%s LIMIT 1",
        (fid,),
    ).fetchone()


@pytest.mark.parametrize("provider_id", REPLAY_IDS)
def test_exact_retained_response_to_publication_and_feq(market_connection, provider_id):
    c = market_connection
    case, body = retained_case(provider_id)
    fid, m = local_fixture(c, case, body)
    teams = HistoricalIngestionService(c)._fixture_team_mappings(fid, "highlightly")
    partial = provider_id == "1298624231"
    expected = "PARTIAL" if partial else "COMPLETE"
    assert validate_statistics(body, teams)[0] == expected
    future = dict(
        m, id="future-" + uuid4().hex, date=(datetime.now(UTC) + timedelta(hours=24)).isoformat()
    )
    future["state"] = {"description": "Not started"}
    target = persist_highlightly_fixture(c, future)
    cutoff = datetime.now(UTC)
    before = operational_engine(c).build_snapshot(fixture_id=target, prediction_timestamp=cutoff)
    operational_engine(c).persist(before)
    started = time.monotonic()
    result, network = service(c, LocalTransport(body))
    elapsed = time.monotonic() - started
    measured_bytes = c.football_budget["bytes"]
    assert len(network.calls) == 1
    outcome = result["outcomes"][0]
    expected_rows = sum(len(r["statistics"]) for r in body)
    assert outcome["state"] == expected
    assert outcome["canonical_rows"] == expected_rows
    assert counts(c, fid) == (expected_rows, expected_rows)
    assert measured_bytes <= 750000 and elapsed <= 45
    from elevenvector_quantitative.football_scheduler import shared_daily_usage

    reserve = 100 - shared_daily_usage(c, datetime.now(UTC))
    assert reserve >= 20
    del c.football_budget
    available = datetime.fromisoformat(outcome["first_available_at"])
    assert available > cutoff
    assert not operational_engine(c).evidence.statistic_values((fid,), cutoff)
    assert (
        operational_engine(c)
        .build_snapshot(fixture_id=target, prediction_timestamp=cutoff)
        .content_hash
        == before.content_hash
    )
    after = operational_engine(c).build_snapshot(
        fixture_id=target, prediction_timestamp=datetime.now(UTC)
    )
    eligible = operational_engine(c).evidence.statistic_values((fid,), datetime.now(UTC))
    assert len(eligible) == (16 if partial else (42 if expected_rows in {78, 80} else 38))
    for side in ("home", "away"):
        # A single genuine observation must not bypass minimum sample quality.
        assert after.features[side]["process.shots_on_target_for"].value is None
        assert after.features[side]["process.possession_share"].value is None
        assert after.features[side]["process.key_passes_for"].value is None
        assert after.feq_inputs[side]["team_process"]["value"] == 0
    old_rows = c.execute(
        "SELECT content_hash FROM feature_snapshots WHERE fixture_id=%s LIMIT 1", (target,)
    ).fetchall()
    assert old_rows == [(before.content_hash,)]
    ingester = HistoricalIngestionService(c)
    assert (
        ingester.ingest_completed_statistics(
            fixture_id=fid,
            provider="highlightly",
            provider_fixture_id=provider_id,
            statistics_payload=body,
            observed_at=datetime.now(UTC),
            durable_availability=True,
        )
        == 0
    )
    assert ingester.publish_completed_statistics(fid) == available
    assert counts(c, fid) == (expected_rows, expected_rows)
    assert c.execute("SELECT count(id) FROM champion_assignments LIMIT 1").fetchone()[0] == 0
    metric = {
        "provider_id": provider_id,
        "hash": case["response_hash"],
        "rows": expected_rows,
        "outcome": expected,
        "bytes": measured_bytes,
        "runtime": elapsed,
        "calls": len(network.calls),
        "reserve": reserve,
        "feq_before": ShadowService._product_feq(before.feq_inputs),
        "feq_after": ShadowService._product_feq(after.feq_inputs),
    }
    print("RETAINED_REPLAY", json.dumps(metric))


@pytest.mark.parametrize("count", [32, 38, 39, 40, MAX_STATISTICS_PER_TEAM])
def test_bounded_atomic_publication_and_duplicate_hashes(market_connection, count, monkeypatch):
    c = market_connection
    fid, m = completed(c)
    original = HistoricalIngestionService.publish_completed_statistics
    publication_durations = []

    def measured_publication(self, fixture_id):
        started = time.monotonic()
        result = original(self, fixture_id)
        publication_durations.append(time.monotonic() - started)
        return result

    monkeypatch.setattr(
        HistoricalIngestionService, "publish_completed_statistics", measured_publication
    )
    body = statistics_body(count)
    for row, key in zip(body, ("homeTeam", "awayTeam"), strict=True):
        row["team"]["id"] = m[key]["id"]
    result, _ = service(c, LocalTransport(body))
    assert result["outcomes"][0]["canonical_rows"] == count * 2
    assert counts(c, fid) == (count * 2, count * 2)
    assert c.football_budget["bytes"] <= 750000
    assert max(publication_durations) <= 45
    print("CARDINALITY_BOUND", count, c.football_budget["bytes"], max(publication_durations))
    # Equal values/labels retain deterministic hashes; the completed scheduler
    # obligation does not generate another provider request.
    wire = LocalTransport(body)
    assert service(c, wire)[0]["state"] == "NO_WORK"
    assert not wire.requests


def test_publication_failure_rolls_back_entire_fixture(market_connection, monkeypatch):
    c = market_connection
    fid, m = completed(c)
    body = statistics_body(40)
    for row, key in zip(body, ("homeTeam", "awayTeam"), strict=True):
        row["team"]["id"] = m[key]["id"]
    original = HistoricalIngestionService._persist_historical_availability
    calls = 0

    def fail_late(self, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 70:
            raise RuntimeError("qualification publication interruption")
        return original(self, **kwargs)

    monkeypatch.setattr(HistoricalIngestionService, "_persist_historical_availability", fail_late)
    wire = LocalTransport(body)
    with pytest.raises(RuntimeError, match="publication interruption"):
        service(c, wire)
    assert counts(c, fid) == (80, 0)
    assert operational_engine(c).evidence.statistic_values((fid,), datetime.now(UTC)) == {}
    monkeypatch.setattr(HistoricalIngestionService, "_persist_historical_availability", original)
    # Existing governed restart/cooldown; immutable intent is not a completion.
    assert service(c, wire)[0]["state"] == "NO_WORK"
    c.execute(
        "UPDATE process_statistics_work SET retry_after=clock_timestamp() WHERE fixture_id=%s",
        (fid,),
    )
    recovered, _ = service(c, wire)
    assert recovered["outcomes"][0]["state"] == "COMPLETE"
    assert counts(c, fid) == (80, 80)
    assert len(wire.requests) == 1
    with pytest.raises(errors.RaiseException, match="immutable"):
        c.execute("DELETE FROM historical_evidence_availability WHERE fixture_id=%s", (fid,))


def test_publication_overflow_remains_bounded_and_atomic(market_connection):
    c = market_connection
    fid, m = completed(c)
    # An independently staged oversized backlog must not publish a prefix.
    body = statistics_body(MAX_STATISTICS_PER_TEAM + 1)
    for row, key in zip(body, ("homeTeam", "awayTeam"), strict=True):
        row["team"]["id"] = m[key]["id"]
    assert (
        validate_statistics(
            body, HistoricalIngestionService(c)._fixture_team_mappings(fid, "highlightly")
        )[0]
        == "INVALID_SCHEMA"
    )
    ingester = HistoricalIngestionService(c)
    assert (
        ingester.ingest_completed_statistics(
            fixture_id=fid,
            provider="highlightly",
            provider_fixture_id=m["id"],
            statistics_payload=body,
            observed_at=datetime.now(UTC),
            durable_availability=True,
        )
        == MAX_UNPUBLISHED_STATISTICS_ROWS + 2
    )
    with pytest.raises(ValueError, match="STATISTICS_PUBLICATION_BOUND_EXCEEDED"):
        ingester.publish_completed_statistics(fid)
    assert counts(c, fid) == (130, 0)


def test_oversized_provider_response_is_terminal_without_insertion(market_connection):
    c = market_connection
    fid, m = completed(c)
    body = statistics_body(MAX_STATISTICS_PER_TEAM + 1)
    for row, key in zip(body, ("homeTeam", "awayTeam"), strict=True):
        row["team"]["id"] = m[key]["id"]
    result, _ = service(c, LocalTransport(body))
    assert result["outcomes"][0]["state"] == "INVALID_SCHEMA"
    assert counts(c, fid) == (0, 0)
    assert c.execute(
        "SELECT state,attempts FROM process_statistics_work WHERE fixture_id=%s LIMIT 1", (fid,)
    ).fetchone() == ("TERMINAL", 1)


def test_observation_transaction_rolls_back_and_restart_reuses_response(
    market_connection, monkeypatch
):
    c = market_connection
    fid, m = completed(c)
    body = statistics_body(40)
    for row, key in zip(body, ("homeTeam", "awayTeam"), strict=True):
        row["team"]["id"] = m[key]["id"]
    original = HistoricalIngestionService._persist_statistics

    def fail_after_insertion(self, *args, **kwargs):
        original(self, *args, **kwargs)
        raise RuntimeError("qualification before observation commit")

    monkeypatch.setattr(HistoricalIngestionService, "_persist_statistics", fail_after_insertion)
    wire = LocalTransport(body)
    with pytest.raises(RuntimeError, match="before observation commit"):
        service(c, wire)
    assert counts(c, fid) == (0, 0)
    monkeypatch.setattr(HistoricalIngestionService, "_persist_statistics", original)
    assert service(c, wire)[0]["state"] == "NO_WORK"
    c.execute(
        "UPDATE process_statistics_work SET retry_after=clock_timestamp() WHERE fixture_id=%s",
        (fid,),
    )
    result, _ = service(c, wire)
    assert result["outcomes"][0]["state"] == "COMPLETE"
    assert counts(c, fid) == (80, 80)
    assert len(wire.requests) == 1


def test_maximum_cardinality_scheduler_fairness(market_connection, monkeypatch):
    import test_process_statistics_database as statistics_tests

    def rich_payload(m, *, partial=False):
        body = statistics_body(MAX_STATISTICS_PER_TEAM)
        for row, key in zip(body, ("homeTeam", "awayTeam"), strict=True):
            row["team"]["id"] = m[key]["id"]
        return body

    monkeypatch.setattr(statistics_tests, "payload", rich_payload)
    # Reuse the 104-completion/feature/decision/market/lifecycle backlog oracle
    # with maximum accepted row work instead of its original three-stat body.
    statistics_tests.test_production_shaped_104_completions_preserve_other_phases(
        market_connection, monkeypatch
    )


def test_genuine_statistics_feq_contribution_with_control_history(market_connection):
    """Controlled local canonical history, then ONE unmodified genuine response.

    Controls are explicitly synthetic DB rows, never provider responses or
    Production evidence. No model thresholds or feature weights are patched.
    """
    from copy import deepcopy

    from elevenvector_quantitative.ingestion import HIGHLIGHTLY_NORMALIZER_VERSION

    c = market_connection
    case, body = retained_case("1348349012")
    fid, m = local_fixture(c, case, body)
    ingester = HistoricalIngestionService(c)
    for index in (1, 2):
        control = deepcopy(m)
        control["id"] = f"m145-control-{index}"
        control["date"] = (
            datetime.fromisoformat(case["kickoff_at"]) - timedelta(days=index)
        ).isoformat()
        prior = persist_highlightly_fixture(c, control)
        ingester.ingest_completed_result(
            fixture_id=prior,
            provider="highlightly",
            match=control,
            observed_at=datetime.now(UTC) - timedelta(hours=1),
        )
        home, away = c.execute(
            "SELECT home_team_id,away_team_id FROM fixtures WHERE id=%s LIMIT 1",
            (prior,),
        ).fetchone()
        for team in (home, away):
            for key, value in (("shots_on_target", 1), ("possession", 0.2), ("key_passes", 1)):
                # An explicit local canonical control, not a fabricated API body.
                c.execute(
                    "INSERT INTO team_match_statistics(fixture_id,team_id,canonical_stat_key,"
                    "provider_stat_name,numeric_value,provider,provider_fixture_id,observed_at,"
                    "methodology_version,content_hash) VALUES(%s,%s,%s,%s,%s,"
                    "'qualification-control',%s,%s,%s,%s)",
                    (
                        prior,
                        team,
                        key,
                        key,
                        value,
                        control["id"],
                        datetime.now(UTC) - timedelta(hours=1),
                        HIGHLIGHTLY_NORMALIZER_VERSION,
                        f"control-{index}-{team}-{key}",
                    ),
                )
    future = deepcopy(m)
    future["id"] = "future-" + uuid4().hex
    future["date"] = (datetime.now(UTC) + timedelta(hours=24)).isoformat()
    future["state"] = {"description": "Not started"}
    target = persist_highlightly_fixture(c, future)
    cutoff = datetime.now(UTC)
    before = operational_engine(c).build_snapshot(fixture_id=target, prediction_timestamp=cutoff)
    operational_engine(c).persist(before)
    assert service(c, LocalTransport(body))[0]["outcomes"][0]["canonical_rows"] == 80
    del c.football_budget
    after = operational_engine(c).build_snapshot(
        fixture_id=target, prediction_timestamp=datetime.now(UTC)
    )
    for side in ("home", "away"):
        assert 1 < after.features[side]["process.shots_on_target_for"].value < 5
        assert 0.2 < after.features[side]["process.possession_share"].value < 0.5
        assert 1 < after.features[side]["process.key_passes_for"].value < 15
        assert after.feq_inputs[side]["team_process"]["value"] == 100
    assert ShadowService._product_feq(after.feq_inputs) > ShadowService._product_feq(
        before.feq_inputs
    )
    assert (
        operational_engine(c)
        .build_snapshot(fixture_id=target, prediction_timestamp=cutoff)
        .content_hash
        == before.content_hash
    )
    assert counts(c, fid) == (80, 80)
    print(
        "CONTROLLED_FEQ",
        ShadowService._product_feq(before.feq_inputs),
        ShadowService._product_feq(after.feq_inputs),
    )
