"""QStash signature security contract without external calls."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

import pytest

from elevenvector_quantitative.qstash_auth import (
    QSTASH_ERROR_CODES,
    QStashSignatureError,
    verify_qstash_signature,
)

CURRENT_KEY = "current-test-signing-key"
NEXT_KEY = "next-test-signing-key"
URL = "https://elevenvector.example/api/cron/football"
NOW = 1_800_000_000
BODY = b"{}"

EXPECTED_ERROR_CODES = {
    "QSTASH_ALGORITHM_INVALID",
    "QSTASH_BODY_HASH_INVALID",
    "QSTASH_CONFIGURATION_INVALID",
    "QSTASH_EXPIRED",
    "QSTASH_ISSUER_INVALID",
    "QSTASH_MESSAGE_ID_INVALID",
    "QSTASH_NOT_YET_VALID",
    "QSTASH_SIGNATURE_INVALID",
    "QSTASH_SIGNATURE_MISSING",
    "QSTASH_SUBJECT_INVALID",
    "QSTASH_TOKEN_MALFORMED",
}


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


def test_failure_taxonomy_is_closed_and_contains_no_sensitive_values():
    assert QSTASH_ERROR_CODES == EXPECTED_ERROR_CODES
    assert all(code.startswith("QSTASH_") for code in QSTASH_ERROR_CODES)
    assert all(CURRENT_KEY not in code and NEXT_KEY not in code for code in QSTASH_ERROR_CODES)
    with pytest.raises(ValueError, match="invalid QStash error code"):
        QStashSignatureError("QSTASH_UNREVIEWED_DETAIL")


@pytest.mark.parametrize("key", [CURRENT_KEY, NEXT_KEY])
def test_current_and_next_rotation_keys_verify(key):
    claims = verify_qstash_signature(sign(key=key), BODY, URL, CURRENT_KEY, NEXT_KEY, now=NOW)
    assert claims["jti"] == "jwt_test"


@pytest.mark.parametrize(
    ("token", "body", "url", "now", "code"),
    [
        (lambda: sign()[:-1] + "A", BODY, URL, NOW, "QSTASH_SIGNATURE_INVALID"),
        (
            lambda: sign(sub="https://wrong.example/cron"),
            BODY,
            URL,
            NOW,
            "QSTASH_SUBJECT_INVALID",
        ),
        (lambda: sign(exp=NOW), BODY, URL, NOW, "QSTASH_EXPIRED"),
        (lambda: sign(nbf=NOW + 1), BODY, URL, NOW, "QSTASH_NOT_YET_VALID"),
        (
            lambda: sign(),
            b'{"tampered":true}',
            URL,
            NOW,
            "QSTASH_BODY_HASH_INVALID",
        ),
        (lambda: sign(iss="Other"), BODY, URL, NOW, "QSTASH_ISSUER_INVALID"),
        (lambda: sign(jti=""), BODY, URL, NOW, "QSTASH_MESSAGE_ID_INVALID"),
        (lambda: "not-a-jwt", BODY, URL, NOW, "QSTASH_TOKEN_MALFORMED"),
        (lambda: "", BODY, URL, NOW, "QSTASH_SIGNATURE_MISSING"),
    ],
)
def test_invalid_authority_fails_closed(token, body, url, now, code):
    with pytest.raises(QStashSignatureError) as error:
        verify_qstash_signature(token(), body, url, CURRENT_KEY, NEXT_KEY, now=now)
    assert error.value.code == code


def test_wrong_algorithm_fails_closed():
    token = sign()
    _, payload, signature = token.split(".")
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none"}).encode()).decode().rstrip("=")
    with pytest.raises(QStashSignatureError) as error:
        verify_qstash_signature(
            f"{header}.{payload}.{signature}", BODY, URL, CURRENT_KEY, NEXT_KEY, now=NOW
        )
    assert error.value.code == "QSTASH_ALGORITHM_INVALID"


@pytest.mark.parametrize(
    "url,current,next_key",
    [("", CURRENT_KEY, NEXT_KEY), (URL, "", NEXT_KEY), (URL, CURRENT_KEY, "")],
)
def test_missing_verifier_configuration_fails_closed(url, current, next_key):
    with pytest.raises(QStashSignatureError) as error:
        verify_qstash_signature(sign(), BODY, url, current, next_key, now=NOW)
    assert error.value.code == "QSTASH_CONFIGURATION_INVALID"
