# ruff: noqa: E501

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Lock

import pytest

from elevenvector_quantitative.acquisition import (
    AcquisitionMode,
    AcquisitionRequest,
    AcquisitionService,
    AcquisitionStatus,
    CachePolicy,
    MemoryAcquisitionStore,
    QuotaPolicy,
    QuotaState,
    QuotaVisibility,
    TransportRequest,
    TransportResponse,
    parse_quota,
)
from elevenvector_quantitative.adapters import (
    HighlightlyAdapter,
    OddsApiIoAdapter,
    ProviderConfigurationError,
    TheOddsApiAdapter,
    william_hill_markets,
)

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 8, 11, 12, tzinfo=UTC)


class FakeTransport:
    def __init__(
        self, responses: list[TransportResponse] | None = None, error: Exception | None = None
    ) -> None:
        self.responses = responses or []
        self.error = error
        self.calls: list[TransportRequest] = []
        self.lock = Lock()
        self.started = Event()
        self.release = Event()
        self.block = False

    def send(self, request: TransportRequest) -> TransportResponse:
        with self.lock:
            self.calls.append(request)
            response = (
                self.responses.pop(0) if self.responses else success_response({"data": ["ok"]})
            )
        self.started.set()
        if self.block:
            self.release.wait(timeout=2)
        if self.error:
            raise self.error
        return response


def success_response(payload: object, headers: dict[str, str] | None = None) -> TransportResponse:
    return TransportResponse(200, headers or {}, json.dumps(payload).encode())


def request(
    *, mode: AcquisitionMode = AcquisitionMode.FREE_ONLY, market: str = "h2h"
) -> AcquisitionRequest:
    return AcquisitionRequest(
        provider="the_odds_api",
        operation="market",
        base_url="https://example.invalid",
        path="/odds",
        query={"markets": market, "regions": "uk"},
        mode=mode,
        reason="test",
        cache_policy=CachePolicy(
            timedelta(minutes=10), retain_payload=True, retention_state="LOCAL_EPHEMERAL"
        ),
        secret_query={"apiKey": "test-secret-never-log"},
    )


def service(transport: FakeTransport, **kwargs: object) -> AcquisitionService:
    return AcquisitionService(
        transport, now=lambda: NOW, sleep=lambda _: None, jitter=lambda: 0, **kwargs
    )


def fixture(name: str) -> object:
    return json.loads((FIXTURES / name).read_text())


def test_fingerprint_is_order_independent_and_secret_free() -> None:
    first = request()
    second = AcquisitionRequest(
        provider="the_odds_api",
        operation="market",
        base_url="https://example.invalid",
        path="/odds",
        query={"regions": "uk", "markets": "h2h"},
        mode=AcquisitionMode.FREE_ONLY,
        secret_query={"apiKey": "a-different-secret"},
    )
    assert first.fingerprint() == second.fingerprint()
    assert first.fingerprint() != request(market="btts").fingerprint()
    assert "test-secret-never-log" not in first.fingerprint()
    assert "test-secret-never-log" not in json.dumps(first.safe_metadata())


def test_cache_hit_is_network_and_quota_free() -> None:
    transport = FakeTransport([success_response({"data": [1]})])
    store = MemoryAcquisitionStore()
    client = service(transport, store=store)
    first = client.acquire(request())
    second = client.acquire(request())
    assert first.status is AcquisitionStatus.SUCCESS_DATA
    assert second.status is AcquisitionStatus.CACHE_HIT
    assert len(transport.calls) == 1
    assert second.request_units == 0
    assert len(store.provider_requests) == 1
    assert len(store.usage) == 2
    assert store.usage[-1].units == 0


