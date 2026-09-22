"""Quota-independent registry and incremental fixture population planning.

The target universe is a product contract.  Development quota only determines
how much of an already-defined plan may execute in the current run.  Durable
page/date checkpoints make both catalogue and fixture discovery resumable.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from .acquisition import AcquisitionMode, AcquisitionStatus
from .bootstrap import BootstrapExecutor, _rows
from .competition_universe import (
    ACTIVE_SEASON,
    COMPETITIONS,
    COUNTRIES,
    PROVIDER,
    REGISTRY_VERSION,
    classify_catalogue_candidate,
)
from .config import load_local_environment
from .db_safety import DatabaseEnvironment, require_safe_migration

POPULATION_POLICY_VERSION = "universe-population-v1.2.0"
COMPLETED_REGISTRY_VERSION = "canonical-football-universe-v1.2.0"
CATALOGUE_PAGE_LIMIT = 100
FIXTURE_PAGE_LIMIT = 100
MAX_FIXTURE_PAGES_PER_DATE = 10
HORIZON_DAYS = 7
HIGHLIGHTLY_DEVELOPMENT_ALLOWANCE = 100
HIGHLIGHTLY_DEVELOPMENT_RESERVE = 20


class PopulationMode(StrEnum):
    BOOTSTRAP = "BOOTSTRAP"
    STEADY_STATE = "STEADY_STATE"


class PopulationState(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL_RESUMABLE = "PARTIAL_RESUMABLE"
    BLOCKED_DEVELOPMENT_QUOTA = "BLOCKED_DEVELOPMENT_QUOTA"


@dataclass(frozen=True)
class CataloguePlan:
    total_count: int | None
    acquired_offsets: tuple[int, ...]
    missing_offsets: tuple[int, ...]
    executable_offsets: tuple[int, ...]
    deferred_offsets: tuple[int, ...]
    used_today: int

    @property
    def state(self) -> str:
        if not self.missing_offsets:
            return "COMPLETE"
        if not self.executable_offsets:
            return "DEFERRED_BY_DEVELOPMENT_QUOTA"
        return "PARTIAL_RESUMABLE"

    def serializable(self) -> dict[str, object]:
        return {
            "state": self.state,
            "page_limit": CATALOGUE_PAGE_LIMIT,
            "total_count": self.total_count,
            "acquired_offsets": list(self.acquired_offsets),
            "missing_offsets": list(self.missing_offsets),
            "requests_required": len(self.missing_offsets),
            "executable_offsets": list(self.executable_offsets),
            "deferred_offsets": list(self.deferred_offsets),
            "development_allowance": HIGHLIGHTLY_DEVELOPMENT_ALLOWANCE,
            "development_reserve": HIGHLIGHTLY_DEVELOPMENT_RESERVE,
            "used_today": self.used_today,
        }


@dataclass(frozen=True)
class FixtureCheckpoint:
    discovery_date: date
    mode: PopulationMode
    next_offset: int
    total_count: int | None
    state: str
    last_successful_at: datetime | None
    refresh_after: datetime | None


@dataclass(frozen=True)
class RetainedInventoryPage:
    discovery_date: date
    page_offset: int
    provider_rows: int
    total_count: int
    observed_at: datetime


def inventory_date_state(
    checkpoint: FixtureCheckpoint | None, pending: RetainedInventoryPage | None
) -> tuple[str, str, int]:
    """Provider acquisition and canonical row ingestion are distinct facts."""
    if pending is not None and (
        checkpoint is None
        or checkpoint.state == "COMPLETE"
        or pending.page_offset + FIXTURE_PAGE_LIMIT > checkpoint.next_offset
    ):
        next_offset, state = next_page_state(
            offset=pending.page_offset,
            returned=pending.provider_rows,
            total_count=pending.total_count,
        )
        return (
            "COMPLETE" if state == "COMPLETE" else "PARTIAL",
            "PARTIAL",
            next_offset,
        )
    if checkpoint is None or (
        checkpoint.next_offset == 0 and checkpoint.last_successful_at is None
    ):
        return "NOT_FETCHED", "NOT_FETCHED", 0
    provider_state = "COMPLETE" if checkpoint.state == "COMPLETE" else "PARTIAL"
    return provider_state, provider_state, checkpoint.next_offset


@dataclass(frozen=True)
class FixtureDateWork:
    discovery_date: date
    mode: PopulationMode
    next_offset: int
    reason: str
    requests_max: int

    def serializable(self) -> dict[str, object]:
        return {
            "date": self.discovery_date.isoformat(),
            "mode": self.mode.value,
            "next_offset": self.next_offset,
            "reason": self.reason,
            "requests_max": self.requests_max,
        }


@dataclass(frozen=True)
class FixturePopulationPlan:
    horizon_dates: tuple[date, ...]
    work: tuple[FixtureDateWork, ...]
    fresh_dates: tuple[date, ...]
    date_states: tuple[dict[str, object], ...]
    used_today: int
    catalogue_units_executable: int

    @property
    def requests_max(self) -> int:
        return sum(item.requests_max for item in self.work)

    @property
    def executable_units(self) -> int:
        available = max(
            0,
            HIGHLIGHTLY_DEVELOPMENT_ALLOWANCE
            - HIGHLIGHTLY_DEVELOPMENT_RESERVE
            - self.used_today
            - self.catalogue_units_executable,
        )
        return min(self.requests_max, available)

    @property
    def state(self) -> PopulationState:
        if not self.work:
            return PopulationState.COMPLETE
        if self.executable_units == 0:
            return PopulationState.BLOCKED_DEVELOPMENT_QUOTA
        return PopulationState.PARTIAL_RESUMABLE

    def serializable(self) -> dict[str, object]:
        return {
            "state": self.state.value,
            "horizon": [day.isoformat() for day in self.horizon_dates],
            "work": [item.serializable() for item in self.work],
            "fresh_dates": [day.isoformat() for day in self.fresh_dates],
            "date_states": list(self.date_states),
            "provider_complete_dates": sum(
                row["provider"] == "COMPLETE" for row in self.date_states
            ),
            "canonicalization_complete_dates": sum(
                row["canonicalization"] == "COMPLETE" for row in self.date_states
            ),
            "requests_max": self.requests_max,
            "executable_units_now": self.executable_units,
            "deferred_units_max": max(0, self.requests_max - self.executable_units),
            "page_limit": FIXTURE_PAGE_LIMIT,
            "pagination_bound_per_date": MAX_FIXTURE_PAGES_PER_DATE,
            "strategy": "DATE_SCOPED_GLOBAL_FEED_EXACT_REGISTRY_FILTER",
        }


def catalogue_offsets(total_count: int, page_limit: int = CATALOGUE_PAGE_LIMIT) -> tuple[int, ...]:
    if total_count < 0 or page_limit < 1:
        raise ValueError("invalid catalogue pagination")
    return tuple(range(0, total_count, page_limit))


def build_catalogue_plan(
    *, acquired_offsets: Iterable[int], total_count: int | None, used_today: int
) -> CataloguePlan:
    acquired = tuple(sorted(set(acquired_offsets)))
    required = catalogue_offsets(total_count) if total_count is not None else (0,)
    missing = tuple(offset for offset in required if offset not in acquired)
    capacity = max(
        0,
        HIGHLIGHTLY_DEVELOPMENT_ALLOWANCE - HIGHLIGHTLY_DEVELOPMENT_RESERVE - used_today,
    )
    executable = missing[:capacity]
    return CataloguePlan(
        total_count,
        acquired,
        missing,
        executable,
        missing[len(executable) :],
        used_today,
    )


def london_horizon(as_of: datetime) -> tuple[date, ...]:
    if as_of.tzinfo is None:
        raise ValueError("population timestamp must be timezone-aware")
    start = as_of.astimezone(ZoneInfo("Europe/London")).date()
    return tuple(start + timedelta(days=offset) for offset in range(HORIZON_DAYS + 1))


def schedule_refresh_ttl(day_offset: int) -> timedelta:
    if day_offset < 0 or day_offset > HORIZON_DAYS:
        raise ValueError("day offset is outside the canonical horizon")
    if day_offset == 0:
        return timedelta(hours=12)
    if day_offset == 1:
        return timedelta(hours=24)
    # A date is acquired on entry at D7. Its next routine refresh is when it
    # reaches D1; repeatedly polling D2-D7 spends quota without improving the
    # near-kickoff inventory.
    return timedelta(days=8)


def plan_fixture_population(
    *,
    as_of: datetime,
    checkpoints: Iterable[FixtureCheckpoint],
    persisted_dates: Iterable[date],
    used_today: int,
    catalogue_units_executable: int = 0,
    retained_pages: Iterable[RetainedInventoryPage] = (),
) -> FixturePopulationPlan:
    horizon = london_horizon(as_of)
    checkpoint_by_date = {item.discovery_date: item for item in checkpoints}
    pending_by_date = {item.discovery_date: item for item in retained_pages}
    states = []
    for day in horizon:
        provider, canonicalization, _ = inventory_date_state(
            checkpoint_by_date.get(day), pending_by_date.get(day)
        )
        states.append(
            {"date": day.isoformat(), "provider": provider, "canonicalization": canonicalization}
        )
    date_states = tuple(states)
    for page in pending_by_date.values():
        checkpoint = checkpoint_by_date.get(page.discovery_date)
        provider_state, _, next_offset = inventory_date_state(checkpoint, page)
        if provider_state == "COMPLETE":
            checkpoint_by_date[page.discovery_date] = FixtureCheckpoint(
                page.discovery_date,
                checkpoint.mode if checkpoint else PopulationMode.BOOTSTRAP,
                next_offset,
                page.total_count,
                "COMPLETE",
                as_of,
                None,
            )
        elif provider_state == "PARTIAL" and (
            checkpoint is None
            or checkpoint.state == "COMPLETE"
            or next_offset > checkpoint.next_offset
        ):
            checkpoint_by_date[page.discovery_date] = FixtureCheckpoint(
                page.discovery_date,
                checkpoint.mode if checkpoint else PopulationMode.BOOTSTRAP,
                next_offset,
                page.total_count,
                "PARTIAL_RESUMABLE",
                page.observed_at,
                None,
            )
    persisted = set(persisted_dates)
    work: list[FixtureDateWork] = []
    fresh: list[date] = []
    for offset, day in enumerate(horizon):
        checkpoint = checkpoint_by_date.get(day)
        if checkpoint and checkpoint.state in {
            "PARTIAL_RESUMABLE",
            "BLOCKED_DEVELOPMENT_QUOTA",
            "FAILED_RETRYABLE",
        }:
            if checkpoint.next_offset >= MAX_FIXTURE_PAGES_PER_DATE * FIXTURE_PAGE_LIMIT:
                raise ValueError("FIXTURE_DATE_PAGINATION_BOUND_EXCEEDED")
            remaining_pages = max(
                1,
                MAX_FIXTURE_PAGES_PER_DATE - checkpoint.next_offset // FIXTURE_PAGE_LIMIT,
            )
            work.append(
                FixtureDateWork(
                    day,
                    checkpoint.mode,
                    checkpoint.next_offset,
                    "RESUME_DURABLE_CHECKPOINT",
                    remaining_pages,
                )
            )
            continue
        if checkpoint and checkpoint.state == "COMPLETE":
            refresh_after = (checkpoint.last_successful_at or as_of) + schedule_refresh_ttl(offset)
            if refresh_after > as_of.astimezone(UTC):
                fresh.append(day)
                continue
            pages = min(
                MAX_FIXTURE_PAGES_PER_DATE,
                max(
                    1,
                    ((checkpoint.total_count or 1) + FIXTURE_PAGE_LIMIT - 1) // FIXTURE_PAGE_LIMIT,
                ),
            )
            work.append(
                FixtureDateWork(day, PopulationMode.STEADY_STATE, 0, "DATE_TTL_EXPIRED", pages)
            )
            continue
        if day in persisted:
            work.append(
                FixtureDateWork(
                    day,
                    PopulationMode.BOOTSTRAP,
                    0,
                    "PERSISTED_DATE_WITHOUT_COMPLETENESS_CHECKPOINT",
                    MAX_FIXTURE_PAGES_PER_DATE,
                )
            )
        else:
            work.append(
                FixtureDateWork(
                    day,
                    PopulationMode.BOOTSTRAP,
                    0,
                    "DATE_MISSING_FROM_CANONICAL_HORIZON",
                    MAX_FIXTURE_PAGES_PER_DATE,
                )
            )
    return FixturePopulationPlan(
        horizon,
        tuple(work),
        tuple(fresh),
        date_states,
        used_today,
        catalogue_units_executable,
    )


def next_page_state(*, offset: int, returned: int, total_count: int) -> tuple[int, str]:
    if offset < 0 or returned < 0 or total_count < 0:
        raise ValueError("invalid page state")
    next_offset = offset + CATALOGUE_PAGE_LIMIT
    complete = returned == 0 or offset + returned >= total_count
    return (next_offset, "COMPLETE" if complete else "PARTIAL_RESUMABLE")


def _usage_today(connection: psycopg.Connection[Any]) -> int:
    row = connection.execute(
        """SELECT COALESCE(sum(actual_units),0)::int FROM usage_ledger
           WHERE provider=%s AND occurred_at >= date_trunc('day',CURRENT_TIMESTAMP)""",
        (PROVIDER,),
    ).fetchone()
    return int(row[0]) if row else 0


def adopt_retained_catalogue_pages(connection: psycopg.Connection[Any]) -> int:
    """Adopt exact retained catalogue pages without spending provider quota."""

    rows = connection.execute(
        """SELECT DISTINCT ON (cache.request_fingerprint)
                  cache.request_fingerprint,cache.response_hash,cache.payload,
                  cache.observed_at,request.request_metadata
             FROM provider_response_cache cache
             JOIN provider_requests request
               ON request.request_fingerprint=cache.request_fingerprint
            WHERE cache.provider=%s AND cache.operation='leagues'
              AND request.request_metadata->>'path'='/leagues'
              AND request.request_metadata->'query'->>'season'=%s
              AND cache.payload IS NOT NULL
            ORDER BY cache.request_fingerprint,request.requested_at DESC""",
        (PROVIDER, str(ACTIVE_SEASON)),
    ).fetchall()
    adopted = 0
    for fingerprint, response_hash, payload, observed_at, metadata in rows:
        query = metadata.get("query", {}) if isinstance(metadata, dict) else {}
        try:
            page_limit = int(query.get("limit", CATALOGUE_PAGE_LIMIT))
            page_offset = int(query.get("offset", 0))
        except (TypeError, ValueError):
            continue
        page_rows = _rows(payload)
        pagination = payload.get("pagination", {}) if isinstance(payload, dict) else {}
        total_count = int(pagination.get("totalCount", page_offset + len(page_rows)))
        connection.execute(
            """INSERT INTO provider_catalogue_pages
               (provider,season,page_limit,page_offset,state,request_fingerprint,
                response_hash,row_count,total_count,observed_at,completed_at)
               VALUES (%s,%s,%s,%s,'COMPLETE',%s,%s,%s,%s,%s,CURRENT_TIMESTAMP)
               ON CONFLICT (provider,season,page_limit,page_offset) DO NOTHING""",
            (
                PROVIDER,
                ACTIVE_SEASON,
                page_limit,
                page_offset,
                fingerprint,
                response_hash,
                len(page_rows),
                total_count,
                observed_at,
            ),
        )
        for entry in page_rows:
            provider_id = str(entry.get("id", "")).strip()
            provider_name = str(entry.get("name", "")).strip()
            if not provider_id or not provider_name:
                continue
            country = entry.get("country") if isinstance(entry.get("country"), dict) else {}
            seasons = entry.get("seasons") if isinstance(entry.get("seasons"), list) else []
            available_seasons = sorted(
                {
                    int(item["season"])
                    for item in seasons
                    if isinstance(item, dict) and isinstance(item.get("season"), int)
                }
            )
            connection.execute(
                """INSERT INTO provider_catalogue_entries
                   (provider,season,page_limit,page_offset,provider_competition_id,
                    provider_name,country_code,country_name,available_seasons,
                    response_hash,observed_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (provider,season,provider_competition_id) DO UPDATE SET
                     page_limit=EXCLUDED.page_limit,page_offset=EXCLUDED.page_offset,
                     provider_name=EXCLUDED.provider_name,country_code=EXCLUDED.country_code,
                     country_name=EXCLUDED.country_name,
                     available_seasons=EXCLUDED.available_seasons,
                     response_hash=EXCLUDED.response_hash,observed_at=EXCLUDED.observed_at""",
                (
                    PROVIDER,
                    ACTIVE_SEASON,
                    page_limit,
                    page_offset,
                    provider_id,
                    provider_name,
                    str(country.get("code", "")).strip() or None,
                    str(country.get("name", "")).strip() or None,
                    available_seasons,
                    response_hash,
                    observed_at,
                ),
            )
        adopted += 1
    return adopted


def adopt_retained_fixture_checkpoints(
    connection: psycopg.Connection[Any], *, as_of: datetime
) -> int:
    """Resume at the first page without a committed current-registry ingestion receipt."""
    horizon = london_horizon(as_of)
    registry_version = current_registry_version(connection)
    rows = connection.execute(
        """SELECT c.request_fingerprint,c.response_hash,c.observed_at,
                  q.request_metadata->'query',c.payload->'pagination',
                  EXISTS(SELECT 1 FROM fixture_discovery_page_ingestions i
                    WHERE i.request_fingerprint=c.request_fingerprint
                      AND i.response_hash=c.response_hash AND i.registry_version=%s)
           FROM provider_response_cache c
           JOIN LATERAL(SELECT request_metadata FROM provider_requests q
               WHERE q.request_fingerprint=c.request_fingerprint
               ORDER BY requested_at DESC LIMIT 1) q ON true
           WHERE c.provider=%s AND c.operation='matches'
             AND c.status IN ('SUCCESS_DATA','SUCCESS_EMPTY')
             AND q.request_metadata->>'path'='/matches'
             AND q.request_metadata->'query'->>'date'=ANY(%s::text[])
           ORDER BY c.request_fingerprint LIMIT 81""",
        (registry_version, PROVIDER, [str(day) for day in horizon]),
    ).fetchall()
    if len(rows) >= 81:
        raise RuntimeError("retained discovery metadata bound exceeded")
    by_date: dict[date, list[tuple[int, int, bool, datetime, str, str]]] = {}
    for fingerprint, digest, observed, query, pagination, ingested in rows:
        if query.get("limit") != FIXTURE_PAGE_LIMIT:
            continue
        total = pagination.get("totalCount")
        if not isinstance(total, int) or total < 0:
            raise ValueError("retained discovery total is not qualified")
        day = date.fromisoformat(query["date"])
        by_date.setdefault(day, []).append(
            (int(query.get("offset", 0)), total, ingested, observed, fingerprint, digest)
        )
    for day, pages in by_date.items():
        total = max(p[1] for p in pages)
        ingested_offsets = {p[0] for p in pages if p[2]}
        required = set(range(0, max(1, total), FIXTURE_PAGE_LIMIT))
        missing = sorted(required - ingested_offsets)
        latest = max(pages, key=lambda p: p[3])
        connection.execute(
            """INSERT INTO fixture_discovery_checkpoints
               (provider,registry_version,discovery_date,operation_mode,next_offset,
                total_count,state,last_successful_at,refresh_after,
                last_cache_fingerprint,last_response_hash)
               VALUES (%s,%s,%s,'BOOTSTRAP',%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (provider,registry_version,discovery_date) DO UPDATE SET
                 next_offset=EXCLUDED.next_offset,state=EXCLUDED.state,
                 total_count=EXCLUDED.total_count,refresh_after=EXCLUDED.refresh_after
               WHERE fixture_discovery_checkpoints.next_offset>EXCLUDED.next_offset
                  OR (fixture_discovery_checkpoints.state='COMPLETE'
                      AND EXCLUDED.state='PARTIAL_RESUMABLE')""",
            (
                PROVIDER,
                registry_version,
                day,
                missing[0] if missing else total,
                total,
                "PARTIAL_RESUMABLE" if missing else "COMPLETE",
                latest[3] if not missing else None,
                latest[3] + schedule_refresh_ttl(horizon.index(day)) if not missing else None,
                latest[4],
                latest[5],
            ),
        )
    return len(by_date)


def _catalogue_plan_from_database(
    connection: psycopg.Connection[Any], used_today: int
) -> CataloguePlan:
    rows = connection.execute(
        """SELECT page_offset,total_count FROM provider_catalogue_pages
           WHERE provider=%s AND season=%s AND page_limit=%s AND state='COMPLETE'
           ORDER BY page_offset""",
        (PROVIDER, ACTIVE_SEASON, CATALOGUE_PAGE_LIMIT),
    ).fetchall()
    total_count = max((int(row[1]) for row in rows), default=None)
    return build_catalogue_plan(
        acquired_offsets=(int(row[0]) for row in rows),
        total_count=total_count,
        used_today=used_today,
    )


def current_registry_version(connection: psycopg.Connection[Any]) -> str:
    row = connection.execute(
        """SELECT registry_version FROM canonical_country_registry
           ORDER BY created_at DESC,registry_version DESC LIMIT 1"""
    ).fetchone()
    return str(row[0]) if row else REGISTRY_VERSION


def finalize_country_registry_from_catalogue(
    connection: psycopg.Connection[Any], *, as_of: datetime
) -> dict[str, int | str]:
    """Finalize country states only after every catalogue page is durable.

    Unknown domestic-looking rows remain REVIEW_REQUIRED.  Absence is asserted
    only when complete catalogue evidence contains no unexplained candidate for
    the association.
    """

    plan = _catalogue_plan_from_database(connection, _usage_today(connection))
    if plan.missing_offsets:
        return {"status": "CATALOGUE_EVIDENCE_PENDING", "countries": len(COUNTRIES)}
    known_provider_ids = {target.highlightly_league_id for target in COMPETITIONS}
    statuses: list[tuple[str, str, str, str]] = []
    for country in COUNTRIES:
        rows = connection.execute(
            """SELECT provider_competition_id,provider_name,country_code,available_seasons
               FROM provider_catalogue_entries
               WHERE provider=%s AND season=%s AND country_code=%s""",
            (PROVIDER, ACTIVE_SEASON, country.country_code),
        ).fetchall()
        unexplained = []
        for provider_id, name, code, seasons in rows:
            if str(provider_id) in known_provider_ids:
                continue
            classification = classify_catalogue_candidate(
                {
                    "id": str(provider_id),
                    "name": str(name),
                    "country": {"code": str(code)},
                    "seasons": [{"season": int(value)} for value in seasons],
                }
            )
            if classification.status == "REVIEW_REQUIRED":
                unexplained.append(str(provider_id))
        pending_resolution = "REVIEW_REQUIRED" if unexplained else "PROVIDER_UNAVAILABLE"
        tier_one = (
            pending_resolution
            if country.tier_one_status == "CATALOGUE_EVIDENCE_PENDING"
            else country.tier_one_status
        )
        tier_two = (
            pending_resolution
            if country.tier_two_status == "CATALOGUE_EVIDENCE_PENDING"
            else country.tier_two_status
        )
        reason = (
            "COMPLETE_CATALOGUE_UNEXPLAINED_CANDIDATES_REQUIRE_REVIEW"
            if unexplained
            else "COMPLETE_CATALOGUE_NO_UNEXPLAINED_SUITABLE_CANDIDATE"
            if "PROVIDER_UNAVAILABLE" in {tier_one, tier_two}
            else country.reason
        )
        statuses.append((country.country_code, tier_one, tier_two, reason))
    with connection.transaction():
        for country in COUNTRIES:
            code, tier_one, tier_two, reason = next(
                item for item in statuses if item[0] == country.country_code
            )
            connection.execute(
                """INSERT INTO canonical_country_registry
                   (registry_version,country_name,country_code,confederation,
                    tier_one_status,tier_two_status,status_reason,audited_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (registry_version,country_code) DO UPDATE SET
                     tier_one_status=EXCLUDED.tier_one_status,
                     tier_two_status=EXCLUDED.tier_two_status,
                     status_reason=EXCLUDED.status_reason,
                     audited_at=EXCLUDED.audited_at,updated_at=CURRENT_TIMESTAMP""",
                (
                    COMPLETED_REGISTRY_VERSION,
                    country.country,
                    code,
                    country.confederation,
                    tier_one,
                    tier_two,
                    reason,
                    as_of,
                ),
            )
        connection.execute(
            """INSERT INTO canonical_competition_registry
               SELECT %s,registry_competition_id,competition_id,canonical_name,provider_name,
                      country_name,country_code,confederation,tier,provider,
                      provider_competition_id,active_season,available_seasons,
                      competition_class,registry_status,classification_reason,confidence,
                      product_enabled,fixture_discovery_enabled,history_enabled,model_eligible,
                      market_eligible,%s,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP
               FROM canonical_competition_registry source
               WHERE source.registry_version=%s
               ON CONFLICT (registry_version,registry_competition_id) DO NOTHING""",
            (COMPLETED_REGISTRY_VERSION, as_of, REGISTRY_VERSION),
        )
    return {
        "status": "COMPLETE",
        "countries": len(COUNTRIES),
        "review_required": sum(
            tier_one == "REVIEW_REQUIRED" or tier_two == "REVIEW_REQUIRED"
            for _, tier_one, tier_two, _ in statuses
        ),
        "provider_unavailable": sum(
            tier_one == "PROVIDER_UNAVAILABLE" for _, tier_one, _, _ in statuses
        ),
        "registry_version": COMPLETED_REGISTRY_VERSION,
    }


def build_fixture_population_plan(
    connection: psycopg.Connection[Any], *, as_of: datetime, used_today: int, catalogue_units: int
) -> FixturePopulationPlan:
    horizon = london_horizon(as_of)
    registry_version = current_registry_version(connection)
    rows = connection.execute(
        """SELECT discovery_date,operation_mode,next_offset,total_count,state,
                  last_successful_at,refresh_after
             FROM fixture_discovery_checkpoints
            WHERE provider=%s AND registry_version=%s
              AND discovery_date BETWEEN %s AND %s
            ORDER BY discovery_date""",
        (PROVIDER, registry_version, horizon[0], horizon[-1]),
    ).fetchall()
    checkpoints = [
        FixtureCheckpoint(
            row[0], PopulationMode(str(row[1])), int(row[2]), row[3], str(row[4]), row[5], row[6]
        )
        for row in rows
    ]
    retained_rows = connection.execute(
        """SELECT DISTINCT ON (query_date) query_date,page_offset,provider_rows,
                  total_count,source_observed_at
           FROM fixture_discovery_ingestion_debts
           WHERE registry_version=%s AND state='PENDING'
             AND query_date BETWEEN %s AND %s
           ORDER BY query_date,page_offset DESC,source_observed_at DESC LIMIT 8""",
        (registry_version, horizon[0], horizon[-1]),
    ).fetchall()
    retained_pages = [RetainedInventoryPage(*row) for row in retained_rows]
    persisted = connection.execute(
        """SELECT DISTINCT (fixture.kickoff_at AT TIME ZONE 'Europe/London')::date
             FROM fixtures fixture
             JOIN competition_seasons season ON season.id=fixture.competition_season_id
             JOIN canonical_competition_registry registry
               ON registry.competition_id=season.competition_id
              AND registry.registry_version=%s
              AND registry.product_enabled AND registry.fixture_discovery_enabled
            WHERE fixture.kickoff_at >= %s::date AT TIME ZONE 'Europe/London'
              AND fixture.kickoff_at < (%s::date + 1) AT TIME ZONE 'Europe/London'""",
        (registry_version, horizon[0], horizon[-1]),
    ).fetchall()
    return plan_fixture_population(
        as_of=as_of,
        checkpoints=checkpoints,
        persisted_dates=(row[0] for row in persisted),
        used_today=used_today,
        catalogue_units_executable=catalogue_units,
        retained_pages=retained_pages,
    )


def build_population_plan(
    connection: psycopg.Connection[Any], *, as_of: datetime
) -> dict[str, object]:
    adopted = adopt_retained_catalogue_pages(connection)
    adopted_fixture_dates = adopt_retained_fixture_checkpoints(connection, as_of=as_of)
    used = _usage_today(connection)
    catalogue = _catalogue_plan_from_database(connection, used)
    fixture = build_fixture_population_plan(
        connection,
        as_of=as_of,
        used_today=used,
        catalogue_units=len(catalogue.executable_offsets),
    )
    return {
        "status": fixture.state.value if catalogue.state == "COMPLETE" else catalogue.state,
        "policy_version": POPULATION_POLICY_VERSION,
        "registry_version": current_registry_version(connection),
        "catalogue": catalogue.serializable(),
        "fixture_bootstrap": fixture.serializable(),
        "retained_catalogue_pages_adopted": adopted,
        "retained_fixture_dates_adopted": adopted_fixture_dates,
        "automatic_paid_operations": "BLOCKED",
        "expected_monetary_cost_gbp": "0.00",
    }


def _persist_catalogue_checkpoint(
    connection: psycopg.Connection[Any], *, next_offset: int, total_count: int | None, state: str
) -> None:
    connection.execute(
        """INSERT INTO provider_catalogue_checkpoints
           (provider,season,page_limit,registry_version,next_offset,total_count,state,last_successful_at)
           VALUES (%s,%s,%s,%s,%s,%s,%s,CURRENT_TIMESTAMP)
           ON CONFLICT (provider,season,page_limit) DO UPDATE SET
             registry_version=EXCLUDED.registry_version,next_offset=EXCLUDED.next_offset,
             total_count=EXCLUDED.total_count,state=EXCLUDED.state,
             last_successful_at=EXCLUDED.last_successful_at,updated_at=CURRENT_TIMESTAMP""",
        (
            PROVIDER,
            ACTIVE_SEASON,
            CATALOGUE_PAGE_LIMIT,
            current_registry_version(connection),
            next_offset,
            total_count,
            state,
        ),
    )


def execute_catalogue_population(
    connection: psycopg.Connection[Any], environment: dict[str, str], *, as_of: datetime
) -> dict[str, object]:
    adopt_retained_catalogue_pages(connection)
    used = _usage_today(connection)
    plan = _catalogue_plan_from_database(connection, used)
    if not plan.executable_offsets:
        next_offset = plan.missing_offsets[0] if plan.missing_offsets else (plan.total_count or 0)
        _persist_catalogue_checkpoint(
            connection,
            next_offset=next_offset,
            total_count=plan.total_count,
            state="COMPLETE" if not plan.missing_offsets else "DEFERRED_BY_DEVELOPMENT_QUOTA",
        )
        registry = (
            finalize_country_registry_from_catalogue(connection, as_of=as_of)
            if not plan.missing_offsets
            else {"status": "CATALOGUE_EVIDENCE_PENDING"}
        )
        return {
            "status": plan.state,
            "executed_offsets": [],
            "plan": plan.serializable(),
            "registry": registry,
        }
    executor = BootstrapExecutor(connection, environment)
    executed: list[int] = []
    for offset in plan.executable_offsets:
        result = executor.highlightly.leagues(
            limit=CATALOGUE_PAGE_LIMIT,
            offset=offset,
            season=ACTIVE_SEASON,
            mode=AcquisitionMode.FREE_ONLY,
        )
        if result.status not in {
            AcquisitionStatus.SUCCESS_DATA,
            AcquisitionStatus.SUCCESS_EMPTY,
            AcquisitionStatus.CACHE_HIT,
        }:
            _persist_catalogue_checkpoint(
                connection,
                next_offset=offset,
                total_count=plan.total_count,
                state=(
                    "DEFERRED_BY_DEVELOPMENT_QUOTA"
                    if result.status is AcquisitionStatus.QUOTA_BLOCKED
                    else "FAILED_RETRYABLE"
                ),
            )
            break
        adopt_retained_catalogue_pages(connection)
        executed.append(offset)
    final = _catalogue_plan_from_database(connection, _usage_today(connection))
    next_offset = final.missing_offsets[0] if final.missing_offsets else (final.total_count or 0)
    _persist_catalogue_checkpoint(
        connection,
        next_offset=next_offset,
        total_count=final.total_count,
        state=(
            "COMPLETE"
            if not final.missing_offsets
            else "DEFERRED_BY_DEVELOPMENT_QUOTA"
            if not final.executable_offsets
            else "PARTIAL_RESUMABLE"
        ),
    )
    registry = (
        finalize_country_registry_from_catalogue(connection, as_of=as_of)
        if not final.missing_offsets
        else {"status": "CATALOGUE_EVIDENCE_PENDING"}
    )
    return {
        "status": final.state,
        "executed_offsets": executed,
        "plan": final.serializable(),
        "registry": registry,
    }


def _environment() -> dict[str, str]:
    values = load_local_environment()
    production = Path.cwd() / ".vercel" / ".env.production.local"
    if production.is_file():
        values = {**load_local_environment(production), **values}
    return values


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "live"))
    parser.add_argument("--environment", choices=tuple(DatabaseEnvironment), default="local")
    parser.add_argument("--as-of")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    environment = _environment()
    database_url = environment.get("DATABASE_URL_UNPOOLED") or environment.get("DATABASE_URL")
    if not database_url:
        print(json.dumps({"status": "BLOCKED", "reason": "database is not configured"}))
        return 1
    require_safe_migration(
        database_url,
        args.environment,
        allow_production_migration=args.environment == DatabaseEnvironment.PRODUCTION,
    )
    as_of = datetime.fromisoformat(args.as_of).astimezone(UTC) if args.as_of else datetime.now(UTC)
    try:
        with psycopg.connect(database_url, autocommit=True) as connection:
            if args.command == "plan":
                result = build_population_plan(connection, as_of=as_of)
            else:
                result = execute_catalogue_population(connection, environment, as_of=as_of)
    except (OSError, RuntimeError, ValueError, psycopg.Error) as error:
        print(json.dumps({"status": "FAILED", "reason": type(error).__name__}))
        return 1
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
