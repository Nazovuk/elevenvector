"""One London weekly inventory with A/B chunks and frozen, resumable physical pages.

Highlightly supports dates, not ranges. UTC partitions reuse existing evidence;
BST weeks touch eight UTC dates. These are cursors, never independent jobs.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .acquisition import (
    AcquisitionMode,
    AcquisitionResult,
    AcquisitionService,
    AcquisitionStatus,
    CacheState,
    QuotaPolicy,
    QuotaState,
    response_hash,
)
from .adapters import HighlightlyAdapter
from .discovery_pages import (
    DiscoveryIngestionDebt,
    discovery_page_fingerprint,
    orphaned_debt_for_page,
    register_page_debt,
)
from .persistence import PostgresAcquisitionStore
from .product_refresh import ingest_next_discovery_debt
from .scheduler_budget import preflight
from .universe_population import current_registry_version

LONDON = ZoneInfo("Europe/London")
PAGE_LIMIT = 100
PAGES_PER_RUN = 4


def football_week(now):
    if now.tzinfo is None:
        raise ValueError("weekly clock must be timezone-aware")
    day = now.astimezone(LONDON).date()
    monday = day - timedelta(days=day.weekday())
    return (
        datetime.combine(monday, time.min, LONDON),
        datetime.combine(monday + timedelta(days=7), time.min, LONDON),
    )


def provider_dates(start, end):
    first = start.astimezone(UTC).date()
    last = (end.astimezone(UTC) - timedelta(microseconds=1)).date()
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def chunk_for(day, start):
    # The boundary UTC page can include a small London-date overlap. Ownership
    # is physical, while fixture membership always uses the exact London week.
    return "A" if day <= start.date() + timedelta(days=3) else "B"


def validate_page(payload, day, offset):
    rows = payload.get("data")
    pagination = payload.get("pagination", {})
    total = pagination.get("totalCount")
    if (
        not isinstance(rows, list)
        or len(rows) > PAGE_LIMIT
        or type(total) is not int
        or total < 0
        or pagination.get("offset") != offset
        or pagination.get("limit") != PAGE_LIMIT
    ):
        raise ValueError("WEEKLY_PAGINATION_INVALID")
    for row in rows:
        if not isinstance(row, dict) or not str(row.get("id", "")).strip():
            raise ValueError("WEEKLY_FIXTURE_ID_MISSING")
        kickoff = datetime.fromisoformat(str(row.get("date", "")).replace("Z", "+00:00"))
        if kickoff.tzinfo is None or kickoff.astimezone(UTC).date() != day:
            raise ValueError("WEEKLY_PROVIDER_DATE_MISMATCH")
    return total


def _state(connection, start, end):
    version = current_registry_version(connection)
    connection.execute(
        """INSERT INTO weekly_fixture_bulletins(week_start,week_end,registry_version,provider_date)
           VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (start.date(), end.date(), version, provider_dates(start, end)[0]),
    )
    return connection.execute(
        """SELECT registry_version,provider_date,next_offset,partition_total,status,chunk,
                  chunk_a_complete,chunk_b_complete,partitions_completed,partition_drift
           FROM weekly_fixture_bulletins WHERE week_start=%s LIMIT 1""",
        (start.date(),),
    ).fetchone()


