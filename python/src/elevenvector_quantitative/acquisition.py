"""Offline-first, provider-neutral external acquisition boundary for M2.

Adapters construct requests, but this module is the only place that is allowed
to use an HTTP transport.  It deliberately stores neither credentials nor a
credential-bearing URL in cache or audit records.
"""
# ruff: noqa: E501

from __future__ import annotations

import hashlib
import json
import random
import time
import zlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import Event, Lock
from typing import Any, Protocol
from urllib.parse import urlencode, urlsplit

FINGERPRINT_VERSION = "acquisition-fingerprint-v1.0.0"
ENVELOPE_SCHEMA_VERSION = "acquisition-envelope-v1.2.0"
DEFAULT_USER_AGENT = "ElevenVector/0.1 acquisition"
MAX_ENTITY_BYTES = 750_000


class ContentDecodingError(Exception):
    """Only allowlisted categories cross the persistence boundary."""


class AcquisitionMode(StrEnum):
    OFFLINE = "OFFLINE"
    CACHE_ONLY = "CACHE_ONLY"
    FREE_ONLY = "FREE_ONLY"
    LIVE_ALLOWED = "LIVE_ALLOWED"


class AcquisitionStatus(StrEnum):
    SUCCESS_DATA = "SUCCESS_DATA"
    SUCCESS_EMPTY = "SUCCESS_EMPTY"
    CACHE_HIT = "CACHE_HIT"
    OFFLINE_CACHE_MISS = "OFFLINE_CACHE_MISS"
    AUTH_ERROR = "AUTH_ERROR"
    INVALID_REQUEST = "INVALID_REQUEST"
    NOT_FOUND = "NOT_FOUND"
    RATE_LIMITED = "RATE_LIMITED"
    TRANSIENT_ERROR = "TRANSIENT_ERROR"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    PARSE_ERROR = "PARSE_ERROR"
    QUOTA_BLOCKED = "QUOTA_BLOCKED"
    NETWORK_DISABLED = "NETWORK_DISABLED"


class CacheState(StrEnum):
    HIT = "HIT"
    MISS = "MISS"
    STALE = "STALE"
    BYPASSED = "BYPASSED"


class QuotaVisibility(StrEnum):
    KNOWN = "KNOWN"
    UNKNOWN = "UNKNOWN"
    RATE_LIMITED = "RATE_LIMITED"


class RequestPriority(StrEnum):
    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"


@dataclass(frozen=True)
class ProviderError:
    code: AcquisitionStatus
    message: str
    retryable: bool = False


@dataclass(frozen=True)
class QuotaState:
    remaining: int | None = None
    used: int | None = None
    limit: int | None = None
    reset_at: datetime | None = None
    visibility: QuotaVisibility = QuotaVisibility.UNKNOWN

    def safe_dict(self) -> dict[str, Any]:
        return {
            "remaining": self.remaining,
            "used": self.used,
            "limit": self.limit,
            "reset_at": self.reset_at.isoformat() if self.reset_at else None,
            "visibility": self.visibility.value,
        }


@dataclass(frozen=True)
class QuotaPolicy:
    provider: str
    reserve_units: int = 0
    pricing_version: str = "cost-policy-v1.0.0"
    allow_known_free_overage: bool = False


@dataclass(frozen=True)
class CachePolicy:
    ttl: timedelta
    retain_payload: bool = False
    retention_state: str = "NOT_RETAINED"


