"""Exact fixture change evidence; absence never means cancellation or retirement."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from .acquisition import AcquisitionMode, AcquisitionResult, AcquisitionStatus, response_hash
from .adapters import HighlightlyAdapter
from .bootstrap import _fixture_status, _provider_id
from .universe_population import current_registry_version

PROVENANCE_POLICY = "fixture-change-provenance-v1.0.0"
STALE_STATE = "STALE_PROVENANCE_REQUIRED"
NORMAL_EXACT_DAILY_CAP = 1
STALE_AGE = timedelta(days=7)


def _validate_exact_identity(
    connection: psycopg.Connection[Any], fixture_id: UUID, match: dict[str, Any]
) -> None:
    from .bootstrap import _mapping_target

    row = connection.execute(
        """SELECT f.home_team_id,f.away_team_id,s.competition_id,s.season_label
           FROM fixtures f JOIN competition_seasons s ON s.id=f.competition_season_id
           WHERE f.id=%s AND EXISTS(SELECT 1 FROM canonical_competition_registry g
             WHERE g.competition_id=s.competition_id AND g.registry_version=%s
               AND g.product_enabled AND g.fixture_discovery_enabled
               AND g.registry_status='ACTIVE') LIMIT 1""",
        (fixture_id, current_registry_version(connection)),
    ).fetchone()
    aliases = [
        _mapping_target(connection, "highlightly", kind, _provider_id(match.get(key)))
        for kind, key in (("TEAM", "homeTeam"), ("TEAM", "awayTeam"), ("COMPETITION", "league"))
    ]
    safe = {"VERIFIED", "AUTO_HIGH_CONFIDENCE", "AUTO_PROVISIONAL"}
    if row is None or any(a is None or a[1] not in safe for a in aliases):
        raise ValueError("unresolved immutable fixture identity")
    if tuple(a[0] for a in aliases) + (str(match["league"].get("season")),) != tuple(row):
        raise ValueError("conflicting immutable fixture identity")


def retry_delay(kickoff: datetime, as_of: datetime) -> timedelta:
    if kickoff.tzinfo is None or as_of.tzinfo is None:
        raise ValueError("fixture provenance timestamps must be aware")
    age = as_of - kickoff
    if age <= timedelta(days=1):
        return timedelta(hours=6)
    if age <= timedelta(days=3):
        return timedelta(days=1)
    if age <= STALE_AGE:
        return timedelta(days=3)
    return timedelta(days=7)


def record_observation(
    connection: psycopg.Connection[Any],
    fixture_id: UUID,
    *,
    state: str,
    basis: str,
    fingerprint: str,
    digest: str,
    evidence: dict[str, Any],
    source_observed_at: datetime | None = None,
    next_retry_at: datetime | None = None,
) -> bool:
    return (
        connection.execute(
            """INSERT INTO fixture_lifecycle_observations
           (fixture_id,lifecycle_state,basis,request_fingerprint,response_hash,
            source_observed_at,next_retry_at,policy_version,evidence)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT DO NOTHING RETURNING id""",
            (
                fixture_id,
                state,
                basis,
                fingerprint,
                digest,
                source_observed_at,
                next_retry_at,
                PROVENANCE_POLICY,
                Jsonb(evidence),
            ),
        ).fetchone()
        is not None
    )


def mark_unresolved(
    connection: psycopg.Connection[Any],
    fixture_id: UUID,
    *,
    fingerprint: str,
    evidence: dict[str, Any],
    as_of: datetime,
) -> bool:
    """Preserve absence/unknown provenance without changing canonical football status."""
    row = connection.execute(
        """SELECT f.kickoff_at FROM fixtures f WHERE f.id=%s
           AND f.fixture_status NOT IN ('COMPLETED','CANCELLED','ABANDONED')
           AND NOT EXISTS(SELECT 1 FROM fixture_current_results r
                          WHERE r.fixture_id=f.id AND r.result_finality='FINAL') LIMIT 1""",
        (fixture_id,),
    ).fetchone()
    if row is None:
        return False
    return record_observation(
        connection,
        fixture_id,
        state=STALE_STATE,
        basis="NON_AUTHORITATIVE_ABSENCE",
        fingerprint=fingerprint,
        digest=response_hash(evidence),
        evidence=evidence,
        next_retry_at=as_of + retry_delay(row[0], as_of),
    )


def record_discovery_identity(
    connection: psycopg.Connection[Any], fixture_id: UUID, match: dict[str, Any]
) -> None:
    """Preserve initial/exact discovery identity even when mutable acquisition cache expires."""
    now = datetime.now(UTC)
    row = connection.execute(
        """SELECT f.kickoff_at,f.fixture_status,EXISTS(SELECT 1 FROM fixture_current_results r
                  WHERE r.fixture_id=f.id AND r.result_finality='FINAL')
           FROM fixtures f WHERE f.id=%s LIMIT 1""",
        (fixture_id,),
    ).fetchone()
    state = (
        "TERMINAL_RESULT"
        if row[2]
        else "TERMINAL_NO_RESULT"
        if row[1] in {"CANCELLED", "ABANDONED"}
        else "POSTPONED"
        if row[1] == "POSTPONED"
        else "ACTIVE"
    )
    evidence = {
        k: match[k]
        for k in ("id", "date", "league", "homeTeam", "awayTeam", "state", "round")
        if k in match
    }
    record_observation(
        connection,
        fixture_id,
        state=state,
        basis="EXACT_DISCOVERY_IDENTITY",
        fingerprint="highlightly-fixture:" + _provider_id(match),
        digest=response_hash(evidence),
        evidence=evidence,
        next_retry_at=None
        if state.startswith("TERMINAL")
        else max(now + retry_delay(row[0], now), row[0] + timedelta(hours=3)),
    )


def stale_candidates(
    connection: psycopg.Connection[Any],
    as_of: datetime,
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Bounded audit queue includes not-due and blocked identities; never hides them."""
    if not 1 <= limit <= 500:
        raise ValueError("stale audit limit must be 1..500")
    rows = connection.execute(
        """SELECT f.id,m.provider_entity_id,f.kickoff_at,f.fixture_status,
                  p.lifecycle_state,p.basis,p.next_retry_at,p.recorded_at
           FROM fixtures f JOIN competition_seasons s ON s.id=f.competition_season_id
           JOIN provider_entity_mappings m ON m.fixture_id=f.id AND m.provider='highlightly'
             AND m.entity_type='FIXTURE' AND m.valid_to IS NULL
             AND m.mapping_state IN ('VERIFIED','AUTO_HIGH_CONFIDENCE','AUTO_PROVISIONAL')
           LEFT JOIN fixture_current_lifecycle p ON p.fixture_id=f.id
           WHERE f.kickoff_at<=%s AND f.fixture_status NOT IN ('CANCELLED','ABANDONED')
             AND (f.kickoff_at<%s OR p.lifecycle_state='STALE_PROVENANCE_REQUIRED')
             AND NOT EXISTS(SELECT 1 FROM fixture_current_results r
                            WHERE r.fixture_id=f.id AND r.result_finality='FINAL')
             AND EXISTS(SELECT 1 FROM canonical_competition_registry g
                        WHERE g.competition_id=s.competition_id AND g.registry_version=%s
                          AND g.product_enabled AND g.fixture_discovery_enabled
                          AND g.registry_status='ACTIVE')
           ORDER BY CASE WHEN p.fixture_id IS NULL OR p.next_retry_at<=%s THEN 0 ELSE 1 END,
                    p.next_retry_at NULLS FIRST,f.kickoff_at,f.id LIMIT %s""",
        (
            as_of - timedelta(hours=3),
            as_of - STALE_AGE,
            current_registry_version(connection),
            as_of,
            limit,
        ),
    ).fetchall()
    return [
        {
            "fixture_id": r[0],
            "provider_fixture_id": r[1],
            "kickoff_at": r[2],
            "fixture_status": r[3],
            "lifecycle_state": r[4] or STALE_STATE,
            "basis": r[5] or "AGE_REQUIRES_CHANGE_PROVENANCE",
            "next_retry_at": r[6],
            "last_observed_at": r[7],
            "due": r[4] is None or (r[6] is not None and r[6] <= as_of),
        }
        for r in rows
    ]