def _page_debt(
    connection, start, day, offset, version, adapter, transport, *, expected=None, drift=False
):
    owned = connection.execute(
        """SELECT request_fingerprint,response_hash,acquired_live FROM weekly_fixture_bulletin_pages
           WHERE week_start=%s AND provider_date=%s AND page_offset=%s LIMIT 1""",
        (start.date(), day, offset),
    ).fetchone()
    if owned is None:
        if orphaned_debt_for_page(connection, day, offset, version):
            return None, "BLOCKED_ORPHANED_RETAINED_PAYLOAD"
        fingerprint = discovery_page_fingerprint(day, offset)
        retained = connection.execute(
            """SELECT payload,response_hash,observed_at FROM provider_response_versions
               WHERE request_fingerprint=%s AND status IN ('SUCCESS_DATA','SUCCESS_EMPTY')
               ORDER BY observed_at DESC,response_hash DESC LIMIT 1""",
            (fingerprint,),
        ).fetchone()
        # An ambiguous empty retained page has no rows to reuse and cannot
        # resolve drift. Obtain current terminal evidence at this exact offset.
        if (
            retained
            and not retained[0].get("data")
            and (
                drift
                or (
                    expected is not None
                    and expected != retained[0].get("pagination", {}).get("totalCount")
                )
                or retained[0].get("pagination", {}).get("totalCount", 0) > offset
            )
        ):
            retained = None
        if retained:
            payload, digest, observed = retained
            if response_hash(payload) != digest:
                raise ValueError("WEEKLY_RETAINED_HASH_MISMATCH")
            result = AcquisitionResult(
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
        else:
            if len(transport.calls) >= PAGES_PER_RUN:
                return None, "BLOCKED_WEEKLY_RUN_CALL_BUDGET"
            result = adapter.matches(
                date=str(day), limit=PAGE_LIMIT, offset=offset, mode=AcquisitionMode.FREE_ONLY
            )
            if result.status not in {
                AcquisitionStatus.SUCCESS_DATA,
                AcquisitionStatus.SUCCESS_EMPTY,
                AcquisitionStatus.CACHE_HIT,
            }:
                return None, "BLOCKED_WEEKLY_PROVIDER_" + result.status.value
        validate_page(result.payload, day, offset)
        with connection.transaction():
            register_page_debt(connection, result, day=day, offset=offset, registry_version=version)
            owned = (
                result.fingerprint,
                response_hash(result.payload),
                result.status != AcquisitionStatus.CACHE_HIT,
            )
            connection.execute(
                """INSERT INTO weekly_fixture_bulletin_pages
                   (week_start,provider_date,page_offset,request_fingerprint,response_hash,acquired_live,registry_version)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                (start.date(), day, offset, *owned, version),
            )
            connection.execute(
                "UPDATE weekly_fixture_bulletins SET last_acquired_at=%s WHERE week_start=%s",
                (result.observed_at, start.date()),
            )
    row = connection.execute(
        """SELECT request_fingerprint,response_hash,registry_version,query_date,page_offset,
                  page_limit,provider_rows,total_count,source_observed_at,next_row_index,
                  state,unresolved_rows FROM fixture_discovery_ingestion_debts
           WHERE request_fingerprint=%s AND response_hash=%s AND registry_version=%s LIMIT 1""",
        (*owned[:2], version),
    ).fetchone()
    if row is None:
        raise RuntimeError("WEEKLY_PAGE_OWNERSHIP_MISSING")
    return (*row, owned[2]), None


class BulletinAcquisitionStore(PostgresAcquisitionStore):
    def get_cache(self, fingerprint):
        # Retained reuse is selected and pinned explicitly above. A required
        # terminal probe must not silently resolve to a TTL cache hit.
        return None


def partition_exhausted(rows, total, offset, *, acquired_live, drift):
    if rows == PAGE_LIMIT:
        return False
    if rows == 0:
        return acquired_live or (not drift and total <= offset)
    return total <= offset + rows and (acquired_live or not drift)


def acquire_weekly_bulletin(connection, environment, *, as_of, transport, used_today):
    start, end = football_week(as_of)
    state = _state(connection, start, end)
    result = {
        "week_start": str(start.date()),
        "week_end": str(end.date()),
        "chunk": state[5],
        "status": state[4],
        "pages": 0,
        "rows_processed": 0,
        "continuation_required": state[4] != "COMPLETE",
        "provider_calls": 0,
    }
    if state[4] == "COMPLETE":
        return result  # Never inspect/refetch page payloads of a completed week.
    before = len(transport.calls)
    service = AcquisitionService(
        store=BulletinAcquisitionStore(connection),
        transport=transport,
        quota_policies={"highlightly": QuotaPolicy("highlightly", reserve_units=20)},
        quota_states={
            "highlightly": QuotaState(
                remaining=max(0, 100 - used_today), used=used_today, limit=100
            )
        },
        max_attempts=1,
    )
    adapter = HighlightlyAdapter(service, environment.get("HIGHLIGHTLY_API_KEY"))
    dates = provider_dates(start, end)
    for _ in range(PAGES_PER_RUN):
        version, day, offset, expected, _, _, _, _, _, drift = state
        preflight(connection, 180_000)
        row, blocked = _page_debt(
            connection,
            start,
            day,
            offset,
            version,
            adapter,
            transport,
            expected=expected,
            drift=drift,
        )
        if blocked:
            result["status"] = blocked
            break
        drift = (
            drift
            or (expected is not None and expected != row[7])
            or (row[6] != min(PAGE_LIMIT, max(0, row[7] - offset)))
        )
        connection.execute(
            """UPDATE weekly_fixture_bulletins SET partition_total=%s,partition_drift=%s,
               total_count_drift=total_count_drift OR %s WHERE week_start=%s""",
            (row[7], drift, drift, start.date()),
        )
        while row[10] == "PENDING":
            progress = ingest_next_discovery_debt(
                connection, debt=DiscoveryIngestionDebt(*row[:10]), week_bounds=(start, end)
            )
            result["rows_processed"] += progress.get("rows_processed", 0)
            row, _ = _page_debt(connection, start, day, offset, version, adapter, transport)
        if row[10] != "TERMINAL" or row[11]:
            result["status"] = "BLOCKED_WEEKLY_CANONICALIZATION_REVIEW"
            break
        receipt = connection.execute(
            """SELECT 1 FROM fixture_discovery_page_ingestions
               WHERE request_fingerprint=%s AND response_hash=%s AND registry_version=%s LIMIT 1""",
            (row[0], row[1], version),
        ).fetchone()
        if receipt is None:
            raise RuntimeError("WEEKLY_CANONICAL_RECEIPT_MISSING")
        done = partition_exhausted(row[6], row[7], offset, acquired_live=row[12], drift=drift)
        next_day = day + timedelta(days=1) if done else day
        next_offset = 0 if done else offset + PAGE_LIMIT
        complete = next_day > dates[-1]
        next_chunk = chunk_for(next_day, start)
        a_done = complete or next_chunk == "B"
        with connection.transaction():
            connection.execute(
                """UPDATE weekly_fixture_bulletins SET provider_date=%s,next_offset=%s,
                   partition_total=%s,partition_drift=%s,partitions_completed=partitions_completed+%s,chunk=%s,
                   chunk_a_complete=%s,chunk_b_complete=%s,status=%s,updated_at=CURRENT_TIMESTAMP
                   WHERE week_start=%s""",
                (
                    next_day,
                    next_offset,
                    None if done else row[7],
                    False if done else drift,
                    int(done),
                    next_chunk,
                    a_done,
                    complete,
                    "COMPLETE" if complete else "PARTIAL",
                    start.date(),
                ),
            )
        result["pages"] += 1
        result["chunk"] = next_chunk
        result["status"] = "COMPLETE" if complete else "PARTIAL"
        result["continuation_required"] = not complete
        if complete:
            break
        state = _state(connection, start, end)
    result["provider_calls"] = len(transport.calls) - before
    return result