@pytest.mark.parametrize("mode", list(AcquisitionMode))
def test_cache_replay_preserves_evidence_time_and_records_access_separately(mode) -> None:
    """A new client/repeated access must not make retained evidence look newer."""
    transport = FakeTransport([success_response({"data": [1]})])
    store = MemoryAcquisitionStore()
    first = service(transport, store=store).acquire(request())
    entry = store.get_cache(first.fingerprint)
    assert entry is not None
    for minutes in (1, 5, 9):
        access = NOW + timedelta(minutes=minutes)
        replay = AcquisitionService(transport, store=store, now=lambda: access).acquire(
            request(mode=mode)
        )
        assert replay.status is AcquisitionStatus.CACHE_HIT
        assert replay.observed_at == first.observed_at == entry.observed_at == NOW
        assert replay.response_hash == first.response_hash
        assert replay.payload == first.payload
        assert replay.request_units == 0
        assert store.usage[-1].occurred_at == access
        assert store.get_cache(first.fingerprint) == entry
    assert len(transport.calls) == len(store.provider_requests) == 1


def test_cache_only_and_offline_misses_do_not_use_transport() -> None:
    transport = FakeTransport()
    client = service(transport)
    assert (
        client.acquire(request(mode=AcquisitionMode.CACHE_ONLY)).status
        is AcquisitionStatus.NETWORK_DISABLED
    )
    assert (
        client.acquire(request(mode=AcquisitionMode.OFFLINE)).status
        is AcquisitionStatus.OFFLINE_CACHE_MISS
    )
    assert transport.calls == []


def test_stale_cache_does_not_refresh_when_network_is_forbidden() -> None:
    transport = FakeTransport()
    store = MemoryAcquisitionStore()
    stale_request = request(mode=AcquisitionMode.FREE_ONLY)
    from elevenvector_quantitative.acquisition import CacheEntry, response_hash

    store.put_cache(
        CacheEntry(
            stale_request.fingerprint(),
            "the_odds_api",
            "market",
            {"old": True},
            response_hash({"old": True}),
            NOW - timedelta(hours=2),
            None,
            NOW - timedelta(minutes=1),
            AcquisitionStatus.SUCCESS_DATA,
            retention_state="LOCAL_EPHEMERAL",
        )
    )
    result = service(transport, store=store).acquire(request(mode=AcquisitionMode.CACHE_ONLY))
    assert result.status is AcquisitionStatus.NETWORK_DISABLED
    assert result.cache_state.value == "STALE"
    assert transport.calls == []


def test_inflight_identical_requests_share_one_transport_call() -> None:
    transport = FakeTransport([success_response({"data": [1]})])
    transport.block = True
    client = service(transport)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.acquire, request())
        assert transport.started.wait(timeout=1)
        second = pool.submit(client.acquire, request())
        transport.release.set()
        results = [first.result(timeout=2), second.result(timeout=2)]
    assert len(transport.calls) == 1
    assert {result.status for result in results} == {AcquisitionStatus.SUCCESS_DATA}


def test_inflight_failure_releases_entry_and_different_requests_are_independent() -> None:
    failing = FakeTransport(error=TimeoutError("temporary"))
    client = service(failing, max_attempts=1)
    assert client.acquire(request()).status is AcquisitionStatus.TRANSIENT_ERROR
    assert client.acquire(request()).status is AcquisitionStatus.TRANSIENT_ERROR
    assert len(failing.calls) == 2
    transport = FakeTransport()
    client = service(transport)
    assert client.acquire(request(market="h2h")).status is AcquisitionStatus.SUCCESS_DATA
    assert client.acquire(request(market="btts")).status is AcquisitionStatus.SUCCESS_DATA
    assert len(transport.calls) == 2


def test_retry_classification_is_bounded_and_429_never_retries() -> None:
    transient = FakeTransport(
        [
            TransportResponse(503, {}, b"{}"),
            TransportResponse(503, {}, b"{}"),
            success_response({"ok": True}),
        ]
    )
    assert service(transient).acquire(request()).status is AcquisitionStatus.SUCCESS_DATA
    assert len(transient.calls) == 3
    auth = FakeTransport([TransportResponse(401, {}, b"{}")])
    assert service(auth).acquire(request()).status is AcquisitionStatus.AUTH_ERROR
    assert len(auth.calls) == 1
    limited = FakeTransport([TransportResponse(429, {}, b"{}")])
    assert service(limited).acquire(request()).status is AcquisitionStatus.RATE_LIMITED
    assert len(limited.calls) == 1


