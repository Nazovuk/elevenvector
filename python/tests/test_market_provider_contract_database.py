"""Synthetic qualification of the published Odds-API.io v3 schema, never live evidence.

Schema authority: https://docs.odds-api.io/api-reference/openapi.json
and https://docs.odds-api.io/guides/fetching-odds (audited 2026-10-10).
"""

import gzip
import json
import time
from datetime import UTC, datetime, timedelta

import pytest
from test_market_discovery_outcomes_database import latest
from test_market_phase_admission_database import LocalQuotes, prepare, run
from test_market_phase_admission_database import market_connection as isolated_connection

from elevenvector_quantitative import football_scheduler as s
from elevenvector_quantitative.acquisition import TransportResponse
from elevenvector_quantitative.scheduler_budget import start_budget

pytestmark = pytest.mark.database
market_connection = isolated_connection


class DocumentedResponses(LocalQuotes):
    def __init__(self, c, target, mode):
        super().__init__(c, target)
        self.mode = mode
        self.gzip = False

    def send(self, request):
        self.calls.append(request.url)
        event = {
            "id": 123456,
            "home": self.home,
            "away": self.away,
            "date": self.kickoff.isoformat(),
            "league": {"name": "England - Championship", "slug": "england-championship"},
            "sport": {"name": "Football", "slug": "football"},
            "status": "pending",
        }
        if "/events" in request.url:
            data = [event]
        else:
            event["bookmakers"] = {
                "William Hill" if self.mode == "valid" else "Other Bookmaker": [
                    {
                        "name": "ML",
                        "updatedAt": datetime.now(UTC).isoformat(),
                        "odds": [{"home": "2.10", "draw": "3.20", "away": "3.70"}],
                    }
                ]
            }
            data = [event]
        body = json.dumps(data).encode()
        return TransportResponse(
            200,
            {
                "Content-Type": "application/json",
                "Content-Encoding": "gzip" if self.gzip else "identity",
            },
            gzip.compress(body) if self.gzip else body,
        )


@pytest.mark.parametrize("mode", ["valid", "missing_wh"])
@pytest.mark.parametrize("compressed", [False, True])
def test_documented_arrays_preserve_wh_identity_and_downstream(
    market_connection, monkeypatch, mode, compressed
):
    c = market_connection
    target = prepare(c, monkeypatch)
    transport = DocumentedResponses(c, target, mode)
    transport.gzip = compressed
    result = run(c, transport)
    assert result["state"] != "FAILED", result
    assert len(transport.calls) == 2
    assert latest(c, target)[0] == ("SUCCESS" if mode == "valid" else "NO_QUOTE")
    assert c.execute(
        "SELECT count(*) FROM market_quote_observations WHERE fixture_id=%s", (target,)
    ).fetchone() == (3 if mode == "valid" else 0,)
    if mode != "valid":
        assert c.execute(
            "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
        ).fetchone() == (0,)
        return
    snapshot = c.execute(
        "SELECT id,bookmaker,provider_event_id,fair_probabilities FROM market_snapshots "
        "WHERE fixture_id=%s LIMIT 1",
        (target,),
    ).fetchone()
    assert snapshot[1:3] == ("WILLIAM_HILL", "123456")
    assert len(snapshot[3]) == 3 and abs(sum(snapshot[3].values()) - 1) < 1e-9
    start_budget(c, time.monotonic() + 40)
    c.football_budget["phase"] = "decision"
    decisions = s.materialize_decisions(c, datetime.now(UTC) + timedelta(seconds=1))
    assert decisions["snapshots_inserted"] == 3
    rows = c.execute(
        "SELECT state,baq,baq_components,reason_codes,market_fair_probability,offered_odds "
        "FROM decision_snapshots WHERE fixture_id=%s AND market_intelligence_snapshot_id "
        "IS NOT NULL ORDER BY outcome LIMIT 3",
        (target,),
    ).fetchall()
    assert len(rows) == 3
    assert all(row[0] != "PASS_MARKET" and row[1] is not None and len(row[2]) == 6 for row in rows)
    assert all(row[3] and row[4] is not None and row[5] is not None for row in rows)
    # Repeated acquisition cannot create a duplicate completed quote/snapshot.
    before = len(transport.calls)
    run(c, transport)
    assert len(transport.calls) == before
    assert c.execute(
        "SELECT count(*) FROM market_snapshots WHERE fixture_id=%s", (target,)
    ).fetchone() == (1,)


@pytest.mark.parametrize(
    ("body", "category", "unit"),
    [
        (b"\xffsecret-never-persist", "INVALID_UTF8", "BYTE"),
        (b'{"secret":"secret-never-persist",', "INVALID_JSON", "CHARACTER"),
    ],
)
def test_parse_failure_diagnostics_are_durable_without_body(
    market_connection, monkeypatch, body, category, unit
):
    c = market_connection
    target = prepare(c, monkeypatch)

    class Malformed(DocumentedResponses):
        def send(self, request):
            self.calls.append(request.url)
            return TransportResponse(200, {"Content-Type": "application/json"}, body)

    result = run(c, Malformed(c, target, "valid"))
    assert result["state"] != "FAILED", result
    outcome, reason = latest(c, target)[:2]
    assert (outcome, reason) == ("RETRYABLE_FAILURE", "RESPONSE_PARSE_FAILURE")
    detail = c.execute(
        "SELECT detail FROM football_market_attempt_outcomes WHERE fixture_id=%s LIMIT 1",
        (target,),
    ).fetchone()[0]
    diagnostics = detail["response_diagnostics"]
    assert diagnostics["failure_category"] == category
    assert diagnostics["failure_offset_unit"] == unit
    assert isinstance(diagnostics["failure_offset"], int)
    assert diagnostics["response_bytes"] == len(body)
    assert detail["http_status"] == 200
    assert detail["response_hash"] is None
    assert "secret-never-persist" not in json.dumps(detail)
    persisted = c.execute(
        "SELECT request_metadata->'response_diagnostics' FROM provider_requests "
        "WHERE provider='odds_api_io' AND request_fingerprint=%s "
        "ORDER BY requested_at DESC LIMIT 1",
        (detail["request_fingerprint"],),
    ).fetchone()[0]
    assert persisted == diagnostics
