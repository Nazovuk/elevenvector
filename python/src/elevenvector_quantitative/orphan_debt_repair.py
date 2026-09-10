"""Explicit governed quarantine for an orphaned retained discovery debt.

PLAN is read-only. APPLY requires a separately authorized frozen manifest and
performs one bounded update. This module has no CLI, scheduler hook, or network path.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC
from typing import Any

from psycopg.rows import dict_row

from .discovery_pages import ORPHANED_RETAINED_PAYLOAD

POLICY = "provider-cache-retention-v1.0.0"
REASON = "EXACT_RESPONSE_VERSION_MISSING"


def digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _one(connection, statement: str, params: tuple[Any, ...]) -> dict[str, Any]:
    with connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(statement, params).fetchall()
    if len(rows) != 1:
        raise ValueError("ORPHAN_REPAIR_AUTHORITY_MISSING")
    return rows[0]


def plan(connection, manifest: dict[str, Any], expected_digest: str) -> dict[str, Any]:
    entries = manifest.get("entries")
    if (
        digest(manifest) != expected_digest
        or manifest.get("policy") != POLICY
        or manifest.get("repair_mode") != "QUARANTINE_ORPHANED_RETAINED_PAYLOAD"
        or not isinstance(entries, list)
        or len(entries) != 1
        or manifest.get("expected_writes") != {"insert": 0, "update": 1, "delete": 0}
    ):
        raise ValueError("ORPHAN_REPAIR_MANIFEST_AUTHORITY_INVALID")
    entry = entries[0]
    if (
        entry.get("target_state") != ORPHANED_RETAINED_PAYLOAD
        or entry.get("quarantine_reason") != REASON
    ):
        raise ValueError("ORPHAN_REPAIR_POLICY_INVALID")
    debt = _one(
        connection,
        "SELECT request_fingerprint,response_hash,registry_version,query_date,page_offset,"
        "page_limit,provider_rows,total_count,source_observed_at,next_row_index,"
        "canonicalized_rows,excluded_rows,unresolved_rows,state,quarantine_reason,"
        "quarantined_at FROM fixture_discovery_ingestion_debts "
        "WHERE request_fingerprint=%s AND response_hash=%s AND registry_version=%s LIMIT 2",
        (
            entry["request_fingerprint"],
            entry["response_hash"],
            entry["registry_version"],
        ),
    )
    expected = {
        "request_fingerprint": entry["request_fingerprint"],
        "response_hash": entry["response_hash"],
        "registry_version": entry["registry_version"],
        "query_date": entry["query_date"],
        "page_offset": entry["page_offset"],
        "page_limit": entry["page_limit"],
        "provider_rows": entry["provider_rows"],
        "total_count": entry["total_count"],
        "source_observed_at": entry["source_observed_at"],
        "next_row_index": entry["expected_cursor"],
        "canonicalized_rows": entry["expected_canonicalized_rows"],
        "excluded_rows": entry["expected_excluded_rows"],
        "unresolved_rows": entry["expected_unresolved_rows"],
    }
    actual = dict(debt)
    actual["query_date"] = debt["query_date"].isoformat()
    actual["source_observed_at"] = debt["source_observed_at"].astimezone(UTC).isoformat()
    actual = {key: actual[key] for key in expected}
    if actual != expected:
        raise ValueError("ORPHAN_REPAIR_PREIMAGE_DRIFT")
    exact_count = connection.execute(
        "SELECT count(*) FROM provider_response_versions "
        "WHERE request_fingerprint=%s AND response_hash=%s LIMIT 1",
        (entry["request_fingerprint"], entry["response_hash"]),
    ).fetchone()[0]
    latest = _one(
        connection,
        "SELECT response_hash FROM provider_response_cache WHERE request_fingerprint=%s LIMIT 1",
        (entry["request_fingerprint"],),
    )
    if (
        exact_count != entry["expected_exact_version_count_after_migration"]
        or latest["response_hash"] != entry["expected_latest_response_hash"]
    ):
        raise ValueError("ORPHAN_REPAIR_CACHE_AUTHORITY_DRIFT")
    if debt["state"] == ORPHANED_RETAINED_PAYLOAD:
        if debt["quarantine_reason"] != REASON or debt["quarantined_at"] is None:
            raise ValueError("ORPHAN_REPAIR_STATE_DRIFT")
        return {"state": "ALREADY_APPLIED", "writes": 0}
    if (
        debt["state"] != entry["expected_state"]
        or debt["quarantine_reason"] is not None
        or debt["quarantined_at"] is not None
    ):
        raise ValueError("ORPHAN_REPAIR_STATE_DRIFT")
    return {"state": "PENDING", "writes": 1}


def apply(connection, manifest: dict[str, Any], expected_digest: str) -> dict[str, Any]:
    with connection.transaction():
        connection.execute("SET LOCAL lock_timeout='3s'")
        connection.execute("SET LOCAL statement_timeout='10s'")
        planned = plan(connection, manifest, expected_digest)
        if planned["state"] == "ALREADY_APPLIED":
            return planned
        entry = manifest["entries"][0]
        changed = connection.execute(
            "UPDATE fixture_discovery_ingestion_debts SET state=%s,quarantine_reason=%s,"
            "quarantined_at=CURRENT_TIMESTAMP,updated_at=CURRENT_TIMESTAMP "
            "WHERE request_fingerprint=%s AND response_hash=%s AND registry_version=%s "
            "AND state=%s RETURNING 1",
            (
                ORPHANED_RETAINED_PAYLOAD,
                REASON,
                entry["request_fingerprint"],
                entry["response_hash"],
                entry["registry_version"],
                entry["expected_state"],
            ),
        ).fetchall()
        if len(changed) != 1:
            raise ValueError("ORPHAN_REPAIR_WRITE_DRIFT")
    return {"state": "APPLIED", "writes": 1}
