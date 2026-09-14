"""QStash signature security contract without external calls."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

import pytest

from elevenvector_quantitative.qstash_auth import (
    QStashSignatureError,
    verify_qstash_signature,
)

CURRENT_KEY = "current-test-signing-key"
NEXT_KEY = "next-test-signing-key"
URL = "https://elevenvector.example/api/cron/football"
NOW = 1_800_000_000
BODY = b"{}"


def sign(*, key=CURRENT_KEY, body=BODY, **overrides):
    header = {"alg": "HS256", "typ": "JWT"}
    claims = {
        "iss": "Upstash",
        "sub": URL,
        "nbf": NOW - 1,
        "exp": NOW + 300,
        "jti": "jwt_test",
        "body": base64.urlsafe_b64encode(hashlib.sha256(body).digest()).decode(),
        **overrides,
    }
    encoded_header = base64.urlsafe_b64encode(json.dumps(header).encode()).decode().rstrip("=")
    encoded_claims = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    signed = f"{encoded_header}.{encoded_claims}"
    signature = (
        base64.urlsafe_b64encode(hmac.new(key.encode(), signed.encode(), hashlib.sha256).digest())
        .decode()
        .rstrip("=")
    )
    return f"{signed}.{signature}"


@pytest.mark.parametrize("key", [CURRENT_KEY, NEXT_KEY])
def test_current_and_next_rotation_keys_verify(key):
    claims = verify_qstash_signature(sign(key=key), BODY, URL, CURRENT_KEY, NEXT_KEY, now=NOW)
    assert claims["jti"] == "jwt_test"


@pytest.mark.parametrize(
    ("token", "body", "url", "now"),
    [
        (lambda: sign()[:-1] + "A", BODY, URL, NOW),
        (lambda: sign(sub="https://wrong.example/cron"), BODY, URL, NOW),
        (lambda: sign(exp=NOW), BODY, URL, NOW),
        (lambda: sign(nbf=NOW + 1), BODY, URL, NOW),
        (lambda: sign(), b'{"tampered":true}', URL, NOW),
        (lambda: sign(iss="Other"), BODY, URL, NOW),
        (lambda: sign(jti=""), BODY, URL, NOW),
    ],
)
def test_invalid_authority_fails_closed(token, body, url, now):
    with pytest.raises(QStashSignatureError):
        verify_qstash_signature(token(), body, url, CURRENT_KEY, NEXT_KEY, now=now)


def test_wrong_algorithm_fails_closed():
    token = sign()
    _, payload, signature = token.split(".")
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none"}).encode()).decode().rstrip("=")
    with pytest.raises(QStashSignatureError):
        verify_qstash_signature(
            f"{header}.{payload}.{signature}", BODY, URL, CURRENT_KEY, NEXT_KEY, now=NOW
        )