@dataclass(frozen=True)
class AcquisitionRequest:
    provider: str
    operation: str
    base_url: str
    path: str
    query: Mapping[str, Any] = field(default_factory=dict)
    method: str = "GET"
    api_version: str | None = None
    body: Any | None = None
    reason: str = "unspecified"
    stage: str | None = None
    fixture_id: str | None = None
    mode: AcquisitionMode = AcquisitionMode.OFFLINE
    priority: RequestPriority = RequestPriority.NORMAL
    cache_policy: CachePolicy = field(default_factory=lambda: CachePolicy(timedelta(minutes=15)))
    expected_units: int = 1
    headers: Mapping[str, str] = field(default_factory=dict)
    secret_headers: Mapping[str, str] = field(default_factory=dict, repr=False)
    secret_query: Mapping[str, str] = field(default_factory=dict, repr=False)

    def fingerprint(self) -> str:
        return request_fingerprint(self)

    def safe_metadata(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "operation": self.operation,
            "method": self.method.upper(),
            "path": self.path,
            "api_version": self.api_version,
            "query": canonicalise_value(self.query),
            "reason": self.reason,
            "stage": self.stage,
            "fixture_id": self.fixture_id,
            "fingerprint_version": FINGERPRINT_VERSION,
        }


@dataclass(frozen=True)
class TransportRequest:
    method: str
    url: str
    headers: Mapping[str, str]
    body: bytes | None
    response_byte_limit: int = MAX_ENTITY_BYTES


@dataclass(frozen=True)
class TransportResponse:
    status_code: int
    headers: Mapping[str, str]
    body: bytes
    # Clients which decode HTTP entities must explicitly declare it. Headers
    # alone cannot tell whether entity bytes have already been decoded.
    content_decoded: bool = False
    raw_bytes: int | None = None
    decoded_bytes: int = 0
    decoding_failure: str | None = None


def decode_http_entity(response: TransportResponse, limit: int = MAX_ENTITY_BYTES):
    """Bound allocation before UTF-8/JSON; never retain failed entity bytes."""
    raw_bytes = response.raw_bytes if response.raw_bytes is not None else len(response.body)
    encoding = next(
        (v.strip().lower() for k, v in response.headers.items() if k.lower() == "content-encoding"),
        "identity",
    )
    failure = response.decoding_failure
    body = response.body
    decoded_bytes = response.decoded_bytes
    if failure:
        return replace(response, body=b"", raw_bytes=raw_bytes)
    if len(body) > MAX_ENTITY_BYTES:
        return replace(
            response, body=b"", raw_bytes=raw_bytes, decoding_failure="RAW_RESPONSE_LIMIT_EXCEEDED"
        )
    if encoding not in {"identity", "gzip"}:
        failure = "UNSUPPORTED_CONTENT_ENCODING"
    elif response.content_decoded or encoding == "identity":
        decoded_bytes = len(body)
        if decoded_bytes > limit:
            failure = "DECOMPRESSION_LIMIT_EXCEEDED"
    else:
        # zlib's max_length bounds output allocation even for a gzip bomb.
        # Support concatenated gzip members, validating every CRC/trailer.
        pieces = []
        pending = body
        decoded_bytes = 0
        while pending:
            decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
            try:
                piece = decoder.decompress(pending, max(1, limit - decoded_bytes + 1))
            except zlib.error:
                failure = "INVALID_GZIP"
                break
            decoded_bytes += len(piece)
            if decoded_bytes > limit:
                failure = "DECOMPRESSION_LIMIT_EXCEEDED"
                break
            if not decoder.eof:
                failure = "TRUNCATED_GZIP"
                break
            pieces.append(piece)
            pending = decoder.unused_data
        if not body:
            failure = "TRUNCATED_GZIP"
        body = b"".join(pieces) if not failure else b""
    return replace(
        response,
        body=b"" if failure else body,
        content_decoded=True,
        raw_bytes=raw_bytes,
        decoded_bytes=decoded_bytes,
        decoding_failure=failure,
    )


class HttpTransport(Protocol):
    def send(self, request: TransportRequest) -> TransportResponse: ...


