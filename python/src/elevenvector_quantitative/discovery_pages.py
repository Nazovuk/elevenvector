"""Retained page ownership and canonical ingestion are separate durable facts."""

from __future__ import annotations

from datetime import date
from typing import Any

import psycopg

from .acquisition import (
    AcquisitionRequest,
    AcquisitionResult,
    AcquisitionStatus,
    CacheState,
    QuotaState,
    response_hash,
)


def retained_uningested_page(
    connection: psycopg.Connection[Any],
    day: date,
    offset: int,
    registry_version: str,
) -> AcquisitionResult | None:
    """Replay an owned, uncommitted page even after acquisition TTL; never refetch it."""
    fingerprint = AcquisitionRequest(
        provider="highlightly",
        operation="matches",
        base_url="https://soccer.highlightly.net",
        path="/matches",
        query={"date": str(day), "limit": 100, "offset": offset},
    ).fingerprint()
    row = connection.execute(
        """SELECT c.payload,c.response_hash,c.observed_at FROM provider_response_cache c
           WHERE c.request_fingerprint=%s AND c.status IN ('SUCCESS_DATA','SUCCESS_EMPTY')
             AND NOT EXISTS (SELECT 1 FROM fixture_discovery_page_ingestions i
                 WHERE i.request_fingerprint=c.request_fingerprint
                   AND i.response_hash=c.response_hash AND i.registry_version=%s)
           LIMIT 1""",
        (fingerprint, registry_version),
    ).fetchone()
    if row is None:
        return None
    payload, digest, observed = row
    if response_hash(payload) != digest:
        raise ValueError("retained discovery response hash mismatch")
    rows = payload.get("data")
    pagination = payload.get("pagination", {})
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError("retained discovery page bound violated")
    if pagination.get("offset", offset) != offset or pagination.get("limit", 100) != 100:
        raise ValueError("retained discovery pagination mismatch")
    return AcquisitionResult(
        "highlightly",
        "matches",
        AcquisitionStatus.CACHE_HIT,
        payload,
        observed,
        CacheState.HIT,
        fingerprint,
        None,
        QuotaState(),
        0,
        None,
        None,
        response_hash=digest,
    )


def record_page_ingestion(
    connection: psycopg.Connection[Any],
    result: AcquisitionResult,
    *,
    day: date,
    offset: int,
    registry_version: str,
) -> None:
    """Caller must commit this receipt with all governed rows and the checkpoint."""
    if connection.info.transaction_status != psycopg.pq.TransactionStatus.INTRANS:
        raise RuntimeError("discovery ingestion receipt requires canonical transaction")
    digest = response_hash(result.payload)
    if result.response_hash is not None and result.response_hash != digest:
        raise ValueError("discovery response hash mismatch")
    connection.execute(
        """INSERT INTO fixture_discovery_page_ingestions
           (request_fingerprint,response_hash,registry_version,query_date,page_offset,
            source_observed_at,provider_rows) VALUES (%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT DO NOTHING""",
        (
            result.fingerprint,
            digest,
            registry_version,
            day,
            offset,
            result.observed_at,
            len(result.payload["data"]),
        ),
    )
