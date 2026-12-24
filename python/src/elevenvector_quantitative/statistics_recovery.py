"""M14.6 exact retained-only terminal recovery. No transport or scheduler invocation.

One fixture is one transaction: observations, availability and receipt either all
commit or all roll back. Availability uses the new recovery clock, never an old
retention timestamp. The retained version itself was durably committed earlier.
Nonlocal execution is denied unless the private administrator verifies an exact
signed recovery grant. Ordinary callers retain the original local-only guard.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from datetime import datetime
from pathlib import Path
from uuid import UUID

from .acquisition import response_hash
from .db_safety import LOCAL_HOSTS, DatabaseSafetyError
from .ingestion import HistoricalIngestionService, _hash, normalize_highlightly_statistics
from .process_statistics import validate_statistics
from .scheduler_budget import SchedulerCursor, start_budget
from .statistics_contract import MAX_UNPUBLISHED_STATISTICS_ROWS

EXECUTOR_VERSION = "m14.6-retained-recovery-v1"
MANIFEST = Path(__file__).resolve().parents[3] / "docs/audits/M14_5_TERMINAL_RECOVERY_MANIFEST.json"
MAX_BYTES = 750_000
MAX_RUNTIME = 45


def canonical_units():
    """The repository manifest is the only allowlist; callers cannot supply alternatives."""
    raw = MANIFEST.read_bytes()
    if (
        hashlib.sha256(raw).hexdigest()
        != "ef482d3f28fdee07c90c112a8fb0651c8efb43b994f145977e1849707c21c3d8"
    ):
        raise ValueError("RECOVERY_ALLOWLIST_INTEGRITY")
    rows = json.loads(raw)["fixtures"]
    if len(rows) != 7 or len({row["fixture_id"] for row in rows}) != 7:
        raise ValueError("RECOVERY_ALLOWLIST_INVALID")
    return {row["fixture_id"]: row for row in rows}


def recovery_identity(unit, original_attempt_id):
    data = [
        EXECUTOR_VERSION,
        unit["fixture_id"],
        str(original_attempt_id),
        unit["request_fingerprint"],
        unit["response_hash"],
    ]
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def recover_fixture(connection, fixture_id, *, authorization=None, dry_run=False):
    """Own one idle connection; a dry run uses a database READ ONLY transaction."""
    if getattr(connection, "football_budget", None) is not None:
        raise ValueError("RECOVERY_REQUIRES_DEDICATED_CONNECTION")
    old_factory = connection.cursor_factory
    connection.cursor_factory = SchedulerCursor
    start_budget(connection, time.monotonic() + MAX_RUNTIME)
    try:
        result = _recover_fixture(
            connection, fixture_id, authorization=authorization, dry_run=dry_run
        )
        result["application_bytes"] = connection.football_budget["bytes"]
        return result
    finally:
        connection.cursor_factory = old_factory
        del connection.football_budget


def _recover_fixture(connection, fixture_id, *, authorization=None, dry_run=False):
    """Recover one exact allowlisted terminal fixture; no network fallback exists."""
    from .recovery_admin import ReadOnlyInspection

    if isinstance(authorization, ReadOnlyInspection) and not dry_run:
        raise DatabaseSafetyError("M14.6 read-only authorization cannot execute")
    if authorization is None and connection.info.host not in LOCAL_HOSTS:
        raise DatabaseSafetyError("M14.6 Production recovery is not authorized")
    if connection.info.transaction_status.value != 0:
        raise ValueError("RECOVERY_REQUIRES_IDLE_CONNECTION")
    unit = canonical_units().get(str(fixture_id))
    if unit is None:
        raise ValueError("RECOVERY_FIXTURE_NOT_ALLOWLISTED")
    fid = UUID(unit["fixture_id"])
    started = time.monotonic()
    with connection.transaction():
        if dry_run:
            connection.execute("SET TRANSACTION READ ONLY")
        connection.execute("SET LOCAL statement_timeout = '40s'")
        connection.execute("SET LOCAL lock_timeout = '1s'")
        authorized_unit = None
        if authorization is not None:
            from .recovery_admin import authorize_unit

            authorized_unit = authorize_unit(connection, str(fid), authorization)
        if not dry_run:
            locked = connection.execute(
                "SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) LIMIT 1",
                (f"{EXECUTOR_VERSION}:{fid}",),
            ).fetchone()[0]
            if not locked:
                raise ValueError("RECOVERY_FIXTURE_BUSY")
        work = connection.execute(
            "SELECT state,attempts,reason FROM process_statistics_work WHERE fixture_id=%s "
            "LIMIT 1" + ("" if dry_run else " FOR UPDATE NOWAIT"),
            (fid,),
        ).fetchone()
        if work != ("TERMINAL", unit["original_attempt_number"], "INVALID_SCHEMA"):
            raise ValueError("RECOVERY_TERMINAL_PRECONDITION")
        attempt = connection.execute(
            "SELECT id,state,request_identity,provider_match_id,started_at,detail "
            "FROM process_statistics_attempts WHERE fixture_id=%s AND attempt_number=%s LIMIT 1",
            (fid, unit["original_attempt_number"]),
        ).fetchone()
        if (
            not attempt
            or attempt[1] != "INVALID_SCHEMA"
            or attempt[2] != unit["request_fingerprint"]
            or attempt[3] != unit["provider_match_id"]
            or attempt[5].get("response_hash") != unit["response_hash"]
            or attempt[5].get("request_fingerprint") != unit["request_fingerprint"]
            or (authorized_unit and str(attempt[0]) != authorized_unit["original_attempt_id"])
        ):
            raise ValueError("RECOVERY_ORIGINAL_ATTEMPT_MISMATCH")
        rid = recovery_identity(unit, attempt[0])
        if authorized_unit and rid != authorized_unit["recovery_identity"]:
            raise ValueError("RECOVERY_AUTHORIZED_IDENTITY_MISMATCH")
        previous = connection.execute(
            "SELECT inserted_rows,first_available_at,observation_ids FROM "
            "process_statistics_recovery_receipts WHERE recovery_identity=%s LIMIT 1",
            (rid,),
        ).fetchone()
        retained = connection.execute(
            "SELECT payload,observed_at,provider,operation,status FROM provider_response_versions "
            "WHERE request_fingerprint=%s AND response_hash=%s "
            "AND octet_length(payload::text)<=750000 LIMIT 1",
            (unit["request_fingerprint"], unit["response_hash"]),
        ).fetchone()
        if (
            not retained
            or retained[0] is None
            or retained[2:] != ("highlightly", "statistics", "SUCCESS_DATA")
            or response_hash(retained[0]) != unit["response_hash"]
            or retained[1] != datetime.fromisoformat(unit["observed_at"])
        ):
            raise ValueError("RECOVERY_RETAINED_INTEGRITY")
        body, observed_at = retained[:2]
        application_bytes = len(json.dumps(body, ensure_ascii=False).encode())
        if application_bytes > MAX_BYTES:
            raise ValueError("RECOVERY_APPLICATION_BUDGET")
        ingester = HistoricalIngestionService(connection)
        mapping = connection.execute(
            "SELECT fixture_id,mapping_state FROM provider_entity_mappings WHERE "
            "provider='highlightly' AND entity_type='FIXTURE' AND provider_entity_id=%s "
            "AND valid_to IS NULL LIMIT 1",
            (unit["provider_match_id"],),
        ).fetchone()
        if (
            not mapping
            or mapping[0] != fid
            or mapping[1] not in {"VERIFIED", "AUTO_HIGH_CONFIDENCE"}
        ):
            raise ValueError("RECOVERY_FIXTURE_MAPPING")
        teams = dict(
            connection.execute(
                "SELECT provider_entity_id,team_id FROM provider_entity_mappings "
                "WHERE provider='highlightly' AND entity_type='TEAM' AND valid_to IS NULL "
                "AND mapping_state IN ('VERIFIED','AUTO_HIGH_CONFIDENCE') "
                "AND team_id IN (SELECT home_team_id FROM fixtures WHERE id=%s "
                "UNION SELECT away_team_id FROM fixtures WHERE id=%s) "
                "ORDER BY provider_entity_id LIMIT 3",
                (fid, fid),
            ).fetchall()
        )
        expected_teams = {
            t["provider_team_id"]: UUID(t["team_id"]) for t in unit["expected_team_ids"]
        }
        if teams != expected_teams:
            raise ValueError("RECOVERY_TEAM_MAPPING")
        state, _ = validate_statistics(body, teams)
        normalized = normalize_highlightly_statistics(body)
        if (
            state != "COMPLETE"
            or len(normalized) != unit["expected_statistics_rows"]
            or len(normalized) > MAX_UNPUBLISHED_STATISTICS_ROWS
            or any(
                s.numeric_value is not None and not math.isfinite(s.numeric_value)
                for s in normalized
            )
        ):
            raise ValueError("RECOVERY_STATISTICS_VALIDATION")
        expected = {
            (
                teams[s.provider_team_id],
                s.provider_stat_name,
                _hash(
                    {
                        "key": s.canonical_stat_key,
                        "name": s.provider_stat_name,
                        "value": s.numeric_value,
                        "raw": s.raw_display_value,
                    }
                ),
            )
            for s in normalized
        }
        if len(expected) != len(normalized):
            raise ValueError("RECOVERY_DUPLICATE_OBSERVATION_IDENTITY")
        existing = _observations(connection, fid)
        if previous:
            if (
                previous[0] != len(expected)
                or {(r[1], r[2], r[3]) for r in existing} != expected
                or {r[0] for r in existing} != set(previous[2])
                or any(r[4] != previous[1] for r in existing)
            ):
                raise ValueError("RECOVERY_RECEIPT_EVIDENCE_CONFLICT")
            if time.monotonic() - started > MAX_RUNTIME:
                raise ValueError("RECOVERY_RUNTIME_BUDGET")
            return {
                "recovery_identity": rid,
                "inserted_rows": 0,
                "first_available_at": previous[1].isoformat(),
                "provider_calls": 0,
                "retained_payload_bytes": application_bytes,
                "outcome": "ALREADY_RECOVERED",
            }
        if existing:
            raise ValueError("RECOVERY_EXISTING_OBSERVATION_CONFLICT")
        recovered_at = connection.execute("SELECT clock_timestamp() LIMIT 1").fetchone()[0]
        if recovered_at < max(observed_at, attempt[4]):
            raise ValueError("RECOVERY_CLOCK_BEFORE_ACQUISITION")
        if dry_run:
            if time.monotonic() - started > MAX_RUNTIME:
                raise ValueError("RECOVERY_RUNTIME_BUDGET")
            return {
                "recovery_identity": rid,
                "outcome": "READY",
                "expected_rows": len(expected),
                "inserted_rows": 0,
                "provider_calls": 0,
                "retained_payload_bytes": application_bytes,
            }
        if authorization is not None:
            # Recheck time, independent signer and database authority immediately
            # before the first write, after all retained-evidence validation.
            authorize_unit(connection, str(fid), authorization)
        inserted = ingester.ingest_completed_statistics(
            fixture_id=fid,
            provider="highlightly",
            provider_fixture_id=unit["provider_match_id"],
            statistics_payload=body,
            observed_at=observed_at,
            durable_availability=True,
        )
        observations = _observations(connection, fid)
        if inserted != len(expected) or {(r[1], r[2], r[3]) for r in observations} != expected:
            raise ValueError("RECOVERY_PERSISTENCE_MISMATCH")
        # New publication clock after ingestion; every row and receipt share this
        # fixture transaction. No old availability rows are updated or substituted.
        available_at = connection.execute("SELECT clock_timestamp() LIMIT 1").fetchone()[0]
        for row in observations:
            ingester._persist_historical_availability(
                source_domain="TEAM_STATS",
                source_record_id=row[0],
                fixture_id=fid,
                ingested_at=observed_at,
                source_observed_at=None,
                correction=False,
                durable_availability=True,
                first_available_at=available_at,
            )
        connection.execute(
            "INSERT INTO process_statistics_recovery_receipts (recovery_identity,fixture_id,"
            "original_attempt_id,request_fingerprint,response_hash,recovered_at,first_available_at,"
            "observation_ids,inserted_rows,outcome,executor_version) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'COMPLETE',%s)",
            (
                rid,
                fid,
                attempt[0],
                unit["request_fingerprint"],
                unit["response_hash"],
                recovered_at,
                available_at,
                [r[0] for r in observations],
                inserted,
                EXECUTOR_VERSION,
            ),
        )
        if time.monotonic() - started > MAX_RUNTIME:
            raise ValueError("RECOVERY_RUNTIME_BUDGET")
    return {
        "recovery_identity": rid,
        "inserted_rows": inserted,
        "outcome": "COMPLETE",
        "first_available_at": available_at.isoformat(),
        "provider_calls": 0,
        "retained_payload_bytes": application_bytes,
        "runtime_seconds": time.monotonic() - started,
    }


def _observations(connection, fixture_id):
    return connection.execute(
        "SELECT t.id,t.team_id,t.provider_stat_name,t.content_hash,a.model_available_at "
        "FROM team_match_statistics t LEFT JOIN historical_evidence_availability a "
        "ON a.source_domain='TEAM_STATS' AND a.source_record_id=t.id "
        "WHERE t.fixture_id=%s ORDER BY t.id LIMIT %s",
        (fixture_id, MAX_UNPUBLISHED_STATISTICS_ROWS + 1),
    ).fetchall()
