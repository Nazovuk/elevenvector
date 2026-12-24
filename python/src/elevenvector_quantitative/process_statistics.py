"""Forward completion evidence; no historical sweep or independent clock."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, timedelta

from psycopg.types.json import Jsonb

from .acquisition import (
    AcquisitionMode,
    AcquisitionRequest,
    AcquisitionService,
    AcquisitionStatus,
    CacheState,
    response_hash,
)
from .adapters import HighlightlyAdapter
from .ingestion import HistoricalIngestionService, _hash, normalize_highlightly_statistics
from .persistence import PostgresAcquisitionStore
from .scheduler_budget import SchedulerYield, preflight, runtime_preflight
from .statistics_contract import MAX_STATISTICS_PER_TEAM

WORK_LIMIT = 3
MAX_ATTEMPTS = 3
MAX_DAILY_STATISTICS_CALLS = 60
COOLDOWN = timedelta(hours=6)
WORK_ESTIMATE = 420_000
REQUIRED_FIELDS = frozenset({"shots_on_target", "possession", "key_passes"})


def retry_at(instant):
    """Six elapsed hours; London DST never changes the retry admission interval."""
    return instant.astimezone(UTC) + COOLDOWN


def validate_statistics(payload, teams):
    """Validate provider structure before using the unchanged canonical normalizer."""
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return "INVALID_SCHEMA", {}
    if not rows:
        return "EMPTY", {}
    if (
        len(rows) != 2
        or any(
            not isinstance(row, dict)
            or not isinstance(row.get("team"), dict)
            or str(row["team"].get("id")) not in teams
            or not isinstance(row.get("statistics"), list)
            or len(row["statistics"]) > MAX_STATISTICS_PER_TEAM
            or any(
                not isinstance(stat, dict)
                or not isinstance(stat.get("displayName") or stat.get("name"), str)
                or not (stat.get("displayName") or stat.get("name")).strip()
                or isinstance(stat.get("value"), bool)
                or not isinstance(stat.get("value"), (str, int, float, type(None)))
                for stat in row["statistics"]
            )
            for row in rows
        )
        or len({str(row["team"].get("id")) for row in rows}) != 2
    ):
        return "INVALID_SCHEMA", {}
    provider_teams = {str(row["team"]["id"]) for row in rows}
    if len({teams[team] for team in provider_teams}) != 2:
        return "INVALID_SCHEMA", {}
    normalized = normalize_highlightly_statistics(payload)
    coverage = {
        team: sorted(
            {
                stat.canonical_stat_key
                for stat in normalized
                if stat.provider_team_id == team
                and stat.numeric_value is not None
                and stat.canonical_stat_key in REQUIRED_FIELDS
            }
        )
        for team in sorted(provider_teams)
    }
    complete = all(set(fields) == REQUIRED_FIELDS for fields in coverage.values())
    return ("COMPLETE" if complete else "PARTIAL"), coverage


def resume_committed_publications(connection, now):
    """Finish current forward work, never terminal recovery or a new acquisition.

    The latest immutable response and its exact normalized observation identities
    prove that canonicalization committed. Otherwise the original retry path owns
    the interrupted attempt. Existing retry cooldowns remain authoritative.
    """
    candidates = connection.execute(
        "SELECT w.fixture_id,w.attempts,a.id,a.detail,a.provider_match_id,a.request_identity "
        "FROM process_statistics_work w JOIN process_statistics_attempts a "
        "ON a.fixture_id=w.fixture_id AND a.attempt_number=w.attempts "
        "WHERE (w.state='IN_FLIGHT' OR (w.state='RETRY' AND w.reason='INTERRUPTED' "
        "AND w.retry_after<=%s)) AND a.http_status=200 "
        "AND a.detail->>'response_hash' IS NOT NULL "
        "ORDER BY w.eligible_at,w.fixture_id LIMIT 3",
        (now,),
    ).fetchall()
    outcomes = []
    for fixture_id, attempts, attempt_id, detail, provider_id, fingerprint in candidates:
        preflight(connection, 80_000)
        runtime_preflight(connection, 3)
        ingestion = HistoricalIngestionService(connection)
        cached = PostgresAcquisitionStore(connection).get_cache_version(
            fingerprint, detail["response_hash"]
        )
        if cached is None:
            continue
        if response_hash(cached.payload) != detail["response_hash"]:
            raise ValueError("STATISTICS_RETAINED_HASH_MISMATCH")
        teams = ingestion._fixture_team_mappings(fixture_id, "highlightly")
        state, coverage = validate_statistics(cached.payload, teams)
        if state not in {"COMPLETE", "PARTIAL"}:
            continue
        expected = {
            (
                teams[stat.provider_team_id],
                stat.provider_stat_name,
                _hash(
                    {
                        "key": stat.canonical_stat_key,
                        "name": stat.provider_stat_name,
                        "value": stat.numeric_value,
                        "raw": stat.raw_display_value,
                    }
                ),
            )
            for stat in normalize_highlightly_statistics(cached.payload)
        }
        committed = connection.execute(
            "SELECT t.team_id,t.provider_stat_name,t.content_hash FROM team_match_statistics t "
            "JOIN process_statistics_observations o ON o.statistic_id=t.id "
            "WHERE t.fixture_id=%s AND t.provider='highlightly' "
            "AND t.provider_fixture_id=%s ORDER BY t.id LIMIT %s",
            (fixture_id, provider_id, 2 * MAX_STATISTICS_PER_TEAM + 1),
        ).fetchall()
        if not expected or not expected.issubset(set(committed)):
            continue
        published = ingestion.publish_completed_statistics(fixture_id)
        finished = connection.execute("SELECT clock_timestamp() LIMIT 1").fetchone()[0]
        retry = state == "PARTIAL" and attempts < MAX_ATTEMPTS
        detail = {
            **detail,
            "canonical_rows": len(expected),
            "field_availability": coverage,
            "first_available_at": published.isoformat(),
            "publication_resumed": True,
            "retry_after": retry_at(finished).isoformat() if retry else None,
        }
        with connection.transaction():
            connection.execute(
                "UPDATE process_statistics_attempts SET state=%s,finished_at=%s,detail=%s "
                "WHERE id=%s",
                (state, finished, Jsonb(detail), attempt_id),
            )
            connection.execute(
                "UPDATE process_statistics_work SET state=%s,reason=%s,retry_after=%s,"
                "updated_at=%s WHERE fixture_id=%s",
                (
                    "COMPLETE" if state == "COMPLETE" else "RETRY" if retry else "TERMINAL",
                    state,
                    retry_at(finished) if retry else None,
                    finished,
                    fixture_id,
                ),
            )
        outcomes.append({"fixture_id": str(fixture_id), "state": state, **detail})
    return outcomes


def acquire_process_statistics(connection, environment, *, transport):
    # The canonical scheduler owns the session advisory lock. Intent and result
    # are separate durable transactions; interruption never becomes completion.
    now = connection.execute("SELECT clock_timestamp() LIMIT 1").fetchone()[0]
    resumed = resume_committed_publications(connection, now)
    with connection.transaction():
        interrupted = connection.execute(
            "UPDATE process_statistics_work SET state=CASE WHEN attempts>=3 THEN 'TERMINAL' "
            "ELSE 'RETRY' END,reason='INTERRUPTED',retry_after=%s,updated_at=%s "
            "WHERE fixture_id IN (SELECT fixture_id FROM process_statistics_work "
            "WHERE state='IN_FLIGHT' ORDER BY eligible_at,fixture_id LIMIT 3) "
            "RETURNING fixture_id,attempts",
            (retry_at(now), now),
        ).fetchall()
        for fixture_id, number in interrupted:
            connection.execute(
                "UPDATE process_statistics_attempts SET state='INTERRUPTED',finished_at=%s "
                "WHERE fixture_id=%s AND attempt_number=%s AND state='IN_FLIGHT'",
                (now, fixture_id, number),
            )
    rows = connection.execute(
        "SELECT w.fixture_id,w.attempts,m.provider_entity_id,"
        "f.home_team_id,f.away_team_id,w.reason "
        "FROM process_statistics_work w JOIN fixtures f ON f.id=w.fixture_id "
        "LEFT JOIN LATERAL (SELECT provider_entity_id FROM provider_entity_mappings "
        "WHERE provider='highlightly' AND entity_type='FIXTURE' AND fixture_id=f.id "
        "AND valid_to IS NULL AND mapping_state IN ('VERIFIED','AUTO_HIGH_CONFIDENCE') "
        "ORDER BY provider_entity_id LIMIT 1) m ON true "
        "WHERE w.state IN ('PENDING','RETRY') AND w.attempts<3 "
        "AND (w.retry_after IS NULL OR w.retry_after<=%s) "
        "AND f.fixture_status='COMPLETED' "
        "AND EXISTS(SELECT 1 FROM canonical_competition_registry g "
        "JOIN competition_seasons s ON s.competition_id=g.competition_id "
        "WHERE s.id=f.competition_season_id AND g.product_enabled AND g.registry_status='ACTIVE' "
        "AND g.registry_version=(SELECT registry_version FROM canonical_country_registry "
        "ORDER BY created_at DESC,registry_version DESC LIMIT 1)) "
        "ORDER BY COALESCE(w.retry_after,w.eligible_at),w.fixture_id LIMIT %s",
        (now, WORK_LIMIT - len(resumed)),
    ).fetchall()
    outcomes = list(resumed)
    connection.football_statistics_receipt = {
        "selected": len(rows) + len(resumed),
        "publications_resumed": len(resumed),
        "attempts_started": 0,
        "provider_attempts": 0,
        "outcomes": outcomes,
    }
    for fixture_id, attempts, provider_id, home, away, prior_reason in rows:
        ingestion = HistoricalIngestionService(connection)
        teams = ingestion._fixture_team_mappings(fixture_id, "highlightly")
        if (
            not provider_id
            or not re.fullmatch(r"[0-9]{1,20}", provider_id)
            or int(provider_id) <= 0
            or set(teams.values()) != {home, away}
        ):
            connection.execute(
                "UPDATE process_statistics_work SET state='RETRY',reason='IDENTITY_NOT_VERIFIED',"
                "retry_after=%s,updated_at=%s WHERE fixture_id=%s",
                (retry_at(now), now, fixture_id),
            )
            outcomes.append({"fixture_id": str(fixture_id), "state": "IDENTITY_NOT_VERIFIED"})
            continue
        if not connection.autocommit or connection.info.transaction_status.value != 0:
            raise ValueError("STATISTICS_SERVICE_REQUIRES_AUTOCOMMIT")
        store = PostgresAcquisitionStore(connection)
        request = AcquisitionRequest(
            provider="highlightly",
            operation="statistics",
            base_url="https://soccer.highlightly.net",
            path=f"/statistics/{provider_id}",
        )
        cached = None
        retained_request = None
        if prior_reason == "INTERRUPTED":
            retained_request = connection.execute(
                "SELECT r.id,r.response_hash,r.http_status,"
                "r.request_metadata->'response_diagnostics' FROM provider_requests r "
                "WHERE r.provider='highlightly' AND r.operation='statistics' "
                "AND r.request_fingerprint=%s AND r.created_at>=(SELECT started_at "
                "FROM process_statistics_attempts WHERE fixture_id=%s "
                "AND attempt_number=%s LIMIT 1) "
                "ORDER BY r.created_at DESC,r.id DESC LIMIT 1",
                (request.fingerprint(), fixture_id, attempts),
            ).fetchone()
            if retained_request and retained_request[1] and retained_request[2] == 200:
                # Recover the exact durable version even if interruption preceded
                # the mutable latest-cache pointer update.
                cached = store.get_cache_version(request.fingerprint(), retained_request[1])
            elif retained_request is None:
                prior = connection.execute(
                    "SELECT detail->>'response_hash',http_status,detail->'diagnostics',"
                    "detail->>'provider_request_id' FROM process_statistics_attempts "
                    "WHERE fixture_id=%s AND attempt_number=%s LIMIT 1",
                    (fixture_id, attempts),
                ).fetchone()
                if prior and prior[0]:
                    cached = store.get_cache_version(request.fingerprint(), prior[0])
                    retained_request = (prior[3], prior[0], prior[1], prior[2])
                else:
                    cached = store.get_cache(request.fingerprint())
        recovery = cached is not None and validate_statistics(cached.payload, teams)[0] in {
            "COMPLETE",
            "PARTIAL",
        }
        if not recovery and not environment.get("HIGHLIGHTLY_API_KEY"):
            return {"state": "BLOCKED_CREDENTIAL_NOT_AVAILABLE", "attempts": len(outcomes)}
        preflight(connection, WORK_ESTIMATE)
        runtime_preflight(connection, 13)
        # Refuse before durable attempt intent; refused work is not a provider attempt.
        if not recovery and len(transport.calls) >= 4:
            raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")
        from .football_scheduler import shared_daily_usage, unaccounted_statistics_calls

        statistics_calls = connection.execute(
            "SELECT count(*) FROM provider_requests WHERE provider='highlightly' "
            "AND operation='statistics' AND result_state IN ('SUCCEEDED','FAILED','RATE_LIMITED') "
            "AND requested_at>=date_trunc('day',%s::timestamptz AT TIME ZONE 'UTC') "
            "AT TIME ZONE 'UTC' LIMIT 1",
            (now,),
        ).fetchone()[0]
        statistics_calls += unaccounted_statistics_calls(connection, now)
        if not recovery and (
            shared_daily_usage(connection, now) >= 80
            or statistics_calls >= MAX_DAILY_STATISTICS_CALLS
        ):
            return {
                "state": "QUOTA_DEFERRED",
                "attempts": len(outcomes),
                "continuation_required": True,
                "service_obligation_satisfied": False,
            }
        service = AcquisitionService(transport, store=store, max_attempts=1)
        adapter = HighlightlyAdapter(service, environment.get("HIGHLIGHTLY_API_KEY"))
        identity = request.fingerprint()
        with connection.transaction():
            connection.execute(
                "UPDATE process_statistics_work SET state='IN_FLIGHT',attempts=attempts+1,"
                "updated_at=%s WHERE fixture_id=%s",
                (now, fixture_id),
            )
            attempt_id = connection.execute(
                "INSERT INTO process_statistics_attempts(fixture_id,attempt_number,"
                "provider_match_id,"
                "request_identity) VALUES(%s,%s,%s,%s) RETURNING id",
                (fixture_id, attempts + 1, provider_id, identity),
            ).fetchone()[0]
        connection.football_statistics_receipt["attempts_started"] += 1
        calls_before = len(transport.calls)
        transport.statistics_attempt_id = attempt_id
        try:
            result = (
                service._cache_result(request, cached, CacheState.HIT)
                if recovery
                else adapter.statistics(provider_id, mode=AcquisitionMode.FREE_ONLY)
            )
        except SchedulerYield:
            if len(transport.calls) == calls_before:
                connection.football_statistics_receipt["attempts_started"] -= 1
                with connection.transaction():
                    connection.execute(
                        "DELETE FROM process_statistics_attempts WHERE id=%s", (attempt_id,)
                    )
                    connection.execute(
                        "UPDATE process_statistics_work SET state='RETRY',attempts=attempts-1 "
                        "WHERE fixture_id=%s",
                        (fixture_id,),
                    )
            raise
        finally:
            transport.statistics_attempt_id = None
            connection.football_statistics_receipt["provider_attempts"] += (
                len(transport.calls) - calls_before
            )
        if recovery and retained_request:
            result = replace(
                result,
                provider_request_id=str(retained_request[0]),
                http_status=retained_request[2],
                response_diagnostics=retained_request[3] or {},
            )
        state, coverage = "TERMINAL_PROVIDER_FAILURE", {}
        if result.status in {
            AcquisitionStatus.SUCCESS_DATA,
            AcquisitionStatus.SUCCESS_EMPTY,
            AcquisitionStatus.CACHE_HIT,
        }:
            if result.status == AcquisitionStatus.SUCCESS_EMPTY and result.payload is None:
                state = "EMPTY"
            else:
                state, coverage = validate_statistics(result.payload, teams)
        elif result.status == AcquisitionStatus.NOT_FOUND:
            state = "NOT_FOUND"
        elif result.status in {AcquisitionStatus.TRANSIENT_ERROR, AcquisitionStatus.RATE_LIMITED}:
            state = "TRANSPORT_FAILURE"
        elif result.status == AcquisitionStatus.PARSE_ERROR:
            state = "INVALID_SCHEMA"
        acquired_at = connection.execute("SELECT clock_timestamp() LIMIT 1").fetchone()[0]
        retry = (
            state in {"PARTIAL", "EMPTY", "NOT_FOUND", "TRANSPORT_FAILURE"}
            and attempts + 1 < MAX_ATTEMPTS
        )
        detail = {
            "field_availability": coverage,
            "canonical_rows": 0,
            "provider_request_id": result.provider_request_id,
            "request_fingerprint": result.fingerprint,
            "diagnostics": result.response_diagnostics or {},
            "retained_recovery": recovery,
            "response_hash": result.response_hash,
            "quota_charge": (
                result.request_units
                if result.request_units or len(transport.calls) == calls_before
                else None
            ),
            "conservative_quota_debit": len(transport.calls) - calls_before,
            "retry_after": (retry_at(acquired_at)).isoformat() if retry else None,
            "first_available_at": None,
        }
        # Preserve the exact response reference before canonicalization/publication,
        # including recovery attempts which make no new provider request row.
        connection.execute(
            "UPDATE process_statistics_attempts SET http_status=%s,detail=%s WHERE id=%s",
            (result.http_status, Jsonb(detail), attempt_id),
        )
        if state in {"COMPLETE", "PARTIAL"}:
            detail["canonical_rows"] = ingestion.ingest_completed_statistics(
                fixture_id=fixture_id,
                provider="highlightly",
                provider_fixture_id=provider_id,
                statistics_payload=result.payload,
                observed_at=acquired_at,
                durable_availability=True,
            )
            published_at = ingestion.publish_completed_statistics(fixture_id)
            detail["first_available_at"] = published_at.isoformat() if published_at else None
        finished_at = connection.execute("SELECT clock_timestamp() LIMIT 1").fetchone()[0]
        detail["retry_after"] = (retry_at(finished_at)).isoformat() if retry else None
        with connection.transaction():
            connection.execute(
                "UPDATE process_statistics_attempts SET state=%s,http_status=%s,"
                "finished_at=%s,detail=%s "
                "WHERE id=%s",
                (state, result.http_status, finished_at, Jsonb(detail), attempt_id),
            )
            connection.execute(
                "UPDATE process_statistics_work SET state=%s,reason=%s,retry_after=%s,"
                "updated_at=%s "
                "WHERE fixture_id=%s",
                (
                    "COMPLETE" if state == "COMPLETE" else "RETRY" if retry else "TERMINAL",
                    state,
                    retry_at(finished_at) if retry else None,
                    finished_at,
                    fixture_id,
                ),
            )
        outcomes.append({"fixture_id": str(fixture_id), "state": state, **detail})
        if transport.stopped:
            break
    return {
        "state": "SERVICED" if outcomes else "NO_WORK",
        "attempts": connection.football_statistics_receipt["attempts_started"],
        "fixtures_considered": len(outcomes),
        "provider_attempts": connection.football_statistics_receipt["provider_attempts"],
        "outcomes": outcomes,
        "continuation_required": len(rows) + len(resumed) == WORK_LIMIT,
    }