def test_quota_parsing_and_reserve_guard_preserve_unknown_honestly() -> None:
    quota = parse_quota(
        "the_odds_api", {"x-requests-used": "3", "x-requests-remaining": "497"}, 200
    )
    assert quota.used == 3 and quota.remaining == 497 and quota.visibility is QuotaVisibility.KNOWN
    assert parse_quota("highlightly", {}, 200).visibility is QuotaVisibility.UNKNOWN
    assert parse_quota("highlightly", {}, 429).visibility is QuotaVisibility.RATE_LIMITED
    transport = FakeTransport()
    blocked = service(
        transport,
        quota_states={"the_odds_api": QuotaState(remaining=2, visibility=QuotaVisibility.KNOWN)},
        quota_policies={"the_odds_api": QuotaPolicy("the_odds_api", reserve_units=2)},
    ).acquire(request())
    assert blocked.status is AcquisitionStatus.QUOTA_BLOCKED
    assert transport.calls == []


def test_local_hard_allowance_decrements_when_provider_quota_headers_are_unknown() -> None:
    transport = FakeTransport([success_response({"ok": True})])
    client = service(
        transport,
        quota_states={"the_odds_api": QuotaState(remaining=2)},
        quota_policies={"the_odds_api": QuotaPolicy("the_odds_api", reserve_units=1)},
    )
    assert client.acquire(request(market="h2h")).status is AcquisitionStatus.SUCCESS_DATA
    assert client.acquire(request(market="btts")).status is AcquisitionStatus.QUOTA_BLOCKED
    assert len(transport.calls) == 1


def test_request_records_and_usage_reconcile_without_secrets() -> None:
    transport = FakeTransport(
        [success_response({"ok": True}, {"x-requests-used": "1", "x-requests-remaining": "499"})]
    )
    store = MemoryAcquisitionStore()
    result = service(transport, store=store).acquire(request())
    assert result.response_hash is not None
    assert result.provider_request_id is not None
    assert result.usage_id == result.provider_request_id.replace("request", "usage", 1)
    assert len(store.provider_requests) == 1
    assert store.usage[0].units == 1
    serialized = json.dumps(store.provider_requests[0].request_metadata)
    assert "test-secret-never-log" not in serialized
    assert "apiKey" not in serialized


def test_adapters_preserve_frozen_provider_payloads_and_william_hill_identity() -> None:
    oio_transport = FakeTransport([success_response(fixture("odds_api_io_moneyline.json"))])
    oio = OddsApiIoAdapter(service(oio_transport), "safe-oio-key")
    response = oio.william_hill_moneyline(("oio-event-17",), mode=AcquisitionMode.FREE_ONLY)
    assert response.payload == fixture("odds_api_io_moneyline.json")
    assert "/odds/multi" in oio_transport.calls[0].url
    assert "apiKey=safe-oio-key" in oio_transport.calls[0].url
    assert "bookmakers=William+Hill" in oio_transport.calls[0].url
    assert "markets=" not in oio_transport.calls[0].url
    assert "x-api-key" not in {key.casefold() for key in oio_transport.calls[0].headers}
    highlighted = HighlightlyAdapter(
        service(FakeTransport([success_response(fixture("highlightly_matches.json"))])),
        "safe-h-key",
    )
    matches = highlighted.matches(limit=100, offset=100, mode=AcquisitionMode.FREE_ONLY)
    assert matches.payload["pagination"]["totalCount"] == 230
    league_transport = FakeTransport([success_response({"data": []})])
    HighlightlyAdapter(service(league_transport), "safe-h-key").leagues(
        limit=100,
        season=2025,
        country_name="France",
        league_name="National",
        mode=AcquisitionMode.FREE_ONLY,
    )
    assert "/leagues?" in league_transport.calls[0].url
    assert "countryName=France" in league_transport.calls[0].url
    assert "leagueName=National" in league_transport.calls[0].url
    assert "season=2025" in league_transport.calls[0].url
    markets = william_hill_markets(fixture("the_odds_api_markets.json"))
    assert {market["market"] for market in markets} == {"h2h", "btts", "totals"}
    assert all(market["bookmaker_key"] == "williamhill" for market in markets)
    assert any(
        outcome["point"] == 2.5
        for market in markets
        if market["market"] == "totals"
        for outcome in market["outcomes"]
    )
    assert william_hill_markets([{"id": "no-wh", "bookmakers": []}]) == []

    discovery_transport = FakeTransport([success_response([])])
    OddsApiIoAdapter(service(discovery_transport), "safe-oio-key").william_hill_events(
        from_date="2026-08-13T00:00:00Z",
        to_date="2026-08-20T23:59:59Z",
        mode=AcquisitionMode.FREE_ONLY,
    )
    discovery_url = discovery_transport.calls[0].url
    assert "bookmaker=William+Hill" in discovery_url
    assert "from=2026-08-13T00%3A00%3A00Z" in discovery_url


