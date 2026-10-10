"""Synthetic entities: no live provider calls or historical body reconstruction."""

import gzip
from dataclasses import replace

import pytest
from test_acquisition import FakeTransport, request, service

from elevenvector_quantitative.acquisition import (
    MAX_ENTITY_BYTES,
    AcquisitionStatus,
    TransportResponse,
    decode_http_entity,
)


def test_live_http_client_reads_bounded_raw_entity(monkeypatch):
    import http.client

    from elevenvector_quantitative.acquisition import TransportRequest, UrllibTransport

    wire = gzip.compress(b'{"data":[1]}')
    reads = []

    class Response:
        status = 200

        def getheaders(self):
            return [("Content-Encoding", "gzip")]

        def read(self, limit):
            reads.append(limit)
            return wire[:limit]

    class Connection:
        sock = None

        def __init__(self, *args, **kwargs):
            pass

        def connect(self):
            pass

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    client = UrllibTransport()
    response = client.send(TransportRequest("GET", "https://example.invalid", {}, None))
    assert response.body == wire and not response.content_decoded
    assert reads == [MAX_ENTITY_BYTES + 1]
    too_big = client.send(TransportRequest("GET", "https://example.invalid", {}, None, 10))
    assert too_big.decoding_failure == "RAW_RESPONSE_LIMIT_EXCEEDED"
    assert len(too_big.body) == 11


@pytest.mark.parametrize("encoding", ["identity", "gzip"])
def test_content_decoding_precedes_json(encoding):
    body = b'{"data":[{"id":123456}]}'
    wire = gzip.compress(body, mtime=0) if encoding == "gzip" else body
    result = service(
        FakeTransport([TransportResponse(200, {"Content-Encoding": encoding}, wire)])
    ).acquire(request())
    assert result.status == AcquisitionStatus.SUCCESS_DATA
    assert result.payload == {"data": [{"id": 123456}]}
    assert result.response_diagnostics["response_bytes"] == len(wire)
    assert result.response_diagnostics["decoded_response_bytes"] == len(body)


@pytest.mark.parametrize(
    "wire,encoding,category",
    [
        (gzip.compress(b"{}")[:-3], "gzip", "TRUNCATED_GZIP"),
        (b"not gzip", "gzip", "INVALID_GZIP"),
        (gzip.compress(b"{}")[:-8] + b"\x00" * 8, "gzip", "INVALID_GZIP"),
        (gzip.compress(b"x" * (MAX_ENTITY_BYTES + 1)), "gzip", "DECOMPRESSION_LIMIT_EXCEEDED"),
        (b"{}", "br", "UNSUPPORTED_CONTENT_ENCODING"),
        (b"{}", "deflate", "UNSUPPORTED_CONTENT_ENCODING"),
        (gzip.compress(b"\xff"), "gzip", "INVALID_UTF8"),
        (gzip.compress(b"{"), "gzip", "INVALID_JSON"),
        (b"x" * (MAX_ENTITY_BYTES + 1), "identity", "RAW_RESPONSE_LIMIT_EXCEEDED"),
    ],
)
def test_governed_failure_without_failed_payload(wire, encoding, category):
    api = service(
        FakeTransport([TransportResponse(200, {"Content-Encoding": encoding}, wire)]),
        max_attempts=1,
    )
    result = api.acquire(request())
    assert result.status == AcquisitionStatus.PARSE_ERROR
    assert result.response_diagnostics["failure_category"] == category
    assert result.payload is None and result.response_hash is None
    assert not api.store.cache


def test_already_decoded_is_explicit_and_not_decoded_twice():
    response = TransportResponse(
        200, {"Content-Encoding": "gzip"}, b'{"data":[1]}', content_decoded=True, raw_bytes=42
    )
    decoded = decode_http_entity(response)
    assert decoded.body == response.body and decoded.raw_bytes == 42
    assert decode_http_entity(decoded) == decoded
    assert (
        decode_http_entity(replace(response, body=b"x" * 11), 10).decoding_failure
        == "DECOMPRESSION_LIMIT_EXCEEDED"
    )


def test_concatenated_members_are_bounded_and_trailers_validated():
    body = gzip.compress(b'{"data":') + gzip.compress(b"[1]}")
    response = TransportResponse(200, {"Content-Encoding": "gzip"}, body)
    assert decode_http_entity(response).body == b'{"data":[1]}'
    assert decode_http_entity(response, 10).decoding_failure == "DECOMPRESSION_LIMIT_EXCEEDED"
    assert (
        decode_http_entity(replace(response, body=body + b"junk")).decoding_failure
        == "INVALID_GZIP"
    )
