"""Retained page ownership and canonical ingestion are separate durable facts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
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

DISCOVERY_DEBT_CHUNK_GOVERNED_ROWS = 3
DISCOVERY_DEBT_CHUNK_PROVIDER_ROWS = 12
DISCOVERY_DEBT_ATOMIC_RUNTIME_SECONDS = 10
ORPHANED_RETAINED_PAYLOAD = "ORPHANED_RETAINED_PAYLOAD"


class RetainedDiscoveryEvidenceMissing(RuntimeError):
    """An exact governed response version is absent; latest evidence is never substituted."""


@dataclass(frozen=True)
class DiscoveryIngestionDebt:
    fingerprint: str
    response_hash: str
    registry_version: str
    query_date: date
    page_offset: int
    page_limit: int
    provider_rows: int
    total_count: int
    observed_at: datetime
    next_row_index: int


def discovery_page_fingerprint(day: date, offset: int) -> str:
    return AcquisitionRequest(
        provider="highlightly",
        operation="matches",
        base_url="https://soccer.highlightly.net",
        path="/matches",
        query={"date": str(day), "limit": 100, "offset": offset},
    ).fingerprint()


def retained_uningested_page(
    connection: psycopg.Connection[Any],
    day: date,
    offset: int,
    registry_version: str,
) -> AcquisitionResult | None:
    """Replay an owned, uncommitted page even after acquisition TTL; never refetch it."""
    fingerprint = discovery_page_fingerprint(day, offset)
    row = connection.execute(
        """SELECT c.payload,c.response_hash,c.observed_at FROM provider_response_versions c
           WHERE c.request_fingerprint=%s AND c.status IN ('SUCCESS_DATA','SUCCESS_EMPTY')
             AND NOT EXISTS (SELECT 1 FROM fixture_discovery_page_ingestions i
                 WHERE i.request_fingerprint=c.request_fingerprint
                   AND i.response_hash=c.response_hash AND i.registry_version=%s)
           ORDER BY c.observed_at DESC,c.response_hash DESC LIMIT 1""",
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


def register_page_debt(
    connection: psycopg.Connection[Any],
    result: AcquisitionResult,
    *,
    day: date,
    offset: int,
    registry_version: str,
) -> bool:
    """Make canonicalization debt durable before any page-row mutation."""
    rows = result.payload.get("data")
    pagination = result.payload.get("pagination", {})
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError("discovery page bound violated")
    if result.fingerprint != discovery_page_fingerprint(day, offset):
        raise ValueError("discovery request fingerprint mismatch")
    if pagination.get("offset", offset) != offset or pagination.get("limit", 100) != 100:
        raise ValueError("discovery pagination mismatch")
    digest = response_hash(result.payload)
    if result.response_hash is not None and result.response_hash != digest:
        raise ValueError("discovery response hash mismatch")
    total = pagination.get("totalCount", offset + len(rows))
    if not isinstance(total, int) or total < 0:
        raise ValueError("discovery pagination total invalid")
    changed = connection.execute(
        """INSERT INTO fixture_discovery_ingestion_debts
           (request_fingerprint,response_hash,registry_version,query_date,page_offset,
            page_limit,provider_rows,total_count,source_observed_at)
           VALUES (%s,%s,%s,%s,%s,100,%s,%s,%s)
           ON CONFLICT DO NOTHING RETURNING 1""",
        (
            result.fingerprint,
            digest,
            registry_version,
            day,
            offset,
            len(rows),
            total,
            result.observed_at,
        ),
    ).fetchone()
    return changed is not None


def pending_debt_for_page(
    connection: psycopg.Connection[Any], day: date, offset: int, registry_version: str
) -> bool:
    return (
        connection.execute(
            """SELECT 1 FROM fixture_discovery_ingestion_debts
               WHERE request_fingerprint=%s AND registry_version=%s AND state='PENDING'
               LIMIT 1""",
            (discovery_page_fingerprint(day, offset), registry_version),
        ).fetchone()
        is not None
    )


def orphaned_debt_for_page(
    connection: psycopg.Connection[Any], day: date, offset: int, registry_version: str
) -> bool:
    return (
        connection.execute(
            """SELECT 1 FROM fixture_discovery_ingestion_debts
               WHERE request_fingerprint=%s AND registry_version=%s
                 AND state='ORPHANED_RETAINED_PAYLOAD' LIMIT 1""",
            (discovery_page_fingerprint(day, offset), registry_version),
        ).fetchone()
        is not None
    )


def next_pending_debt(
    connection: psycopg.Connection[Any],
) -> DiscoveryIngestionDebt | None:
    selection_mode = getattr(connection, "football_debt_selection_mode", "FIFO")
    selection_date = getattr(connection, "football_debt_selection_date", None)
    row = connection.execute(
        """SELECT request_fingerprint,response_hash,registry_version,query_date,page_offset,
                  page_limit,provider_rows,total_count,source_observed_at,next_row_index
           FROM fixture_discovery_ingestion_debts
           WHERE state='PENDING'
           ORDER BY CASE
             WHEN %s='INVENTORY' AND query_date BETWEEN %s AND %s::date+7 THEN 0
             WHEN %s='HISTORICAL' AND query_date<%s THEN 0
             ELSE 1 END,
             CASE WHEN %s='INVENTORY' THEN query_date END,
             source_observed_at,query_date,page_offset LIMIT 1""",
        (
            selection_mode,
            selection_date,
            selection_date,
            selection_mode,
            selection_date,
            selection_mode,
        ),
    ).fetchone()
    return DiscoveryIngestionDebt(*row) if row else None


def load_debt_chunk(
    connection: psycopg.Connection[Any], debt: DiscoveryIngestionDebt
) -> list[dict[str, Any]]:
    exact = connection.execute(
        "SELECT 1 FROM provider_response_versions "
        "WHERE request_fingerprint=%s AND response_hash=%s LIMIT 1",
        (debt.fingerprint, debt.response_hash),
    ).fetchone()
    if exact is None:
        raise RetainedDiscoveryEvidenceMissing(ORPHANED_RETAINED_PAYLOAD)
    rows = connection.execute(
        """WITH page_rows AS (
             SELECT element.value,element.ordinality,
                    sum(CASE WHEN EXISTS(
                      SELECT 1 FROM canonical_competition_registry registry
                       WHERE registry.registry_version=%s AND registry.provider='highlightly'
                         AND registry.provider_competition_id=element.value->'league'->>'id'
                         AND registry.product_enabled AND registry.fixture_discovery_enabled
                         AND registry.registry_status='ACTIVE'
                    ) THEN 1 ELSE 0 END) OVER (ORDER BY element.ordinality) AS governed_seen
               FROM provider_response_versions cache
               CROSS JOIN LATERAL jsonb_array_elements(cache.payload->'data')
                    WITH ORDINALITY AS element(value,ordinality)
              WHERE cache.request_fingerprint=%s AND cache.response_hash=%s
                AND element.ordinality>%s
                AND element.ordinality<=%s
           )
           SELECT value FROM page_rows WHERE governed_seen<=%s
           ORDER BY ordinality LIMIT %s""",
        (
            debt.registry_version,
            debt.fingerprint,
            debt.response_hash,
            debt.next_row_index,
            debt.next_row_index + DISCOVERY_DEBT_CHUNK_PROVIDER_ROWS,
            DISCOVERY_DEBT_CHUNK_GOVERNED_ROWS,
            DISCOVERY_DEBT_CHUNK_PROVIDER_ROWS,
        ),
    ).fetchall()
    values = [row[0] for row in rows]
    remaining = debt.provider_rows - debt.next_row_index
    if (
        (remaining and not values)
        or len(values) > min(DISCOVERY_DEBT_CHUNK_PROVIDER_ROWS, remaining)
        or any(not isinstance(value, dict) for value in values)
    ):
        raise ValueError("retained discovery debt payload mismatch")
    return values


def record_page_ingestion_evidence(
    connection: psycopg.Connection[Any], debt: DiscoveryIngestionDebt
) -> None:
    """Commit the immutable page receipt from already-validated durable evidence."""
    if connection.info.transaction_status != psycopg.pq.TransactionStatus.INTRANS:
        raise RuntimeError("discovery ingestion receipt requires canonical transaction")
    connection.execute(
        """INSERT INTO fixture_discovery_page_ingestions
           (request_fingerprint,response_hash,registry_version,query_date,page_offset,
            source_observed_at,provider_rows) VALUES (%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT DO NOTHING""",
        (
            debt.fingerprint,
            debt.response_hash,
            debt.registry_version,
            debt.query_date,
            debt.page_offset,
            debt.observed_at,
            debt.provider_rows,
        ),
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