def reconcile_exact_response(
    connection: psycopg.Connection[Any],
    *,
    fixture_id: UUID,
    provider_fixture_id: str,
    result: AcquisitionResult,
) -> dict[str, Any]:
    """Only exact immutable identity can change football state; retain every outcome."""
    from .result_lifecycle import ingest_result_page

    now = datetime.now(UTC)
    digest = result.response_hash or response_hash(result.payload)
    if digest != response_hash(result.payload):
        raise ValueError("exact fixture response hash mismatch")
    with connection.transaction():
        old = connection.execute(
            "SELECT kickoff_at,fixture_status FROM fixtures WHERE id=%s LIMIT 1 FOR UPDATE",
            (fixture_id,),
        ).fetchone()
        if old is None:
            raise ValueError("exact lookup cannot discover new fixtures")
        previous = connection.execute(
            """SELECT lifecycle_state,basis FROM fixture_lifecycle_observations
               WHERE fixture_id=%s AND request_fingerprint=%s AND response_hash=%s
                 AND policy_version=%s LIMIT 1""",
            (fixture_id, result.fingerprint, digest, PROVENANCE_POLICY),
        ).fetchone()
        if previous:
            return {
                "state": previous[0],
                "basis": previous[1],
                "duplicate": True,
                "new_results": 0,
                "contract_valid": previous[1] == "EXACT_PROVIDER_STATE",
            }
        state, basis, valid, new_results = STALE_STATE, "LOOKUP_ERROR", False, 0
        retry = None  # Errors/identity conflicts require review, never a request loop.
        evidence: dict[str, Any] = {
            "status": result.status.value,
            "http_status": result.http_status,
        }
        if result.status in {
            AcquisitionStatus.SUCCESS_DATA,
            AcquisitionStatus.SUCCESS_EMPTY,
            AcquisitionStatus.CACHE_HIT,
        }:
            rows = result.payload if isinstance(result.payload, list) else None
            if rows == []:
                basis = "NON_AUTHORITATIVE_ABSENCE"
                retry = now + retry_delay(old[0], now)
            elif isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict):
                match = rows[0]
                evidence["match"] = {
                    k: match[k]
                    for k in ("id", "date", "league", "homeTeam", "awayTeam", "state", "round")
                    if k in match
                }
                try:
                    with connection.transaction():
                        if _provider_id(match) != provider_fixture_id:
                            raise ValueError("wrong provider fixture ID")
                        mapping = connection.execute(
                            """SELECT fixture_id FROM provider_entity_mappings
                               WHERE provider='highlightly' AND entity_type='FIXTURE'
                                 AND provider_entity_id=%s AND valid_to IS NULL LIMIT 2""",
                            (provider_fixture_id,),
                        ).fetchall()
                        if mapping != [(fixture_id,)]:
                            raise ValueError("exact provider alias conflict")
                        _validate_exact_identity(connection, fixture_id, match)
                        source = _fixture_status(match)
                        raw_status = str(match.get("state", {}).get("description", ""))
                        if raw_status not in {
                            "Not started",
                            "Postponed",
                            "Cancelled",
                            "Abandoned",
                            "Finished",
                        }:
                            raise ValueError("unqualified provider lifecycle status")
                        counts = ingest_result_page(
                            connection, {"data": [match]}, result.observed_at
                        )
                        if counts["unresolved"]:
                            raise ValueError("immutable identity or result conflict")
                        current = connection.execute(
                            """SELECT f.kickoff_at,f.fixture_status,
                                      EXISTS(SELECT 1 FROM fixture_current_results r
                                         WHERE r.fixture_id=f.id AND r.result_finality='FINAL')
                               FROM fixtures f WHERE f.id=%s LIMIT 1""",
                            (fixture_id,),
                        ).fetchone()
                        if current[1] != source:
                            raise ValueError("provider result was not reconciled")
                        new_results = counts["new_results"]
                        state = (
                            "TERMINAL_RESULT"
                            if current[2]
                            else "TERMINAL_NO_RESULT"
                            if source in {"CANCELLED", "ABANDONED"}
                            else "POSTPONED"
                            if source == "POSTPONED"
                            else "RESCHEDULED"
                            if current[0] != old[0]
                            else STALE_STATE
                            if current[0] < now - timedelta(hours=3)
                            else "ACTIVE"
                        )
                        basis, valid = "EXACT_PROVIDER_STATE", True
                        retry = (
                            None
                            if state.startswith("TERMINAL")
                            else max(
                                now + retry_delay(current[0], now), current[0] + timedelta(hours=3)
                            )
                        )
                except (ValueError, KeyError, TypeError):
                    basis = "IDENTITY_OR_STATUS_CONFLICT"
            else:
                basis = "EXACT_LOOKUP_CONTRACT_MISMATCH"
        record_observation(
            connection,
            fixture_id,
            state=state,
            basis=basis,
            fingerprint=result.fingerprint,
            digest=digest,
            evidence=evidence,
            source_observed_at=result.observed_at,
            next_retry_at=retry,
        )
        return {
            "state": state,
            "basis": basis,
            "contract_valid": valid,
            "new_results": new_results,
            "duplicate": False,
        }