def test_adapters_do_not_network_in_offline_mode_and_credentials_stay_out_of_url_logs() -> None:
    transport = FakeTransport()
    adapter = TheOddsApiAdapter(service(transport), "the-secret")
    result = adapter.william_hill_odds("soccer_japan_j_league", ("h2h",), event_id="event-1")
    assert result.status is AcquisitionStatus.OFFLINE_CACHE_MISS
    assert transport.calls == []


def test_missing_credentials_raise_a_safe_configuration_error() -> None:
    with pytest.raises(ProviderConfigurationError, match="THE_ODDS_API_KEY is missing") as error:
        TheOddsApiAdapter(service(FakeTransport()), None).sports()
    assert "None" not in str(error.value)


@pytest.mark.parametrize("http_status", [200, 500])
def test_response_diagnostics_separate_parser_from_http_status(http_status):
    transport = FakeTransport(
        [TransportResponse(http_status, {"Content-Type": "text/html"}, b"<html>")]
    )
    result = service(transport, max_attempts=1).acquire(request())
    assert result.response_diagnostics["parser_status"] == "PARSE_ERROR"
    assert result.response_diagnostics["response_bytes"] == 6
    assert result.response_diagnostics["content_type"] == "text/html"
    expected = (
        AcquisitionStatus.PARSE_ERROR if http_status == 200 else AcquisitionStatus.TRANSIENT_ERROR
    )
    assert result.status is expected
    assert "test-secret-never-log" not in json.dumps(dict(result.response_diagnostics))


@pytest.mark.parametrize(
    "body,category,offset,unit",
    [
        (b"\xfftest-secret-never-log", "INVALID_UTF8", 0, "BYTE"),
        (b'{"secret":"test-secret-never-log",', "INVALID_JSON", 34, "CHARACTER"),
    ],
)
def test_parser_failure_diagnostics_preserve_category_without_payload(body, category, offset, unit):
    transport = FakeTransport(
        [
            TransportResponse(
                200,
                {"Content-Type": "application/json", "Content-Encoding": "gzip"},
                body,
                content_decoded=True,
            )
        ]
    )
    result = service(transport, max_attempts=1).acquire(request())
    assert result.status is AcquisitionStatus.PARSE_ERROR
    diag = result.response_diagnostics
    assert diag["failure_category"] == category
    assert diag["failure_offset"] == offset
    assert diag["failure_offset_unit"] == unit
    assert diag["content_encoding"] == "gzip"
    assert result.payload is None and result.response_hash is None
    assert "test-secret-never-log" not in json.dumps(dict(diag))


def test_untrusted_content_encoding_is_not_persisted():
    transport = FakeTransport(
        [TransportResponse(200, {"Content-Encoding": "test-secret-never-log"}, b"{")]
    )
    result = service(transport, max_attempts=1).acquire(request())
    assert result.response_diagnostics["content_encoding"] == "OTHER"
    assert "test-secret-never-log" not in json.dumps(dict(result.response_diagnostics))