class UrllibTransport:
    """The sole live transport; it is instantiated but never called on import."""

    def __init__(self, *, connect_timeout_seconds: float = 5.0, read_timeout_seconds: float = 15.0):
        self.connect_timeout_seconds = connect_timeout_seconds
        self.read_timeout_seconds = read_timeout_seconds

    def send(self, request: TransportRequest) -> TransportResponse:
        """Use separate connect and socket-read timeouts without logging the URL."""
        from http.client import HTTPConnection, HTTPSConnection

        parsed = urlsplit(request.url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("transport requires an absolute HTTP(S) URL")
        connection_type = HTTPSConnection if parsed.scheme == "https" else HTTPConnection
        connection = connection_type(
            parsed.hostname, parsed.port, timeout=self.connect_timeout_seconds
        )
        target = parsed.path or "/"
        if parsed.query:
            target = f"{target}?{parsed.query}"
        try:
            connection.connect()
            if connection.sock is not None:
                connection.sock.settimeout(self.read_timeout_seconds)
            connection.request(
                request.method, target, body=request.body, headers=dict(request.headers)
            )
            response = connection.getresponse()
            body = response.read(request.response_byte_limit + 1)
            return TransportResponse(
                response.status,
                dict(response.getheaders()),
                body,
                decoding_failure=(
                    "RAW_RESPONSE_LIMIT_EXCEEDED"
                    if len(body) > request.response_byte_limit
                    else None
                ),
            )
        finally:
            connection.close()


@dataclass(frozen=True)
class CacheEntry:
    fingerprint: str
    provider: str
    operation: str
    payload: Any | None
    response_hash: str
    observed_at: datetime
    provider_updated_at: datetime | None
    expires_at: datetime
    status: AcquisitionStatus
    schema_version: str = ENVELOPE_SCHEMA_VERSION
    fingerprint_version: str = FINGERPRINT_VERSION
    retention_state: str = "NOT_RETAINED"


@dataclass(frozen=True)
class ProviderRequestRecord:
    id: str
    provider: str
    operation: str
    endpoint: str
    fingerprint: str
    request_metadata: Mapping[str, Any]
    requested_at: datetime
    completed_at: datetime | None
    http_status: int | None
    status: AcquisitionStatus
    response_hash: str | None
    quota: QuotaState


@dataclass(frozen=True)
class UsageRecord:
    id: str
    provider: str
    operation: str
    reason: str
    cache_state: CacheState
    units: int
    cost: float
    pricing_version: str
    quota_before: QuotaState
    quota_after: QuotaState
    occurred_at: datetime


@dataclass
class _InFlightOperation:
    completion: Event = field(default_factory=Event)
    result: AcquisitionResult | None = None


class AcquisitionStore(Protocol):
    def get_cache(self, fingerprint: str) -> CacheEntry | None: ...

    def put_cache(self, entry: CacheEntry) -> None: ...

    def record_provider_request(self, record: ProviderRequestRecord) -> None: ...

    def record_usage(self, record: UsageRecord) -> None: ...


class MemoryAcquisitionStore:
    """Deterministic test/local store; Postgres is used by the durable adapter."""

    def __init__(self) -> None:
        self.cache: dict[str, CacheEntry] = {}
        self.provider_requests: list[ProviderRequestRecord] = []
        self.usage: list[UsageRecord] = []

    def get_cache(self, fingerprint: str) -> CacheEntry | None:
        return self.cache.get(fingerprint)

    def put_cache(self, entry: CacheEntry) -> None:
        self.cache[entry.fingerprint] = entry

    def record_provider_request(self, record: ProviderRequestRecord) -> None:
        self.provider_requests.append(record)

    def record_usage(self, record: UsageRecord) -> None:
        self.usage.append(record)


@dataclass(frozen=True)
class AcquisitionResult:
    provider: str
    operation: str
    status: AcquisitionStatus
    payload: Any | None
    observed_at: datetime  # Original acquisition time; cache access belongs to UsageRecord.
    cache_state: CacheState
    fingerprint: str
    http_status: int | None
    quota: QuotaState
    request_units: int
    provider_request_id: str | None
    usage_id: str | None
    error: ProviderError | None = None
    provider_updated_at: datetime | None = None
    response_hash: str | None = None
    response_diagnostics: Mapping[str, Any] = field(default_factory=dict)


def canonicalise_value(value: Any) -> Any:
    """Return deterministic JSON-compatible input with order-independent mappings."""

    if isinstance(value, Mapping):
        return {str(key): canonicalise_value(value[key]) for key in sorted(value, key=str)}
    if isinstance(value, (list, tuple)):
        return [canonicalise_value(item) for item in value]
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    return value


def request_fingerprint(request: AcquisitionRequest) -> str:
    material = {
        "fingerprint_version": FINGERPRINT_VERSION,
        "provider": request.provider,
        "operation": request.operation,
        "method": request.method.upper(),
        "path": request.path,
        "api_version": request.api_version,
        "query": canonicalise_value(request.query),
        "body": canonicalise_value(request.body),
    }
    encoded = json.dumps(
        material, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def response_hash(payload: Any) -> str:
    encoded = json.dumps(
        canonicalise_value(payload), sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def redact(value: str, secrets: tuple[str, ...] = ()) -> str:
    """Remove secret values and secret query parameter values from diagnostic text."""

    result = value
    for secret in secrets:
        if secret:
            result = result.replace(secret, "[REDACTED]")
    return result


def parse_quota(provider: str, headers: Mapping[str, str], status_code: int) -> QuotaState:
    normalized = {key.lower(): value for key, value in headers.items()}
    if status_code == 429:
        return QuotaState(visibility=QuotaVisibility.RATE_LIMITED)
    if provider == "the_odds_api":
        used = _integer_header(normalized, "x-requests-used")
        remaining = _integer_header(normalized, "x-requests-remaining")
        if used is not None or remaining is not None:
            return QuotaState(used=used, remaining=remaining, visibility=QuotaVisibility.KNOWN)
    return QuotaState()


def _integer_header(headers: Mapping[str, str], name: str) -> int | None:
    raw = headers.get(name)
    try:
        return int(raw) if raw is not None else None
    except ValueError:
        return None


def _status_for_http(status_code: int, payload: Any | None) -> AcquisitionStatus:
    if 200 <= status_code < 300:
        return (
            AcquisitionStatus.SUCCESS_EMPTY
            if payload in (None, [], {})
            else AcquisitionStatus.SUCCESS_DATA
        )
    if status_code in (401, 403):
        return AcquisitionStatus.AUTH_ERROR
    if status_code == 400 or status_code == 422:
        return AcquisitionStatus.INVALID_REQUEST
    if status_code == 404:
        return AcquisitionStatus.NOT_FOUND
    if status_code == 429:
        return AcquisitionStatus.RATE_LIMITED
    if 500 <= status_code < 600:
        return AcquisitionStatus.TRANSIENT_ERROR
    return AcquisitionStatus.PROVIDER_ERROR


class AcquisitionService:
    """Enforces cache-first, mode-gated, quota-aware external acquisition."""

    def __init__(
        self,
        transport: HttpTransport,
        *,
        store: AcquisitionStore | None = None,
        quota_policies: Mapping[str, QuotaPolicy] | None = None,
        quota_states: Mapping[str, QuotaState] | None = None,
        now: Callable[[], datetime] | None = None,
        sleep: Callable[[float], None] | None = None,
        jitter: Callable[[], float] | None = None,
        max_attempts: int = 3,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least one")
        self._transport = transport
        self.store = store or MemoryAcquisitionStore()
        self._policies = dict(quota_policies or {})
        self._quota_states = dict(quota_states or {})
        self._now = now or (lambda: datetime.now(UTC))
        self._sleep = sleep or time.sleep
        self._jitter = jitter or random.random
        self._max_attempts = max_attempts
        self._inflight: dict[str, _InFlightOperation] = {}
        self._lock = Lock()
        self._sequence = 0

    def acquire(self, request: AcquisitionRequest) -> AcquisitionResult:
        fingerprint = request.fingerprint()
        with self._lock:
            existing = self._inflight.get(fingerprint)
            if existing is None:
                operation = _InFlightOperation()
                self._inflight[fingerprint] = operation
                leader = True
            else:
                operation = existing
                leader = False
        if not leader:
            operation.completion.wait()
            with self._lock:
                if operation.result is not None:
                    return operation.result
            return self._network_disabled(request, fingerprint)

        try:
            result = self._acquire_leader(request, fingerprint)
            with self._lock:
                operation.result = result
            return result
        finally:
            with self._lock:
                self._inflight.pop(fingerprint, None)
                operation.completion.set()

    def _acquire_leader(self, request: AcquisitionRequest, fingerprint: str) -> AcquisitionResult:
        now = self._now()
        cached = self.store.get_cache(fingerprint)
        if cached and cached.expires_at >= now:
            return self._cache_result(request, cached, CacheState.HIT)
        stale = cached is not None
        if request.mode in (AcquisitionMode.OFFLINE, AcquisitionMode.CACHE_ONLY):
            return self._miss_result(
                request, fingerprint, CacheState.STALE if stale else CacheState.MISS
            )
        quota_before = self._quota_states.get(request.provider, QuotaState())
        policy = self._policies.get(request.provider, QuotaPolicy(request.provider))
        if self._reserve_blocks(request, quota_before, policy):
            return self._quota_blocked(request, fingerprint, quota_before, policy)
        return self._network(request, fingerprint, quota_before, policy)

    @staticmethod
    def _reserve_blocks(
        request: AcquisitionRequest, quota: QuotaState, policy: QuotaPolicy
    ) -> bool:
        if request.priority is RequestPriority.HIGH or quota.remaining is None:
            return False
        return quota.remaining - request.expected_units < policy.reserve_units

    def _network(
        self,
        request: AcquisitionRequest,
        fingerprint: str,
        quota_before: QuotaState,
        policy: QuotaPolicy,
    ) -> AcquisitionResult:
        transport_request = self._transport_request(request)
        response: TransportResponse | None = None
        error_text: str | None = None
        for attempt in range(1, self._max_attempts + 1):
            try:
                response = self._transport.send(transport_request)
            except (TimeoutError, ConnectionError, OSError) as error:
                error_text = redact(
                    str(error),
                    tuple(request.secret_headers.values()) + tuple(request.secret_query.values()),
                )
                if attempt < self._max_attempts:
                    self._sleep((0.05 * (2 ** (attempt - 1))) + (0.01 * self._jitter()))
                    continue
                break
            if 500 <= response.status_code < 600 and attempt < self._max_attempts:
                self._sleep((0.05 * (2 ** (attempt - 1))) + (0.01 * self._jitter()))
                continue
            break

        now = self._now()
        request_id = self._next_id("request")
        usage_id = request_id.replace("request", "usage", 1)
        if response is None:
            result = AcquisitionResult(
                request.provider,
                request.operation,
                AcquisitionStatus.TRANSIENT_ERROR,
                None,
                now,
                CacheState.MISS,
                fingerprint,
                None,
                quota_before,
                0,
                request_id,
                usage_id,
                ProviderError(
                    AcquisitionStatus.TRANSIENT_ERROR, error_text or "transport failure", True
                ),
            )
            self._record_network(request, result, quota_before, policy, CacheState.MISS)
            return result
        response = decode_http_entity(response)
        parser_status = "JSON_PARSED" if response.body else "EMPTY_BODY"
        parser_failure: dict[str, Any] = {}
        try:
            if response.decoding_failure:
                raise ContentDecodingError(response.decoding_failure)
            payload = json.loads(response.body.decode("utf-8")) if response.body else None
        except (UnicodeDecodeError, json.JSONDecodeError, ContentDecodingError) as error:
            parser_status = "PARSE_ERROR"
            # Never persist exception text or body fragments: either may contain credentials.
            parser_failure = (
                {"failure_category": response.decoding_failure}
                if response.decoding_failure
                else {
                    "failure_category": (
                        "INVALID_UTF8" if isinstance(error, UnicodeDecodeError) else "INVALID_JSON"
                    ),
                    "failure_offset": error.start
                    if isinstance(error, UnicodeDecodeError)
                    else error.pos,
                    "failure_offset_unit": (
                        "BYTE" if isinstance(error, UnicodeDecodeError) else "CHARACTER"
                    ),
                }
            )
            payload = None
            status = (
                AcquisitionStatus.PARSE_ERROR
                if 200 <= response.status_code < 300
                else _status_for_http(response.status_code, None)
            )
        else:
            status = _status_for_http(response.status_code, payload)
        units = (
            request.expected_units
            if status in (AcquisitionStatus.SUCCESS_DATA, AcquisitionStatus.SUCCESS_EMPTY)
            else 0
        )
        quota_after = parse_quota(request.provider, response.headers, response.status_code)
        if quota_after.remaining is None and quota_before.remaining is not None:
            quota_after = QuotaState(
                remaining=max(0, quota_before.remaining - units),
                used=(quota_before.used or 0) + units,
                limit=quota_before.limit,
                reset_at=quota_before.reset_at,
                visibility=quota_after.visibility,
            )
        self._quota_states[request.provider] = quota_after
        digest = response_hash(payload) if payload is not None else None
        result = AcquisitionResult(
            request.provider,
            request.operation,
            status,
            payload,
            now,
            CacheState.MISS,
            fingerprint,
            response.status_code,
            quota_after,
            units,
            request_id,
            usage_id,
            None
            if status in (AcquisitionStatus.SUCCESS_DATA, AcquisitionStatus.SUCCESS_EMPTY)
            else ProviderError(
                status,
                f"provider returned HTTP {response.status_code}",
                status is AcquisitionStatus.TRANSIENT_ERROR,
            ),
            response_hash=digest,
            response_diagnostics={
                "schema_version": ENVELOPE_SCHEMA_VERSION,
                "response_bytes": response.raw_bytes,
                "decoded_response_bytes": response.decoded_bytes,
                "content_decoding": "FAILED" if response.decoding_failure else "DECODED",
                "content_type": next(
                    (
                        value.split(";", 1)[0].lower()
                        if value.split(";", 1)[0].lower()
                        in {"application/json", "text/html", "text/plain"}
                        else "OTHER"
                        for key, value in response.headers.items()
                        if key.lower() == "content-type"
                    ),
                    None,
                ),
                "parser_status": parser_status,
                "provider_status": status.value,
                "content_encoding": next(
                    (
                        value.strip().lower()
                        if value.strip().lower() in {"identity", "gzip", "deflate", "br"}
                        else "OTHER"
                        for key, value in response.headers.items()
                        if key.lower() == "content-encoding"
                    ),
                    None,
                ),
                **parser_failure,
            },
        )
        self._record_network(request, result, quota_before, policy, CacheState.MISS)
        if status in (AcquisitionStatus.SUCCESS_DATA, AcquisitionStatus.SUCCESS_EMPTY):
            self.store.put_cache(
                CacheEntry(
                    fingerprint,
                    request.provider,
                    request.operation,
                    payload if request.cache_policy.retain_payload else payload,
                    digest or response_hash(None),
                    now,
                    None,
                    now + request.cache_policy.ttl,
                    status,
                    retention_state=request.cache_policy.retention_state,
                )
            )
        return result

    def _record_network(
        self,
        request: AcquisitionRequest,
        result: AcquisitionResult,
        quota_before: QuotaState,
        policy: QuotaPolicy,
        cache_state: CacheState,
    ) -> None:
        assert result.provider_request_id is not None and result.usage_id is not None
        self.store.record_usage(
            UsageRecord(
                result.usage_id,
                request.provider,
                request.operation,
                request.reason,
                cache_state,
                result.request_units,
                0.0,
                policy.pricing_version,
                quota_before,
                result.quota,
                result.observed_at,
            )
        )
        self.store.record_provider_request(
            ProviderRequestRecord(
                result.provider_request_id,
                request.provider,
                request.operation,
                request.path,
                result.fingerprint,
                {
                    **request.safe_metadata(),
                    "response_diagnostics": dict(result.response_diagnostics),
                },
                result.observed_at,
                result.observed_at,
                result.http_status,
                result.status,
                result.response_hash,
                result.quota,
            )
        )

    def _cache_result(
        self, request: AcquisitionRequest, entry: CacheEntry, cache_state: CacheState
    ) -> AcquisitionResult:
        now = self._now()
        usage_id = self._next_id("usage")
        quota = self._quota_states.get(request.provider, QuotaState())
        policy = self._policies.get(request.provider, QuotaPolicy(request.provider))
        self.store.record_usage(
            UsageRecord(
                usage_id,
                request.provider,
                request.operation,
                request.reason,
                cache_state,
                0,
                0.0,
                policy.pricing_version,
                quota,
                quota,
                now,
            )
        )
        return AcquisitionResult(
            request.provider,
            request.operation,
            AcquisitionStatus.CACHE_HIT,
            entry.payload,
            entry.observed_at,
            cache_state,
            entry.fingerprint,
            None,
            quota,
            0,
            None,
            usage_id,
            provider_updated_at=entry.provider_updated_at,
            response_hash=entry.response_hash,
        )

    def _miss_result(
        self, request: AcquisitionRequest, fingerprint: str, cache_state: CacheState
    ) -> AcquisitionResult:
        now = self._now()
        status = (
            AcquisitionStatus.OFFLINE_CACHE_MISS
            if request.mode is AcquisitionMode.OFFLINE
            else AcquisitionStatus.NETWORK_DISABLED
        )
        return AcquisitionResult(
            request.provider,
            request.operation,
            status,
            None,
            now,
            cache_state,
            fingerprint,
            None,
            self._quota_states.get(request.provider, QuotaState()),
            0,
            None,
            None,
            ProviderError(status, "network activity is disabled by acquisition mode"),
        )

    def _network_disabled(self, request: AcquisitionRequest, fingerprint: str) -> AcquisitionResult:
        return self._miss_result(request, fingerprint, CacheState.MISS)

    def _quota_blocked(
        self, request: AcquisitionRequest, fingerprint: str, quota: QuotaState, policy: QuotaPolicy
    ) -> AcquisitionResult:
        now = self._now()
        usage_id = self._next_id("usage")
        self.store.record_usage(
            UsageRecord(
                usage_id,
                request.provider,
                request.operation,
                request.reason,
                CacheState.BYPASSED,
                0,
                0.0,
                policy.pricing_version,
                quota,
                quota,
                now,
            )
        )
        return AcquisitionResult(
            request.provider,
            request.operation,
            AcquisitionStatus.QUOTA_BLOCKED,
            None,
            now,
            CacheState.BYPASSED,
            fingerprint,
            None,
            quota,
            0,
            None,
            usage_id,
            ProviderError(
                AcquisitionStatus.QUOTA_BLOCKED, "quota reserve policy blocks this request"
            ),
        )

    def _transport_request(self, request: AcquisitionRequest) -> TransportRequest:
        query = {str(key): str(value) for key, value in request.query.items()}
        query.update(request.secret_query)
        url = f"{request.base_url.rstrip('/')}/{request.path.lstrip('/')}"
        if query:
            url = f"{url}?{urlencode(sorted(query.items()))}"
        body = (
            None
            if request.body is None
            else json.dumps(canonicalise_value(request.body), separators=(",", ":")).encode()
        )
        headers = {"User-Agent": DEFAULT_USER_AGENT, **request.headers, **request.secret_headers}
        if body is not None:
            headers.setdefault("Content-Type", "application/json")
        return TransportRequest(request.method.upper(), url, headers, body)

    def _next_id(self, kind: str) -> str:
        self._sequence += 1
        return f"{kind}-{self._sequence}"
