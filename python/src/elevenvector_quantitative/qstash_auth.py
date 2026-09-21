"""Minimal QStash JWT verification for the canonical scheduler endpoint."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from typing import Any

QSTASH_ERROR_CODES = frozenset(
    {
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
)


class QStashSignatureError(ValueError):
    """Raised when a QStash signature fails closed."""

    def __init__(self, code: str):
        if code not in QSTASH_ERROR_CODES:
            raise ValueError("invalid QStash error code")
        self.code = code
        super().__init__(code)


def _decode_json(segment: str) -> dict[str, Any]:
    if not segment or re.fullmatch(r"[A-Za-z0-9_-]+", segment) is None:
        raise QStashSignatureError("QSTASH_TOKEN_MALFORMED")

    def reject_duplicates(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise QStashSignatureError("QSTASH_TOKEN_MALFORMED")
            value[key] = item
        return value

    try:
        decoded = base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
        value = json.loads(decoded, object_pairs_hook=reject_duplicates)
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as error:
        raise QStashSignatureError("QSTASH_TOKEN_MALFORMED") from error
    if not isinstance(value, dict):
        raise QStashSignatureError("QSTASH_TOKEN_MALFORMED")
    return value


def _decode_signature(segment: str) -> bytes:
    if not segment or re.fullmatch(r"[A-Za-z0-9_-]+", segment) is None:
        raise QStashSignatureError("QSTASH_TOKEN_MALFORMED")
    try:
        return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
    except ValueError as error:
        raise QStashSignatureError("QSTASH_TOKEN_MALFORMED") from error


def _body_hash(body: bytes) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(body).digest()).decode()


def verify_qstash_signature(
    signature: str,
    body: bytes,
    expected_url: str,
    current_signing_key: str,
    next_signing_key: str,
    *,
    now: int | None = None,
) -> dict[str, Any]:
    """Verify QStash HS256, authority, time window, and raw-body integrity."""
    if not signature:
        raise QStashSignatureError("QSTASH_SIGNATURE_MISSING")
    if not all((expected_url, current_signing_key, next_signing_key)):
        raise QStashSignatureError("QSTASH_CONFIGURATION_INVALID")
    if not expected_url.startswith("https://"):
        raise QStashSignatureError("QSTASH_CONFIGURATION_INVALID")

    parts = signature.split(".")
    if len(parts) != 3:
        raise QStashSignatureError("QSTASH_TOKEN_MALFORMED")
    header = _decode_json(parts[0])
    claims = _decode_json(parts[1])
    if header.get("alg") != "HS256":
        raise QStashSignatureError("QSTASH_ALGORITHM_INVALID")

    signed = f"{parts[0]}.{parts[1]}".encode()
    provided = _decode_signature(parts[2])
    current = hmac.new(current_signing_key.encode(), signed, hashlib.sha256).digest()
    following = hmac.new(next_signing_key.encode(), signed, hashlib.sha256).digest()
    if not (hmac.compare_digest(provided, current) or hmac.compare_digest(provided, following)):
        raise QStashSignatureError("QSTASH_SIGNATURE_INVALID")

    timestamp = int(time.time()) if now is None else now
    exp = claims.get("exp")
    nbf = claims.get("nbf")
    if claims.get("iss") != "Upstash":
        raise QStashSignatureError("QSTASH_ISSUER_INVALID")
    if claims.get("sub") != expected_url:
        raise QStashSignatureError("QSTASH_SUBJECT_INVALID")
    if type(exp) is not int or timestamp >= exp:
        raise QStashSignatureError("QSTASH_EXPIRED")
    if type(nbf) is not int or timestamp < nbf:
        raise QStashSignatureError("QSTASH_NOT_YET_VALID")
    if not isinstance(claims.get("jti"), str) or not claims["jti"]:
        raise QStashSignatureError("QSTASH_MESSAGE_ID_INVALID")
    if not hmac.compare_digest(str(claims.get("body", "")), _body_hash(body)):
        raise QStashSignatureError("QSTASH_BODY_HASH_INVALID")
    return claims
