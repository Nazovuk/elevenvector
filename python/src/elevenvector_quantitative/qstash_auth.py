"""Minimal QStash JWT verification for the canonical scheduler endpoint."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from typing import Any


class QStashSignatureError(ValueError):
    """Raised when a QStash signature fails closed."""


def _decode_json(segment: str) -> dict[str, Any]:
    if not segment or re.fullmatch(r"[A-Za-z0-9_-]+", segment) is None:
        raise QStashSignatureError("malformed")

    def reject_duplicates(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise QStashSignatureError("duplicate claim")
            value[key] = item
        return value

    try:
        decoded = base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
        value = json.loads(decoded, object_pairs_hook=reject_duplicates)
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as error:
        raise QStashSignatureError("malformed") from error
    if not isinstance(value, dict):
        raise QStashSignatureError("malformed")
    return value


def _decode_signature(segment: str) -> bytes:
    if not segment or re.fullmatch(r"[A-Za-z0-9_-]+", segment) is None:
        raise QStashSignatureError("malformed")
    try:
        return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
    except ValueError as error:
        raise QStashSignatureError("malformed") from error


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
    if not all((signature, expected_url, current_signing_key, next_signing_key)):
        raise QStashSignatureError("configuration")
    if not expected_url.startswith("https://"):
        raise QStashSignatureError("configuration")

    parts = signature.split(".")
    if len(parts) != 3:
        raise QStashSignatureError("malformed")
    header = _decode_json(parts[0])
    claims = _decode_json(parts[1])
    if header.get("alg") != "HS256":
        raise QStashSignatureError("algorithm")

    signed = f"{parts[0]}.{parts[1]}".encode()
    provided = _decode_signature(parts[2])
    current = hmac.new(current_signing_key.encode(), signed, hashlib.sha256).digest()
    following = hmac.new(next_signing_key.encode(), signed, hashlib.sha256).digest()
    if not (hmac.compare_digest(provided, current) or hmac.compare_digest(provided, following)):
        raise QStashSignatureError("signature")

    timestamp = int(time.time()) if now is None else now
    exp = claims.get("exp")
    nbf = claims.get("nbf")
    if claims.get("iss") != "Upstash":
        raise QStashSignatureError("issuer")
    if claims.get("sub") != expected_url:
        raise QStashSignatureError("subject")
    if type(exp) is not int or timestamp >= exp:
        raise QStashSignatureError("expired")
    if type(nbf) is not int or timestamp < nbf:
        raise QStashSignatureError("not before")
    if not isinstance(claims.get("jti"), str) or not claims["jti"]:
        raise QStashSignatureError("message identity")
    if not hmac.compare_digest(str(claims.get("body", "")), _body_hash(body)):
        raise QStashSignatureError("body")
    return claims
