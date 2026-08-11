"""Small deterministic helpers that require no model or external service."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def stable_fingerprint(value: Any) -> str:
    """Return the SHA-256 fingerprint of a canonical JSON representation."""

    encoded = json.dumps(
        value,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def load_foundation_version_manifest(path: Path | None = None) -> dict[str, str]:
    """Load the shared M0 version source without performing network activity."""

    manifest_path = path or (
        Path(__file__).resolve().parents[3] / "packages" / "contracts" / "version-manifest.json"
    )
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in payload.items()
    ):
        raise ValueError("foundation version manifest must contain only string keys and values")
    return payload