def exact_lookup(
    connection: psycopg.Connection[Any],
    adapter: HighlightlyAdapter,
    candidate: dict[str, Any],
    *,
    retain: Any = None,
) -> dict[str, Any]:
    """Caller owns quota preflight and run cap; pending receipt blocks uncertain retries."""
    now = datetime.now(UTC)
    fixture_id = candidate["fixture_id"]
    current = connection.execute(
        "SELECT basis,next_retry_at FROM fixture_current_lifecycle WHERE fixture_id=%s LIMIT 1",
        (fixture_id,),
    ).fetchone()
    if current is not None and (current[1] is None or current[1] > now):
        return {
            "state": STALE_STATE,
            "basis": "NOT_DUE_OR_REVIEW_REQUIRED",
            "contract_valid": False,
            "new_results": 0,
            "units": 0,
        }
    record_observation(
        connection,
        fixture_id,
        state=STALE_STATE,
        basis="LOOKUP_PENDING",
        fingerprint="exact-attempt:" + str(fixture_id) + ":" + now.isoformat(),
        digest=response_hash({"attempted_at": now.isoformat()}),
        evidence={"attempted_at": now.isoformat()},
    )
    result = adapter.fixture_status(
        candidate["provider_fixture_id"], mode=AcquisitionMode.FREE_ONLY
    )
    if retain:
        retain(result)  # Durable local response precedes canonical reconciliation.
    outcome = reconcile_exact_response(
        connection,
        fixture_id=fixture_id,
        provider_fixture_id=candidate["provider_fixture_id"],
        result=result,
    )
    if outcome.get("duplicate"):
        record_observation(
            connection,
            fixture_id,
            state=outcome["state"],
            basis="REUSED_OWNED_RESPONSE",
            fingerprint="exact-reuse:" + str(fixture_id) + ":" + now.isoformat(),
            digest=result.response_hash or response_hash(result.payload),
            evidence={"original_fingerprint": result.fingerprint, "basis": outcome["basis"]},
            source_observed_at=result.observed_at,
            next_retry_at=None
            if outcome["state"].startswith("TERMINAL")
            else now + retry_delay(candidate["kickoff_at"], now),
        )
    return {
        **outcome,
        "provider_fixture_id": candidate["provider_fixture_id"],
        "units": result.request_units,
        "http_status": result.http_status,
    }
