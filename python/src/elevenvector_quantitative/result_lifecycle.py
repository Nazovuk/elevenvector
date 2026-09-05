"""Bounded global result refresh, independent of discovery and forecast coverage."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psycopg

from .acquisition import (
    AcquisitionMode,
    AcquisitionService,
    AcquisitionStatus,
    QuotaPolicy,
    QuotaState,
    UrllibTransport,
)
from .adapters import HighlightlyAdapter
from .bootstrap import _fixture_status, _provider_id, _rows, persist_highlightly_fixture
from .fixture_provenance import (
    NORMAL_EXACT_DAILY_CAP,
    STALE_AGE,
    exact_lookup,
    retry_delay,
    stale_candidates,
)
from .ingestion import HistoricalIngestionService
from .persistence import PostgresAcquisitionStore
from .universe_population import current_registry_version

RESULT_LIFECYCLE_POLICY_VERSION = "completed-result-lifecycle-v1.1.0"
PAGE_LIMIT = 100
MAX_PAGES_PER_DATE = 10
MAX_REQUESTS_PER_RUN = 2
MAX_PENDING_DATES = 366
RESULT_DELAY = timedelta(hours=3)
RETRY_TTL = timedelta(days=1)
TERMINAL_WITHOUT_RESULT = frozenset({"CANCELLED", "ABANDONED"})


def needs_result_refresh(status: str, final_result: bool) -> bool:
    # Postponement is not permanent finality; a revised date can still appear.
    return not final_result and status not in TERMINAL_WITHOUT_RESULT


def pending_dates(connection: psycopg.Connection[Any], as_of: datetime) -> list[dict[str, Any]]:
    """One bounded metadata projection over existing governed fixtures, never history payloads."""
    if as_of.tzinfo is None:
        raise ValueError("result lifecycle timestamp must be aware")
    rows = connection.execute(
        """SELECT (f.kickoff_at AT TIME ZONE 'UTC')::date AS query_date,
                  count(*) AS pending, cp.next_offset,cp.total_count,cp.state,
                  cp.observed_at,cp.refresh_after
           FROM fixtures f
           JOIN competition_seasons s ON s.id=f.competition_season_id
           LEFT JOIN fixture_result_refresh_checkpoints cp
             ON cp.query_date=(f.kickoff_at AT TIME ZONE 'UTC')::date
           WHERE f.kickoff_at<=%s
             AND f.kickoff_at>=%s
             AND NOT EXISTS(SELECT 1 FROM fixture_current_lifecycle p
                            WHERE p.fixture_id=f.id
                              AND p.lifecycle_state='STALE_PROVENANCE_REQUIRED')
             AND f.fixture_status NOT IN ('CANCELLED','ABANDONED')
             AND NOT EXISTS (SELECT 1 FROM fixture_current_results r
                             WHERE r.fixture_id=f.id AND r.result_finality='FINAL')
             AND EXISTS (SELECT 1 FROM canonical_competition_registry g
                         WHERE g.competition_id=s.competition_id AND g.registry_version=%s
                           AND g.product_enabled
                           AND g.fixture_discovery_enabled AND g.registry_status='ACTIVE')
           GROUP BY 1,cp.next_offset,cp.total_count,cp.state,cp.observed_at,cp.refresh_after
           ORDER BY cp.observed_at NULLS FIRST,1 LIMIT 367""",
        (as_of - RESULT_DELAY, as_of - STALE_AGE, current_registry_version(connection)),
    ).fetchall()
    if len(rows) > MAX_PENDING_DATES:
        raise RuntimeError("RESULT_LIFECYCLE_DATE_BOUND_EXCEEDED")
    return [
        dict(zip(("date", "pending", "next_offset", "total", "state", "observed_at", "due"), r))
        for r in rows
    ]


def due_work(rows: list[dict[str, Any]], as_of: datetime) -> list[dict[str, Any]]:
    # A discovery COMPLETE checkpoint is deliberately absent from this decision.
    return [
        {**r, "offset": int(r["next_offset"] or 0) if r["state"] == "PARTIAL" else 0}
        for r in rows
        if r["pending"] and r["state"] != "BLOCKED" and (r["due"] is None or r["due"] <= as_of)
    ]


def ingest_result_page(
    connection: psycopg.Connection[Any],
    payload: object,
    observed_at: datetime,
    *,
    query_date: date | None = None,
) -> dict[str, int]:
    """Reconcile only already-persisted identities; retain actual observation time."""
    counts = {"new_results": 0, "terminal_without_result": 0, "nonterminal": 0, "unresolved": 0}
    history = HistoricalIngestionService(connection)
    # Use the same published authority as discovery and web reads, once per replay page.
    registry_version = current_registry_version(connection)
    for match in _rows(payload):
        try:
            kickoff = datetime.fromisoformat(str(match.get("date")).replace("Z", "+00:00"))
            if kickoff.tzinfo is None or (
                query_date is not None and kickoff.astimezone(UTC).date() != query_date
            ):
                raise ValueError("provider date outside requested scope")
            if _fixture_status(match) == "COMPLETED" and kickoff > observed_at:
                raise ValueError("completed fixture has future kickoff")
            provider_id = _provider_id(match)
        except (TypeError, ValueError):
            counts["unresolved"] += 1
            continue
        row = connection.execute(
            """SELECT f.id,f.fixture_status,s.competition_id,
                      hm.provider_entity_id,am.provider_entity_id,g.provider_competition_id,
                      EXISTS(SELECT 1 FROM fixture_current_results r
                             WHERE r.fixture_id=f.id AND r.result_finality='FINAL')
               FROM provider_entity_mappings fm
               JOIN fixtures f ON f.id=fm.fixture_id
               JOIN competition_seasons s ON s.id=f.competition_season_id
               JOIN canonical_competition_registry g ON g.competition_id=s.competition_id
                 AND g.product_enabled AND g.fixture_discovery_enabled
                 AND g.registry_status='ACTIVE' AND g.provider='highlightly'
                 AND g.registry_version=%s
               JOIN provider_entity_mappings hm ON hm.team_id=f.home_team_id
                 AND hm.provider='highlightly' AND hm.entity_type='TEAM' AND hm.valid_to IS NULL
               JOIN provider_entity_mappings am ON am.team_id=f.away_team_id
                 AND am.provider='highlightly' AND am.entity_type='TEAM' AND am.valid_to IS NULL
               WHERE fm.provider='highlightly' AND fm.entity_type='FIXTURE'
                 AND fm.provider_entity_id=%s AND fm.valid_to IS NULL
                 AND fm.mapping_state IN ('VERIFIED','AUTO_HIGH_CONFIDENCE','AUTO_PROVISIONAL')
                 AND hm.mapping_state IN ('VERIFIED','AUTO_HIGH_CONFIDENCE','AUTO_PROVISIONAL')
                 AND am.mapping_state IN ('VERIFIED','AUTO_HIGH_CONFIDENCE','AUTO_PROVISIONAL')
               LIMIT 2""",
            (registry_version, provider_id),
        ).fetchall()
        if not row:
            continue  # No discovery/history expansion from a result refresh.
        if len(row) != 1:
            counts["unresolved"] += 1
            continue
        fixture_id, status, _, home_id, away_id, league_id, final = row[0]
        if not needs_result_refresh(status, final):
            continue
        try:
            exact = (
                _provider_id(match.get("homeTeam")) == home_id
                and _provider_id(match.get("awayTeam")) == away_id
                and _provider_id(match.get("league")) == league_id
            )
            if not exact:
                raise ValueError("provider identity conflict")
            source_status = _fixture_status(match)
            with connection.transaction():
                persisted = persist_highlightly_fixture(connection, match)
                if persisted != fixture_id:
                    raise ValueError("canonical identity unresolved")
                if source_status == "COMPLETED":
                    counts["new_results"] += int(
                        history.ingest_completed_result(
                            fixture_id=fixture_id,
                            provider="highlightly",
                            match=match,
                            observed_at=observed_at,
                        )
                    )
                elif source_status in TERMINAL_WITHOUT_RESULT:
                    counts["terminal_without_result"] += 1
                else:
                    counts["nonterminal"] += 1
        except (KeyError, TypeError, ValueError):
            counts["unresolved"] += 1
    return counts


def _refresh_results(
    connection: psycopg.Connection[Any],
    environment: dict[str, str],
    *,
    as_of: datetime,
    max_requests: int = MAX_REQUESTS_PER_RUN,
    query_date: date | None = None,
    transport: Any = None,
    retain: Callable[[Any], None] | None = None,
) -> dict[str, Any]:
    """At most two date-page calls. No markets, forecasts, fitting or outcome evaluation."""
    if not 1 <= max_requests <= MAX_REQUESTS_PER_RUN:
        raise ValueError("result refresh request cap must be one or two")
    pending = pending_dates(connection, as_of)
    work = due_work(pending, as_of)
    if query_date is not None:
        work = [r for r in work if r["date"] == query_date]
    used = int(
        connection.execute(
            """SELECT coalesce(sum(actual_units),0) FROM usage_ledger
           WHERE provider='highlightly' AND occurred_at>=date_trunc('day',%s::timestamptz)
           LIMIT 1""",
            (as_of,),
        ).fetchone()[0]
    )
    capacity = min(max_requests, max(0, 100 - 20 - used))
    service = AcquisitionService(
        transport or UrllibTransport(),
        store=PostgresAcquisitionStore(connection),
        quota_policies={"highlightly": QuotaPolicy("highlightly", reserve_units=20)},
        quota_states={
            "highlightly": QuotaState(remaining=max(0, 100 - used), used=used, limit=100)
        },
        max_attempts=1,
    )
    adapter = HighlightlyAdapter(service, environment.get("HIGHLIGHTLY_API_KEY"))
    pages = []
    stale_outcomes = []
    exact_used = int(
        connection.execute(
            """SELECT count(*) FROM provider_requests WHERE provider='highlightly'
           AND request_metadata->>'reason'='stale_fixture_provenance'
           AND requested_at>=date_trunc('day',%s::timestamptz) LIMIT 1""",
            (as_of,),
        ).fetchone()[0]
    )
    # A date-specific command cannot quietly expand into unrelated fixture lookups.
    if query_date is None and capacity and exact_used < NORMAL_EXACT_DAILY_CAP:
        candidate = next((r for r in stale_candidates(connection, as_of) if r["due"]), None)
        if candidate is not None:
            outcome = exact_lookup(connection, adapter, candidate, retain=retain)
            stale_outcomes.append(outcome)
            capacity -= 1
            if not outcome["contract_valid"]:
                capacity = 0  # Stop-loss: no subsequent request after an unexpected response.
    # Each date gets one page before the next run; oldest observed date wins fairly.
    for entry in work[:capacity]:
        result = adapter.matches(
            date=entry["date"].isoformat(),
            limit=PAGE_LIMIT,
            offset=entry["offset"],
            mode=AcquisitionMode.FREE_ONLY,
        )
        if retain:
            retain(result)  # Keep the response before canonical ingestion.
        if result.status not in {
            AcquisitionStatus.SUCCESS_DATA,
            AcquisitionStatus.SUCCESS_EMPTY,
            AcquisitionStatus.CACHE_HIT,
        }:
            pages.append(
                {
                    "date": str(entry["date"]),
                    "status": result.status.value,
                    "units": result.request_units,
                    "blocked": True,
                }
            )
            break  # No retry/escalation after a provider/quota error.
        rows = _rows(result.payload)
        if len(rows) > PAGE_LIMIT:
            raise RuntimeError("RESULT_LIFECYCLE_RESPONSE_BOUND_EXCEEDED")
        counts = ingest_result_page(
            connection, result.payload, result.observed_at, query_date=entry["date"]
        )
        pagination = (
            result.payload.get("pagination", {}) if isinstance(result.payload, dict) else {}
        )
        total = next(
            (
                pagination[k]
                for k in ("totalCount", "total", "count")
                if isinstance(pagination.get(k), int)
            ),
            None,
        )
        if not isinstance(total, int) or total < 0:
            # No invented exhaustion from an unknown provider total.
            total = None
        next_offset = entry["offset"] + PAGE_LIMIT
        page_end = (total is not None and entry["offset"] + len(rows) >= total) or not rows
        still_pending = any(r["date"] == entry["date"] for r in pending_dates(connection, as_of))
        state = "COMPLETE" if not still_pending else "RETRY" if page_end else "PARTIAL"
        if next_offset >= PAGE_LIMIT * MAX_PAGES_PER_DATE and still_pending and not page_end:
            state = "BLOCKED"
        kickoff_bound = datetime.combine(entry["date"], datetime.min.time(), tzinfo=UTC)
        due = as_of + retry_delay(kickoff_bound, as_of) if state != "PARTIAL" else as_of
        connection.execute(
            """INSERT INTO fixture_result_refresh_checkpoints
               (query_date,next_offset,total_count,state,observed_at,refresh_after,
                request_fingerprint,policy_version)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT(query_date) DO UPDATE SET next_offset=EXCLUDED.next_offset,
                 total_count=EXCLUDED.total_count,state=EXCLUDED.state,
                 observed_at=EXCLUDED.observed_at,refresh_after=EXCLUDED.refresh_after,
                 request_fingerprint=EXCLUDED.request_fingerprint,
                 policy_version=EXCLUDED.policy_version,updated_at=CURRENT_TIMESTAMP""",
            (
                entry["date"],
                next_offset if state == "PARTIAL" else 0,
                total,
                state,
                result.observed_at,
                due,
                result.fingerprint,
                RESULT_LIFECYCLE_POLICY_VERSION,
            ),
        )
        pages.append(
            {
                "date": str(entry["date"]),
                "offset": entry["offset"],
                "status": result.status.value,
                "state": state,
                "total": total,
                "units": result.request_units,
                **counts,
            }
        )
    return {
        "policy": RESULT_LIFECYCLE_POLICY_VERSION,
        "pending_dates": len(work),
        "request_cap": max_requests,
        "pages": pages,
        "stale_lookups": stale_outcomes,
        "new_results": sum(p.get("new_results", 0) for p in pages + stale_outcomes),
        "provider_units": sum(p.get("units", 0) for p in pages + stale_outcomes),
        "status": (
            "BLOCKED_EXACT_PROVENANCE"
            if any(not p.get("contract_valid") for p in stale_outcomes)
            else "BLOCKED_PAGE_BOUND"
            if any(r["state"] == "BLOCKED" for r in pending)
            or any(p.get("state") == "BLOCKED" for p in pages)
            else "BLOCKED_PROVIDER"
            if any(p.get("blocked") for p in pages)
            else "BLOCKED_RESERVE"
            if work and not capacity
            else "BOUNDED_RUN_COMPLETE"
        ),
    }


def refresh_results(
    connection: psycopg.Connection[Any], environment: dict[str, str], **options: Any
) -> dict[str, Any]:
    """Fail closed before acquisition when deployment precedes its schema or a run overlaps."""
    ready = connection.execute(
        "SELECT to_regclass('fixture_result_refresh_checkpoints') IS NOT NULL "
        "AND to_regclass('fixture_current_lifecycle') IS NOT NULL LIMIT 1"
    ).fetchone()[0]
    if not ready:
        return {"status": "BLOCKED_SCHEMA_NOT_INSTALLED", "provider_units": 0, "new_results": 0}
    locked = connection.execute(
        "SELECT pg_try_advisory_lock(hashtext('elevenvector-result-lifecycle')) LIMIT 1"
    ).fetchone()[0]
    if not locked:
        return {"status": "SKIPPED_RUN_IN_PROGRESS", "provider_units": 0, "new_results": 0}
    try:
        return _refresh_results(connection, environment, **options)
    finally:
        connection.execute(
            "SELECT pg_advisory_unlock(hashtext('elevenvector-result-lifecycle')) LIMIT 1"
        )
