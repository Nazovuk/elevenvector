"""Resumable football and governed Shadow market scheduler."""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from psycopg.types.json import Jsonb

from .acquisition import UrllibTransport, decode_http_entity
from .discovery_pages import (
    DISCOVERY_DEBT_ATOMIC_RUNTIME_SECONDS,
)
from .features import PredictionStage
from .operational_features import EvidenceBoundExceeded, operational_engine
from .process_statistics import acquire_process_statistics
from .product_refresh import (
    acquire_scheduled_shadow_markets,
    ingest_next_discovery_debt,
    scheduled_shadow_market_due_rows,
)
from .registry import (
    CalibrationBundle,
    CompatibilityError,
    RegistryRole,
    RegistryService,
    apply_calibrators,
    build_prediction_snapshot,
    infer_with_artifact,
)
from .result_lifecycle import refresh_results
from .scheduler_budget import (
    FEATURE_ESTIMATE,
    PHASE_ESTIMATES,
    RUNTIME_SAFETY_SECONDS,
    SchedulerYield,
    preflight,
    record,
    remaining,
    runtime_atomic_section,
    runtime_preflight,
    runtime_remaining,
    size,
    start_budget,
)
from .shadow import (
    ProspectiveValidity,
    ShadowService,
    StageSchedulePolicy,
    validate_prospective_prediction,
)
from .weekly_bulletin import acquire_weekly_bulletin

POLICY_VERSION = "football-scheduler-v1.14.2-process-statistics"
B3_HASH = "6a30f3881b638257b79874dfbca6b575fce87ae4cde7d43d93250b36bf4abf10"
DISCOVERY_CALLS = 2
LIFECYCLE_CALLS = 2
FEATURE_LIMIT = 8
DECISION_FIXTURE_LIMIT = 16
DECISION_MAX_SNAPSHOTS = DECISION_FIXTURE_LIMIT * 7
DECISION_PHASE_RUNTIME_SECONDS = 10
GLOBAL_CALLS = 4
RUN_SECONDS = 45
NETWORK_DEADLINE_RESERVE_SECONDS = 5
PROVIDER_CONNECT_TIMEOUT_SECONDS = 3
PROVIDER_READ_TIMEOUT_SECONDS = 7
NETWORK_OPERATION_ALLOWANCE_SECONDS = (
    PROVIDER_CONNECT_TIMEOUT_SECONDS + PROVIDER_READ_TIMEOUT_SECONDS
)
NETWORK_PHASE_RUNTIME_HEADROOM_SECONDS = (
    NETWORK_OPERATION_ALLOWANCE_SECONDS + NETWORK_DEADLINE_RESERVE_SECONDS - RUNTIME_SAFETY_SECONDS
)
LOCK = "elevenvector-football-scheduler"
SCHEDULER_KEY = "football-production"
FAIRNESS_DEFER_REASONS = frozenset(
    {"APPLICATION_BUDGET_CONTINUATION", "RUNTIME_BUDGET_CONTINUATION"}
)
FAIRNESS_RUNTIME_RESERVE_SECONDS = 10
CANONICAL_PHASES = (
    "debt",
    "near",
    "features",
    "market",
    "decision",
    "lifecycle",
    "statistics",
    "far",
)
MAX_ELIGIBLE_PHASE_WAIT_CYCLES = len(CANONICAL_PHASES)
NETWORK_CAPABLE_PHASES = frozenset({"near", "market", "lifecycle", "statistics", "far"})
DEBT_PHASE_PROVIDER_ROW_LIMIT = 100
DEBT_PHASE_CHUNK_LIMIT = 12
DEBT_SUBCHUNK_APPLICATION_ESTIMATE = 100_000


def fairness_debts(connection):
    rows = connection.execute(
        """SELECT phase,defer_reason,originating_run_id,deferred_at,wait_cycles
           FROM football_scheduler_phase_service_debts
           WHERE scheduler_key=%s
           ORDER BY deferred_at,
             array_position(
               ARRAY['debt','near','features','market','decision','lifecycle','statistics','far']::text[],phase
             )
           LIMIT 9""",
        (SCHEDULER_KEY,),
    ).fetchall()
    if len(rows) > len(CANONICAL_PHASES):
        raise RuntimeError("SCHEDULER_FAIRNESS_STATE_BOUND_EXCEEDED")
    return [
        {
            "phase": row[0],
            "reason": row[1],
            "originating_run_id": str(row[2]),
            "deferred_at": row[3].isoformat(),
            "wait_cycles": row[4],
        }
        for row in rows
    ]


def prioritize_owed_phases(phases, debts):
    owed = [row["phase"] for row in debts]
    return list(dict.fromkeys(owed + list(phases)))


def _next_owed_phase(phases, owed_phases):
    return next((phase for phase in phases if phase in owed_phases), None)


def retained_debt_selection_policy(connection):
    """Inventory first, with one historical background opportunity every fourth run."""
    today = connection.execute(
        "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/London')::date LIMIT 1"
    ).fetchone()[0]
    pending = connection.execute(
        """SELECT EXISTS(
                 SELECT 1 FROM fixture_discovery_ingestion_debts
                 WHERE state='PENDING' AND query_date BETWEEN %s AND %s::date+7
               ), EXISTS(
                 SELECT 1 FROM fixture_discovery_ingestion_debts
                 WHERE state='PENDING' AND query_date<%s
               ) LIMIT 1""",
        (today, today, today),
    ).fetchone()
    has_inventory, has_historical = pending
    recent = connection.execute(
        """SELECT detail->'phases'->'debt'->>'selection_policy',
                  detail->'phases'->'debt'->>'date'
           FROM football_scheduler_runs
           WHERE state<>'RUNNING' AND detail->'phases'->'debt'->>'date' IS NOT NULL
           ORDER BY started_at DESC,id DESC LIMIT 3"""
    ).fetchall()
    last_date = str(recent[0][1]) if recent else None
    inventory_streak = len(recent) == 3 and all(
        row[0] in {"INVENTORY", "CURRENT"} for row in recent
    )
    if has_inventory and (not has_historical or not inventory_streak):
        mode = "INVENTORY"
    elif has_historical:
        mode = "HISTORICAL"
    else:
        mode = "FIFO"
    return {
        "mode": mode,
        "date": today,
        "last_serviced_date": last_date,
        "background": mode == "HISTORICAL" and has_inventory,
    }


def service_retained_debt(connection, remaining_phases, owed_phases, *, inventory_only=False):
    """Service one freshness-selected retained page through bounded atomic subchunks.

    D0-D7 pages take inventory priority. Historical FIFO receives a short
    background opportunity after at most three inventory debt runs.
    """
    budget = getattr(connection, "football_budget", None)
    phase_bytes_start = budget["bytes"] if budget is not None else 0
    chunks = []
    totals = {
        "rows_processed": 0,
        "canonicalized": 0,
        "excluded": 0,
        "unresolved": 0,
    }
    remaining_pages = 0
    last_result = {}
    stop_reason = "NO_RUNNABLE_DEBT"
    runtime_before_next = runtime_remaining(connection)
    selection = retained_debt_selection_policy(connection)
    if inventory_only:
        selection = {**selection, "mode": "INVENTORY", "background": False}
    connection.football_debt_selection_mode = selection["mode"]
    connection.football_debt_selection_date = selection["date"]
    try:
        chunk_limit = 2 if selection.get("background") else DEBT_PHASE_CHUNK_LIMIT
        for attempt in range(1, chunk_limit + 1):
            result = ingest_next_discovery_debt(connection)
            last_result = result
            state = str(result.get("state", "UNKNOWN"))
            rows = int(result.get("rows_processed", 0))
            end = int(result.get("next_row_index", 0))
            remaining_pages = int(result.get("remaining_pages", 0))
            if state == "NO_WORK":
                stop_reason = "NO_RUNNABLE_DEBT"
                break
            chunk = {
                "attempt": attempt,
                "date": result.get("date"),
                "offset": result.get("offset"),
                "cursor_start": end - rows,
                "cursor_end": end,
                "provider_rows_scanned": rows,
                "governed_rows_committed": int(result.get("canonicalized", 0)),
                "excluded": int(result.get("excluded", 0)),
                "unresolved": int(result.get("unresolved", 0)),
                "state": state,
            }
            chunks.append(chunk)
            for key in totals:
                totals[key] += int(result.get(key, 0))
            if "next_row_index" not in result:
                stop_reason = "GOVERNED_DEFER_OR_FAILURE"
                break
            if state in {"PAGE_TERMINAL", "ORPHANED_RETAINED_PAYLOAD"}:
                stop_reason = "CURRENT_DEBT_TERMINAL"
                break
            if state != "CHUNK_COMMITTED":
                stop_reason = "GOVERNED_DEFER_OR_FAILURE"
                break
            if totals["rows_processed"] >= DEBT_PHASE_PROVIDER_ROW_LIMIT:
                stop_reason = "PHASE_PROVIDER_ROW_LIMIT"
                break
            if attempt == chunk_limit:
                stop_reason = "PHASE_CHUNK_LIMIT"
                break
            owed = _next_owed_phase(remaining_phases, owed_phases)
            byte_reserve = PHASE_ESTIMATES[owed] if owed else 0
            runtime_reserve = FAIRNESS_RUNTIME_RESERVE_SECONDS if owed else 0
            runtime_before_next = runtime_remaining(connection)
            try:
                preflight(
                    connection,
                    DEBT_SUBCHUNK_APPLICATION_ESTIMATE + byte_reserve,
                )
                runtime_preflight(
                    connection,
                    DISCOVERY_DEBT_ATOMIC_RUNTIME_SECONDS + runtime_reserve,
                )
            except SchedulerYield as error:
                stop_reason = str(error)
                break
    finally:
        del connection.football_debt_selection_mode
        del connection.football_debt_selection_date
    phase_bytes_end = budget["bytes"] if budget is not None else phase_bytes_start
    first_chunk = chunks[0] if chunks else {}
    last_chunk = chunks[-1] if chunks else {}
    return {
        "state": (
            "NO_WORK"
            if not chunks
            else chunks[-1]["state"]
            if stop_reason == "CURRENT_DEBT_TERMINAL"
            else "PHASE_PARTIAL"
        ),
        **totals,
        "date": first_chunk.get("date"),
        "offset": first_chunk.get("offset"),
        "cursor_start": first_chunk.get("cursor_start"),
        "next_row_index": last_chunk.get("cursor_end"),
        "provider_rows": last_result.get("provider_rows"),
        "remaining_pages": remaining_pages,
        "provider_calls": 0,
        "selection_policy": selection["mode"],
        "selection_date": str(selection["date"]),
        "last_serviced_date": selection["last_serviced_date"],
        "chunks_attempted": len(chunks),
        "chunks_committed": len(chunks),
        "chunks": chunks,
        "stop_reason": stop_reason,
        "application_bytes_before": phase_bytes_start,
        "application_bytes_after": phase_bytes_end,
        "runtime_headroom_before_next_admission": runtime_before_next,
        "phase_provider_row_limit": DEBT_PHASE_PROVIDER_ROW_LIMIT,
        "phase_chunk_limit": chunk_limit,
        **({"reason": last_result["reason"]} if "reason" in last_result else {}),
    }


def record_service_debt(connection, phase, reason, run_id):
    if reason not in FAIRNESS_DEFER_REASONS:
        return
    budget = getattr(connection, "football_budget", None)
    audit = budget["audit"] if budget is not None else False
    if budget is not None:
        budget["audit"] = True
    try:
        connection.execute(
            """INSERT INTO football_scheduler_phase_service_debts
               (scheduler_key,phase,defer_reason,originating_run_id)
               VALUES (%s,%s,%s,%s)
               ON CONFLICT(scheduler_key,phase) DO UPDATE SET
                 defer_reason=EXCLUDED.defer_reason,
                 wait_cycles=football_scheduler_phase_service_debts.wait_cycles+1,
                 updated_at=CURRENT_TIMESTAMP""",
            (SCHEDULER_KEY, phase, reason, run_id),
        )
    finally:
        if budget is not None:
            budget["audit"] = audit


def satisfy_service_debt(connection, phase):
    budget = getattr(connection, "football_budget", None)
    audit = budget["audit"] if budget is not None else False
    if budget is not None:
        budget["audit"] = True
    try:
        return (
            connection.execute(
                """DELETE FROM football_scheduler_phase_service_debts
                   WHERE scheduler_key=%s AND phase=%s RETURNING 1""",
                (SCHEDULER_KEY, phase),
            ).fetchone()
            is not None
        )
    finally:
        if budget is not None:
            budget["audit"] = audit


def usage(connection, now):
    return int(
        connection.execute(
            "SELECT coalesce(sum(actual_units),0) FROM usage_ledger "
            "WHERE provider='highlightly' "
            "AND occurred_at>=date_trunc('day',%s::timestamptz) LIMIT 1",
            (now,),
        ).fetchone()[0]
    )


def shared_daily_usage(connection, now, *, statistics_reservation=None):
    recorded = int(
        connection.execute(
            """SELECT GREATEST(
                 (SELECT coalesce(sum(actual_units),0) FROM usage_ledger
                  WHERE provider IN ('highlightly','odds_api_io','the_odds_api')
                    AND occurred_at>=date_trunc('day',%s::timestamptz)),
                 (SELECT count(*) FROM provider_requests
                  WHERE provider IN ('highlightly','odds_api_io','the_odds_api')
                    AND result_state IN ('SUCCEEDED','FAILED','RATE_LIMITED')
                    AND requested_at>=date_trunc('day',%s::timestamptz))
               ) LIMIT 1""",
            (now, now),
        ).fetchone()[0]
    )

    return recorded + unaccounted_statistics_calls(connection, now, statistics_reservation)


def unaccounted_statistics_calls(connection, now, reservation=None):
    """Uncertain sent intent costs one unit until a matching HTTP audit exists."""
    return int(
        connection.execute(
            "SELECT count(*) FROM process_statistics_attempts a "
            "WHERE a.started_at<(date_trunc('day',%s::timestamptz AT TIME ZONE 'UTC') "
            "AT TIME ZONE 'UTC')+interval '1 day' "
            "AND COALESCE(a.finished_at,clock_timestamp())>=date_trunc('day',%s::timestamptz "
            "AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' "
            "AND a.id IS DISTINCT FROM %s::uuid "
            "AND COALESCE((a.detail->>'conservative_quota_debit')::int,1)>0 "
            "AND NOT EXISTS(SELECT 1 FROM provider_requests r "
            "WHERE r.provider='highlightly' AND r.operation='statistics' "
            "AND r.result_state IN ('SUCCEEDED','FAILED','RATE_LIMITED') "
            "AND r.request_fingerprint=a.request_identity AND r.created_at>=a.started_at "
            "AND r.created_at<=COALESCE(a.finished_at,'infinity'::timestamptz)) LIMIT 1",
            (now, now, reservation),
        ).fetchone()[0]
    )


def network_phase_preflight(connection, network_deadline):
    """Admit a provider operation only when its full timeout fits safely."""
    budget = getattr(connection, "football_budget", None)
    clock = budget["clock"] if budget is not None else time.monotonic
    now = clock()
    if now >= network_deadline:
        raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")
    if budget is not None and network_deadline - now < NETWORK_OPERATION_ALLOWANCE_SECONDS:
        raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")


class ProviderCallBudgetYield(SchedulerYield):
    """No call slot remains in this execution; persist the existing runtime debt."""

    def __init__(self):
        super().__init__("RUNTIME_BUDGET_CONTINUATION")


class GovernedTransport:
    """One shared hard ceiling across all football phases, including retries."""

    def __init__(self, transport, connection, deadline):
        self.transport = transport
        self.connection = connection
        self.deadline = deadline
        self.calls: list[dict[str, Any]] = []
        self.stopped = False

    def send(self, request):
        url = urlsplit(request.url)
        statistics = url.hostname == "soccer.highlightly.net" and bool(
            re.fullmatch(r"/statistics/[0-9]+", url.path)
        )
        football = url.hostname == "soccer.highlightly.net" and (
            url.path == "/matches" or url.path.startswith("/matches/")
        )
        market = url.hostname == "api.odds-api.io" and url.path in ("/v3/events", "/v3/odds/multi")
        if url.scheme != "https" or not (football or market or statistics):
            raise RuntimeError("FOOTBALL_ENDPOINT_NOT_ALLOWED")
        if self.stopped:
            raise RuntimeError("FOOTBALL_NETWORK_BUDGET_EXHAUSTED")
        if len(self.calls) >= GLOBAL_CALLS:
            raise ProviderCallBudgetYield()
        # The request's 3s connect + 7s read allowance must fit before the
        # existing network deadline. That deadline still leaves three seconds
        # before the scheduler's 43s internal boundary for bounded persistence
        # and finalization.
        network_phase_preflight(self.connection, self.deadline)
        used = (
            shared_daily_usage(
                self.connection,
                datetime.now(UTC),
                statistics_reservation=getattr(self, "statistics_attempt_id", None),
            )
            if statistics and getattr(self, "statistics_attempt_id", None)
            else shared_daily_usage(self.connection, datetime.now(UTC))
        )
        if used >= 80:
            self.stopped = True
            raise RuntimeError("FOOTBALL_RESERVE_STOP")
        preflight(self.connection, 180_000)  # Retention/ingestion room before any live request.
        item = {
            "path": url.path,
            "query": url.query if football else "REDACTED",
            "http_status": None,
        }
        self.calls.append(item)
        if statistics:
            request = replace(request, response_byte_limit=16_384)
        if market:
            # Keep the existing retention allowance for immutable outcome writes.
            request = replace(
                request, response_byte_limit=max(1, remaining(self.connection) - 180_001)
            )
        try:
            response = self.transport.send(request)
        except Exception:
            self.stopped = True
            raise
        item["http_status"] = response.status_code
        if market or statistics:
            raw_size = len(response.body)
            allowance = max(0, remaining(self.connection) - raw_size - 180_000)
            decoded = decode_http_entity(
                response, min(16_384 if statistics else 750_000, allowance)
            )
            # Identity/already-decoded bodies occupy one allocation; gzip wire
            # bytes and decoded entity bytes are both counted. No secret ledger.
            extra = (
                decoded.decoded_bytes
                if not response.content_decoded
                and next(
                    (
                        v.strip().lower()
                        for k, v in response.headers.items()
                        if k.lower() == "content-encoding"
                    ),
                    "identity",
                )
                == "gzip"
                else 0
            )
            record(
                self.connection,
                "STATISTICS_HTTP_ENTITY" if statistics else "MARKET_HTTP_ENTITY",
                0,
                raw_size + extra,
                0,
            )
            response = decoded
        if not 200 <= response.status_code < 300 and not (
            statistics and response.status_code == 404
        ):
            self.stopped = True
        return response


def discovery_work(work, today, *, far=False):
    """One near resume slot and one next/far hole slot; missing dates cannot starve."""
    ordered = sorted(work, key=lambda r: (r["date"], r["next_offset"]))
    if not far:
        near = [r for r in ordered if r["date"] <= str(today + timedelta(days=1))]
        return (near or ordered)[:1]
    holes = [r for r in ordered if r["reason"] == "DATE_MISSING_FROM_CANONICAL_HORIZON"]
    return (holes or ordered)[:1]


def discover(connection, environment, now, transport, *, far=False):
    """One weekly job; legacy far slots do not run an independent acquisition."""
    if far:
        return {"state": "NO_WORK", "pages": 0, "provider_calls": 0}
    return acquire_weekly_bulletin(
        connection,
        environment,
        as_of=now,
        transport=transport,
        used_today=usage(connection, now),
    )


def due_fixtures(connection, now):
    return connection.execute(
        """SELECT f.id,f.kickoff_at,s.competition_id,f.home_team_id,f.away_team_id
           FROM fixtures f JOIN competition_seasons s ON s.id=f.competition_season_id
           WHERE f.fixture_status='SCHEDULED' AND f.kickoff_at>%s AND f.kickoff_at<=%s
             AND EXISTS(SELECT 1 FROM canonical_competition_registry g
               WHERE g.competition_id=s.competition_id AND g.product_enabled
                 AND g.registry_status='ACTIVE' AND g.registry_version=(
                   SELECT registry_version FROM canonical_country_registry
                   ORDER BY created_at DESC,registry_version DESC LIMIT 1))
             AND NOT EXISTS(SELECT 1 FROM football_materialization_attempts a
               WHERE a.fixture_id=f.id AND a.kickoff_at=f.kickoff_at AND a.artifact_hash=%s
                 AND a.retry_after>%s AND a.state<>'EVIDENCE_READ_BUDGET_EXCEEDED')
           ORDER BY EXISTS (
               SELECT 1 FROM fixture_feature_readiness r
               WHERE r.fixture_id=f.id AND r.kickoff_at=f.kickoff_at
                 AND r.prediction_stage='EARLY')
             OR EXISTS (SELECT 1 FROM football_materialization_attempts a
               WHERE a.fixture_id=f.id AND a.kickoff_at=f.kickoff_at AND a.artifact_hash=%s),
             f.kickoff_at,f.id LIMIT 8""",
        (
            now + StageSchedulePolicy().safety_buffer,
            now + StageSchedulePolicy().early_offset,
            B3_HASH,
            now,
            B3_HASH,
        ),
    ).fetchall()


def feature_selection_counts(connection, now):
    """One projected aggregate; snapshot service is distinct from model admission."""
    row = connection.execute(
        """WITH candidates AS (
             SELECT f.id, f.kickoff_at>%s stage_eligible,
               EXISTS(SELECT 1 FROM canonical_competition_registry g
                 WHERE g.competition_id=s.competition_id AND g.product_enabled
                   AND g.registry_status='ACTIVE' AND g.registry_version=(
                     SELECT registry_version FROM canonical_country_registry
                     ORDER BY created_at DESC,registry_version DESC LIMIT 1)) governed,
               EXISTS(SELECT 1 FROM fixture_feature_readiness r
                 WHERE r.fixture_id=f.id AND r.kickoff_at=f.kickoff_at
                   AND r.prediction_stage='EARLY') existing_feature,
               a.state attempt_state, a.retry_after=f.kickoff_at immutable_context,
               coalesce(a.retry_after>%s AND a.state<>'EVIDENCE_READ_BUDGET_EXCEEDED',false)
                 retry_suppressed
             FROM fixtures f JOIN competition_seasons s ON s.id=f.competition_season_id
             LEFT JOIN football_materialization_attempts a ON a.fixture_id=f.id
               AND a.kickoff_at=f.kickoff_at AND a.artifact_hash=%s
             WHERE f.fixture_status='SCHEDULED' AND f.kickoff_at>%s AND f.kickoff_at<=%s
           ) SELECT count(*),count(*) FILTER(WHERE governed AND stage_eligible),
               count(*) FILTER(WHERE governed AND stage_eligible AND existing_feature),
               count(*) FILTER(WHERE governed AND stage_eligible AND retry_suppressed),
               count(*) FILTER(WHERE governed AND stage_eligible AND NOT retry_suppressed
                 AND NOT existing_feature AND attempt_state IS NULL),
               count(*) FILTER(WHERE governed AND stage_eligible AND NOT retry_suppressed
                 AND (existing_feature OR attempt_state IS NOT NULL)),
               count(*) FILTER(WHERE governed AND NOT stage_eligible),
               count(*) FILTER(WHERE governed AND stage_eligible AND retry_suppressed
                 AND immutable_context AND attempt_state='ARTIFACT_OR_FEATURE_INCOMPATIBLE'),
               count(*) FILTER(WHERE governed AND stage_eligible AND attempt_state IS NOT NULL)
             FROM candidates LIMIT 1""",
        (
            now + StageSchedulePolicy().safety_buffer,
            now,
            B3_HASH,
            now,
            now + StageSchedulePolicy().early_offset,
        ),
    ).fetchone()
    return {
        "input_candidates": row[0],
        "window_eligible": row[0],
        "policy_eligible": row[1],
        "existing_feature": row[2],
        "rejected_retry_policy": row[3],
        "serviceable_first_service": row[4],
        "retry_candidates": row[5],
        "immutable_incompatible_skips": row[7],
        "existing_attempts": row[8],
        "rejected_other": row[0] - row[1] - row[6],
        # These are model-output gates, never first-feature selection filters.
        "rejected_stage": row[6],
        "rejected_history": 0,
        "rejected_scope": 0,
        "rejected_data_class": 0,
        "selected": 0,
        "started": 0,
        "executed": 0,
        "inserted": 0,
        "first_feature_services": 0,
        "shadow_inserts": 0,
        "prospective_inserts": 0,
        "defer_reasons": {},
        "outcome_reasons": {},
        "status": "FEATURE_SERVICE_NO_PROGRESS",
    }


def materialize(connection, now, commit, deadline):
    receipt = feature_selection_counts(connection, now)
    connection.football_feature_receipt = receipt
    rows = due_fixtures(connection, now)
    receipt["selected"] = len(rows)
    if not rows:
        receipt["status"] = (
            "FEATURE_SERVICE_NO_PROGRESS"
            if receipt["serviceable_first_service"] > 0
            else "NO_SERVICEABLE_FEATURE_WORK"
        )
        return []
    artifact_row = connection.execute(
        "SELECT id FROM model_artifacts WHERE artifact_hash=%s "
        "AND status IN ('SHADOW_ELIGIBLE','PRODUCTION_ELIGIBLE') LIMIT 2",
        (B3_HASH,),
    ).fetchall()
    if len(artifact_row) != 1:
        raise RuntimeError("CERTIFIED_B3_AUTHORITY_UNAVAILABLE")
    registry = RegistryService(connection)
    artifact = registry.get_model_artifact(artifact_row[0][0])
    engine = operational_engine(connection)
    outcomes = []
    for fixture_id, kickoff, competition, home, away in rows:
        if time.monotonic() >= deadline:
            receipt["defer_reasons"]["RUNTIME_BUDGET_CONTINUATION"] = len(rows) - len(outcomes)
            connection.football_next_fixture = str(fixture_id)
            break
        cutoff = now
        if not StageSchedulePolicy().due(PredictionStage.EARLY, kickoff, cutoff):
            receipt["rejected_stage"] += 1
            continue
        first_service = not connection.execute(
            "SELECT EXISTS(SELECT 1 FROM fixture_feature_readiness WHERE fixture_id=%s "
            "AND kickoff_at=%s AND prediction_stage='EARLY') LIMIT 1",
            (fixture_id, kickoff),
        ).fetchone()[0]
        feature = None
        feature_inserted = False
        prospective_inserted = False
        prediction = None
        scope_incompatible = False
        state = "FEATURE_READY"
        try:
            cached_component = engine.evidence.components.get((cutoff, competition))
            # A reused complete component avoids the input-read allowance.
            # Every actual statement still enforces the unchanged byte ceiling.
            estimate = (
                FEATURE_ESTIMATE // 2
                if cached_component and {home, away} <= cached_component[0]
                else FEATURE_ESTIMATE
            )
            preflight(connection, estimate)
        except SchedulerYield as error:
            receipt["defer_reasons"][str(error)] = len(rows) - len(outcomes)
            connection.football_next_fixture = str(fixture_id)
            break
        receipt["started"] += 1
        # Each fixture is atomic; a failed fixture does not roll back preceding fixtures.
        try:
            with connection.transaction():
                existing = connection.execute(
                    """SELECT p.id FROM prediction_snapshots p
                       JOIN fixture_feature_readiness r ON r.fixture_id=p.fixture_id
                         AND r.feature_hash=(SELECT content_hash FROM feature_snapshots
                                             WHERE id=p.feature_snapshot_id LIMIT 1)
                       WHERE p.fixture_id=%s AND p.model_artifact_id=%s
                         AND p.prediction_stage='EARLY' AND p.registry_role='CHALLENGER'
                         AND r.kickoff_at=%s ORDER BY p.created_at DESC LIMIT 1""",
                    (fixture_id, artifact.id, kickoff),
                ).fetchone()
                if existing:
                    prediction = existing[0]
                    state = "EXISTING_B3_RETAINED"
                else:
                    feature = engine.build_snapshot(
                        fixture_id=fixture_id,
                        prediction_timestamp=cutoff,
                        prediction_stage=PredictionStage.EARLY,
                    )
                    feature_inserted = not connection.execute(
                        "SELECT EXISTS(SELECT 1 FROM feature_snapshots WHERE fixture_id=%s "
                        "AND content_hash=%s) LIMIT 1",
                        (fixture_id, feature.content_hash),
                    ).fetchone()[0]
                    engine.persist(feature)  # Unavailable fixtures retain actual evidence too.
                    try:
                        result = infer_with_artifact(
                            artifact,
                            feature,
                            competition_id=competition,
                            home_team_id=home,
                            away_team_id=away,
                        )
                    except CompatibilityError as error:
                        state = "ARTIFACT_OR_FEATURE_INCOMPATIBLE"
                        # Immutable scope cannot improve on a six-hour retry.
                        # History/quality failures retain their existing retry.
                        scope_incompatible = str(error) in {
                            "fixture is outside immutable finite competition/team scope",
                            "model artifact has no parameters for both fixture teams",
                            "model artifact has no parameters for the fixture competition",
                        }
                    else:
                        feature_id = connection.execute(
                            "SELECT id FROM feature_snapshots "
                            "WHERE fixture_id=%s AND content_hash=%s LIMIT 1",
                            (fixture_id, feature.content_hash),
                        ).fetchone()[0]
                        snapshot = registry.persist_prediction_snapshot(
                            build_prediction_snapshot(
                                feature_snapshot_id=feature_id,
                                feature_snapshot=feature,
                                model_artifact=artifact,
                                result=result,
                                calibration=apply_calibrators(
                                    result, artifact, CalibrationBundle()
                                ),
                                calibrators=CalibrationBundle(),
                                registry_role=RegistryRole.CHALLENGER,
                                code_commit=commit,
                                created_at=cutoff,
                            )
                        )
                        prediction = snapshot.id
                        validity, _ = validate_prospective_prediction(
                            prediction_timestamp=cutoff,
                            kickoff=kickoff,
                            feature_cutoff=feature.prediction_timestamp,
                        )
                        if validity is not ProspectiveValidity.VALID:
                            raise ValueError("PROSPECTIVE_CUTOFF_INVALID")
                        digest = hashlib.sha256(
                            f"{snapshot.id}:football-only:{kickoff.isoformat()}".encode()
                        ).hexdigest()
                        prospective_rows = connection.execute(
                            """INSERT INTO prospective_observations
                               (fixture_id,stage,prediction_snapshot_id,model_artifact_id,registry_role,
                                data_class,created_at,prediction_cutoff,kickoff_at,eligibility_state,
                                prospective_valid,evidence_cutoff_valid,market_snapshot_ids,
                                market_freeze_diagnostics,content_hash)
                               VALUES (%s,'EARLY',%s,%s,'CHALLENGER',%s,%s,%s,%s,
                                       'ELIGIBLE',true,true,
                                       '[]'::jsonb,%s,%s) ON CONFLICT(content_hash) DO NOTHING""",
                            (
                                fixture_id,
                                snapshot.id,
                                artifact.id,
                                feature.data_class.value,
                                cutoff,
                                cutoff,
                                kickoff,
                                Jsonb(
                                    {
                                        "state": "UNAVAILABLE",
                                        "reason": "MARKET_NOT_EVALUATED_FOOTBALL_ONLY",
                                        "policy": POLICY_VERSION,
                                    }
                                ),
                                digest,
                            ),
                        )
                        prospective_inserted = prospective_rows.rowcount == 1
                        state = "B3_SHADOW_CAPTURED"
        except EvidenceBoundExceeded as error:
            state = str(error)
        except SchedulerYield as error:
            receipt["defer_reasons"][str(error)] = len(rows) - len(outcomes)
            # Transaction rollback affects only this uncommitted fixture. Do not
            # install a six-hour retry penalty for ordinary resource deferral.
            connection.football_next_fixture = str(fixture_id)
            break
        retry = kickoff if prediction or scope_incompatible else cutoff + timedelta(hours=6)
        connection.execute(
            """INSERT INTO football_materialization_attempts
               (fixture_id,kickoff_at,artifact_hash,retry_after,state,feature_hash,prediction_id)
               VALUES (%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT(fixture_id,kickoff_at,artifact_hash) DO UPDATE SET
                 attempted_at=CURRENT_TIMESTAMP,retry_after=EXCLUDED.retry_after,state=EXCLUDED.state,
                 feature_hash=EXCLUDED.feature_hash,prediction_id=EXCLUDED.prediction_id""",
            (
                fixture_id,
                kickoff,
                B3_HASH,
                retry,
                state,
                feature.content_hash if feature else None,
                prediction,
            ),
        )
        receipt["executed"] += 1
        receipt["inserted"] += int(feature_inserted)
        receipt["first_feature_services"] += int(feature_inserted and first_service)
        receipt["shadow_inserts"] += int(state == "B3_SHADOW_CAPTURED")
        receipt["prospective_inserts"] += int(prospective_inserted)
        receipt["outcome_reasons"][state] = receipt["outcome_reasons"].get(state, 0) + 1
        outcomes.append(
            {
                "fixture_id": str(fixture_id),
                "state": state,
                "feature_hash": feature.content_hash if feature else None,
                "prediction_id": str(prediction) if prediction else None,
            }
        )
    receipt["status"] = (
        "FEATURE_FORWARD_PROGRESS"
        if outcomes
        else "FEATURE_BOUNDED_CONTINUATION"
        if receipt["defer_reasons"]
        else "FEATURE_SERVICE_NO_PROGRESS"
    )
    return outcomes


def materialize_decisions(connection, now):
    """Persist one bounded zero-acquisition, daily-idempotent decision batch."""
    with runtime_atomic_section(connection, DECISION_PHASE_RUNTIME_SECONDS):
        with connection.transaction():
            result = ShadowService(connection).materialize_product_evidence(
                as_of=now,
                horizon_days=7,
                fixture_limit=DECISION_FIXTURE_LIMIT,
                exclude_decided_on=now.date(),
            )
    return {
        "status": result["status"],
        "eligible_fixtures": result["eligible_fixtures"],
        "fixtures_attempted": result["fixtures_attempted"],
        "decisions_evaluated": result["decisions_evaluated"],
        "snapshots_inserted": result["snapshots_inserted"],
        "snapshot_noops": result["snapshot_noops"],
        "component_aware_inserts": result["component_aware_inserts"],
        "continuation_required": result["continuation_required"],
        "provider_calls": 0,
        "max_fixtures": DECISION_FIXTURE_LIMIT,
        "max_snapshots": DECISION_MAX_SNAPSHOTS,
    }


def run_football_scheduler(
    connection,
    environment,
    *,
    trigger_source="MANUAL_CANONICAL",
    request_id=None,
    transport=None,
    clock=time.monotonic,
):
    if not connection.autocommit:
        raise ValueError("SCHEDULER_REQUIRES_AUTOCOMMIT")
    deadline = clock() + RUN_SECONDS
    start_budget(connection, deadline, clock=clock)
    ready = connection.execute(
        "SELECT to_regclass('football_scheduler_runs') IS NOT NULL "
        "AND to_regclass('football_materialization_attempts') IS NOT NULL "
        "AND to_regclass('fixture_discovery_ingestion_debts') IS NOT NULL "
        "AND to_regclass('fixture_discovery_ingestion_row_outcomes') IS NOT NULL "
        "AND to_regclass('football_scheduler_phase_service_debts') IS NOT NULL "
        "AND to_regclass('football_market_attempts') IS NOT NULL "
        "AND to_regclass('football_market_attempt_outcomes') IS NOT NULL "
        "AND to_regclass('process_statistics_work') IS NOT NULL "
        "AND to_regclass('weekly_fixture_bulletins') IS NOT NULL "
        "AND to_regclass('weekly_fixture_bulletin_pages') IS NOT NULL LIMIT 1"
    ).fetchone()[0]
    if not ready:
        return {"state": "BLOCKED_SCHEMA_NOT_INSTALLED", "provider_calls": 0}
    locked = connection.execute(
        "SELECT pg_try_advisory_lock(hashtext(%s)) LIMIT 1", (LOCK,)
    ).fetchone()[0]
    if not locked:
        return {"state": "SKIPPED_RUN_IN_PROGRESS", "provider_calls": 0}
    run_id = uuid4()
    commit = environment.get("VERCEL_GIT_COMMIT_SHA") or environment.get("ELEVENVECTOR_CODE_COMMIT")
    if not commit or len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
        connection.execute("SELECT pg_advisory_unlock(hashtext(%s)) LIMIT 1", (LOCK,))
        raise ValueError("DEPLOYED_COMMIT_AUTHORITY_REQUIRED")
    network = GovernedTransport(
        transport
        or UrllibTransport(
            connect_timeout_seconds=PROVIDER_CONNECT_TIMEOUT_SECONDS,
            read_timeout_seconds=PROVIDER_READ_TIMEOUT_SECONDS,
        ),
        connection,
        deadline - NETWORK_DEADLINE_RESERVE_SECONDS,
    )
    connection.football_feature_receipt = None
    connection.football_statistics_receipt = None
    detail = {"provider_calls": network.calls, "phases": {}, "monetary_cost_gbp": "0.00"}
    all_phases = list(CANONICAL_PHASES)
    phases = list(all_phases)
    state = "PARTIAL"
    try:
        previous = connection.execute(
            "SELECT phase,detail->'continuation',state FROM football_scheduler_runs "
            "ORDER BY started_at DESC,id DESC LIMIT 1"
        ).fetchone()
        connection.execute(
            """INSERT INTO football_scheduler_runs(id,trigger_source,request_id,code_commit,
               policy_version,state,phase) VALUES (%s,%s,%s,%s,%s,'RUNNING','START')""",
            (run_id, trigger_source, (request_id or "")[:128], commit, POLICY_VERSION),
        )
        owed_before = fairness_debts(connection)
        detail["fairness"] = {
            "policy": "persisted-phase-service-debt-v1",
            "max_eligible_phase_wait_cycles": MAX_ELIGIBLE_PHASE_WAIT_CYCLES,
            "owed_before": owed_before,
            "admissions": [],
            "deferred": [],
            "service_satisfied": [],
        }
        if previous and previous[1] and previous[2] != "FAILED":
            queue = previous[1].get("phases")
            if (
                not isinstance(queue, list)
                or not queue
                or len(set(queue)) != len(queue)
                or any(p not in all_phases for p in queue)
            ):
                raise ValueError("INVALID_SCHEDULER_CONTINUATION")
            phases = list(queue)
            detail["resumed_from"] = previous[1]
        elif previous and previous[0] in ("near", "features"):
            # Retain the original legacy-failure fairness policy, including E's Run 1.
            phases = ["debt", "lifecycle", "features", "near", "far"]
        # Preserve historical retained-evidence cleanup as background work.
        if "debt" in phases and retained_debt_selection_policy(connection)["mode"] == "HISTORICAL":
            phases = [phase for phase in phases if phase != "debt"] + ["debt"]
        # A continuation contains unfinished work, not the complete live opportunity
        # universe. Features can create market eligibility while that queue repeats.
        # Every clock tick can create new eligible work independently of the
        # statistics queue. Resumption must not permanently omit a live stage.
        for live_phase in CANONICAL_PHASES:
            if live_phase not in phases:
                phases.append(live_phase)
        phases = prioritize_owed_phases(phases, owed_before)
        detail["fairness"]["starting_phase"] = phases[0] if phases else None
        owed_phases = {row["phase"] for row in owed_before}
        deferred: list[str] = []
        debt_remaining = False
        useful_progress = False
        while phases:
            phase = phases.pop(0)
            admitted = False
            provider_calls_before = len(network.calls)
            connection.football_budget["phase"] = phase
            # Save intent before work so process interruption cannot restart the cycle.
            detail["continuation"] = {"phases": deferred + [phase] + list(phases)}
            connection.execute(
                "UPDATE football_scheduler_runs SET phase=%s,detail=%s WHERE id=%s",
                (phase, Jsonb(detail), run_id),
            )
            try:
                market_due = None
                if phase == "market":
                    market_due = scheduled_shadow_market_due_rows(
                        connection, datetime.now(UTC), B3_HASH
                    )
                statistics_due = False
                if phase == "statistics":
                    statistics_due = bool(
                        connection.execute(
                            "SELECT fixture_id FROM process_statistics_work "
                            "WHERE state='IN_FLIGHT' OR (state IN ('PENDING','RETRY') "
                            "AND attempts<3 AND (retry_after IS NULL "
                            "OR retry_after<=clock_timestamp())) "
                            "ORDER BY eligible_at,fixture_id LIMIT 1"
                        ).fetchone()
                    )
                next_owed = _next_owed_phase(phases, owed_phases)
                downstream_application_reserve = (
                    PHASE_ESTIMATES[next_owed] if phase == "decision" and next_owed else 0
                )
                # The oldest owed phase must fit on its own. A downstream
                # reservation larger than the remaining capacity must not veto
                # it forever (decision 300k + statistics 420k > usable 718k).
                if phase in owed_phases and PHASE_ESTIMATES[
                    phase
                ] + downstream_application_reserve > remaining(connection):
                    downstream_application_reserve = 0
                preflight(
                    connection,
                    (
                        0
                        if (phase == "market" and not market_due)
                        or (phase == "statistics" and not statistics_due)
                        else PHASE_ESTIMATES[phase]
                    )
                    + downstream_application_reserve,
                )
                if phase == "market" and market_due:
                    runtime_preflight(connection, NETWORK_PHASE_RUNTIME_HEADROOM_SECONDS)
                if phase == "decision":
                    downstream_runtime_reserve = (
                        NETWORK_PHASE_RUNTIME_HEADROOM_SECONDS
                        if next_owed in NETWORK_CAPABLE_PHASES
                        else FAIRNESS_RUNTIME_RESERVE_SECONDS
                        if next_owed
                        else 0
                    )
                    runtime_preflight(
                        connection,
                        DECISION_PHASE_RUNTIME_SECONDS + downstream_runtime_reserve,
                    )
                if phase in owed_phases:
                    if phase != "decision":
                        runtime_preflight(
                            connection,
                            NETWORK_PHASE_RUNTIME_HEADROOM_SECONDS
                            if phase in NETWORK_CAPABLE_PHASES
                            else FAIRNESS_RUNTIME_RESERVE_SECONDS,
                        )
                    admitted = True
                    admission = {
                        "phase": phase,
                        "application_bytes": PHASE_ESTIMATES[phase],
                        "runtime_seconds": (
                            NETWORK_PHASE_RUNTIME_HEADROOM_SECONDS
                            if phase in NETWORK_CAPABLE_PHASES
                            else DECISION_PHASE_RUNTIME_SECONDS
                            if phase == "decision"
                            else FAIRNESS_RUNTIME_RESERVE_SECONDS
                        ),
                        "status": "ADMITTED_FIRST_BY_SERVICE_DEBT",
                    }
                    if phase == "decision":
                        admission["downstream_application_reserve"] = downstream_application_reserve
                    detail["fairness"]["admissions"].append(admission)
                if phase == "debt":
                    result = service_retained_debt(connection, phases, owed_phases)
                elif phase == "features":
                    connection.football_feature_receipt = None
                    connection.football_next_fixture = None
                    result = materialize(connection, datetime.now(UTC), commit, deadline)
                elif phase == "decision":
                    result = materialize_decisions(connection, datetime.now(UTC))
                elif network.stopped:
                    deferred.append(phase)
                    detail.setdefault("deferred", {})[phase] = "PROVIDER_STOP"
                    continue
                elif phase == "market":
                    result = acquire_scheduled_shadow_markets(
                        connection,
                        environment,
                        as_of=datetime.now(UTC),
                        artifact_hash=B3_HASH,
                        transport=network,
                        due_rows=market_due,
                    )
                elif phase == "statistics":
                    result = acquire_process_statistics(connection, environment, transport=network)
                elif phase == "lifecycle":
                    result = refresh_results(
                        connection,
                        environment,
                        as_of=datetime.now(UTC),
                        max_requests=LIFECYCLE_CALLS,
                        transport=network,
                    )
                else:
                    result = discover(
                        connection, environment, datetime.now(UTC), network, far=phase == "far"
                    )
            except SchedulerYield as error:
                reason = str(error)
                if isinstance(error, ProviderCallBudgetYield):
                    # Retain the schema's existing continuation/debt category while
                    # distinguishing call capacity from monotonic deadline refusal.
                    detail.setdefault("resource_deferrals", {})[phase] = {
                        "resource": "PROVIDER_CALLS",
                        "reason": "FOOTBALL_NETWORK_BUDGET_EXHAUSTED",
                        "used": len(network.calls),
                        "limit": GLOBAL_CALLS,
                    }
                if phase == "features":
                    receipt = getattr(connection, "football_feature_receipt", None) or {
                        "selected": 0,
                        "executed": 0,
                        "inserted": 0,
                        "serviceable_first_service": None,
                        "retry_candidates": None,
                        "defer_reasons": {},
                    }
                    receipt["defer_reasons"][reason] = max(
                        1, receipt["selected"] - receipt["executed"]
                    )
                    receipt["status"] = "FEATURE_BOUNDED_CONTINUATION"
                    connection.football_feature_receipt = receipt
                if (
                    phase in NETWORK_CAPABLE_PHASES
                    and len(network.calls) == provider_calls_before
                    and reason == "RUNTIME_BUDGET_CONTINUATION"
                ):
                    # A provider operation refused at its final admission check
                    # is not a serviced fairness opportunity.
                    admitted = False
                    admissions = detail["fairness"]["admissions"]
                    if admissions and admissions[-1]["phase"] == phase:
                        admissions.pop()
                if phase in owed_phases and admitted:
                    if satisfy_service_debt(connection, phase):
                        detail["fairness"]["service_satisfied"].append(
                            {"phase": phase, "result": "BOUNDED_ATTEMPT"}
                        )
                    owed_phases.discard(phase)
                record_service_debt(connection, phase, reason, run_id)
                if reason in FAIRNESS_DEFER_REASONS:
                    detail["fairness"]["deferred"].append({"phase": phase, "reason": reason})
                deferred.append(phase)
                detail.setdefault("deferred", {})[phase] = reason
                continue
            finally:
                if phase == "features" and getattr(connection, "football_feature_receipt", None):
                    detail["feature_service"] = connection.football_feature_receipt
                if phase == "statistics" and getattr(
                    connection, "football_statistics_receipt", None
                ):
                    detail["statistics_service"] = connection.football_statistics_receipt
                admitted = False
            detail["phases"][phase] = result
            feature_receipt = getattr(connection, "football_feature_receipt", None) or {}
            feature_refusal = (
                next(
                    (
                        reason
                        for reason in sorted(feature_receipt.get("defer_reasons", {}))
                        if reason in FAIRNESS_DEFER_REASONS
                    ),
                    None,
                )
                if phase == "features" and not feature_receipt.get("executed", 0)
                else None
            )
            if feature_refusal:
                # A feature-local yield is a resource refusal, not a serviced noop.
                record_service_debt(connection, phase, feature_refusal, run_id)
                detail["fairness"]["deferred"].append({"phase": phase, "reason": feature_refusal})
                detail.setdefault("deferred", {})[phase] = feature_refusal
            if (
                phase in owed_phases
                and not feature_refusal
                and not (
                    phase in {"market", "statistics"}
                    and result.get("service_obligation_satisfied") is False
                )
            ):
                if satisfy_service_debt(connection, phase):
                    detail["fairness"]["service_satisfied"].append(
                        {
                            "phase": phase,
                            "result": "DURABLE_RETRY_TRANSFER"
                            if isinstance(result, dict) and result.get("durable_retry_obligation")
                            else "BOUNDED_RESULT_OR_NOOP",
                        }
                    )
                owed_phases.discard(phase)
            if phase == "features":
                useful_progress = useful_progress or bool(result)
            elif isinstance(result, dict):
                useful_progress = useful_progress or bool(
                    result.get("rows_processed")
                    or result.get("debt_registered")
                    or result.get("state") == "PAGE_TERMINAL"
                    or result.get("state") == "ORPHANED_RETAINED_PAYLOAD"
                    or result.get("new_results")
                    or result.get("canonical_results")
                    or result.get("status_updates")
                    or result.get("snapshots_inserted")
                    or result.get("snapshots_persisted")
                    or result.get("fixtures")
                    or result.get("pages")
                    or result.get("stale_lookups")
                )
            if phase == "features" and connection.football_next_fixture:
                detail["continuation"]["feature_next"] = connection.football_next_fixture
                deferred.append("features")
            elif phase == "features" and len(result) >= FEATURE_LIMIT:
                # A full bounded batch may have more due fixtures. Preserve a
                # feature opportunity even when decision work also continues.
                deferred.append("features")
            if phase == "decision" and result.get("continuation_required"):
                deferred.append("decision")
            if phase in {"near", "market", "statistics"} and result.get("continuation_required"):
                deferred.append(phase)
            if phase == "debt" and result.get("remaining_pages", 0):
                deferred.append("debt")
                debt_remaining = True
            deferred = list(dict.fromkeys(deferred))
            detail["continuation"] = (
                {"phases": deferred + list(phases)} if deferred or phases else None
            )
            connection.execute(
                "UPDATE football_scheduler_runs SET detail=%s WHERE id=%s", (Jsonb(detail), run_id)
            )
        # A retained backlog is serviced first on every cycle, while the other
        # queues retain one bounded opportunity per cycle.
        phases = list(all_phases) if debt_remaining or "near" in deferred else deferred
        detail["continuation"] = {"phases": phases} if phases else None
        blocked = any(
            isinstance(v, dict) and str(v.get("status", "")).startswith("BLOCKED")
            for v in detail["phases"].values()
        )
        state = "COMPLETE" if not phases and not network.stopped and not blocked else "PARTIAL"
        if detail.get("feature_service", {}).get("status") == "FEATURE_SERVICE_NO_PROGRESS":
            state = "PARTIAL"
            detail["result"] = "FEATURE_SERVICE_NO_PROGRESS"
        elif state == "PARTIAL":
            detail["result"] = (
                "PARTIAL_FORWARD_PROGRESS" if useful_progress else "PARTIAL_BUDGET_DEFERRED"
            )
        elif not useful_progress:
            detail["result"] = "NO_WORK"
    except SchedulerYield as error:
        # The checkpoint write itself can yield before a phase's admission try.
        # Preserve those unvisited opportunities as debt, not only a queue that
        # the same expensive leading phase can consume forever after restart.
        pending = (detail.get("continuation") or {}).get("phases", phases)
        already_deferred = detail.get("deferred", {})
        for pending_phase in dict.fromkeys(pending):
            if pending_phase not in already_deferred:
                record_service_debt(connection, pending_phase, str(error), run_id)
                detail.setdefault("deferred", {})[pending_phase] = str(error)
                detail.setdefault("fairness", {}).setdefault("deferred", []).append(
                    {"phase": pending_phase, "reason": str(error)}
                )
        detail["result"] = (
            "PARTIAL_FORWARD_PROGRESS" if detail["phases"] else "PARTIAL_BUDGET_DEFERRED"
        )
        detail.setdefault("continuation", {"phases": list(phases)})
    except Exception as error:
        state = "FAILED"
        detail["error_type"] = type(error).__name__
        detail["error_code"] = getattr(error, "sqlstate", None)
        if isinstance(error, EvidenceBoundExceeded):
            detail["error_code"] = str(error)
    finally:
        budget = connection.football_budget
        budget["audit"] = True  # Spend the reserved bytes; never disable accounting.
        budget["phase"] = "finalization"
        detail.setdefault("fairness", {})["owed_after"] = fairness_debts(connection)
        detail["transfer_by_phase"] = {}
        detail["transfer_by_category"] = {}
        for key, value in budget["trace"].items():
            bucket = detail["transfer_by_category"].setdefault(
                value["category"], {"calls": 0, "rows": 0, "request_bytes": 0, "response_bytes": 0}
            )
            for metric in bucket:
                bucket[metric] += value[metric]
            phase = key.split(":", 1)[0]
            total = detail["transfer_by_phase"].setdefault(phase, 0)
            detail["transfer_by_phase"][phase] = (
                total + value["request_bytes"] + value["response_bytes"]
            )
        detail["local_cache_hits"] = budget["local_cache_hits"]
        connection.execute(
            "UPDATE football_scheduler_runs SET state=%s,ended_at=CURRENT_TIMESTAMP,"
            "detail=%s WHERE id=%s",
            (state, Jsonb(detail), run_id),
        )
        # Predict and include the compact final receipt write plus unlock. This
        # avoids excluding audit traffic or a recursive full-detail rewrite.
        update = "UPDATE football_scheduler_runs SET detail=detail || %s WHERE id=%s"
        unlock = "SELECT pg_advisory_unlock(hashtext(%s)) LIMIT 1"
        extra = {"application_bytes": 0, "finalization_bytes": 0}
        before = budget["bytes"]
        final_start = sum(detail["transfer_by_phase"].values())
        for _ in range(8):
            total = before + len(update.encode()) + size((Jsonb(extra), run_id))
            total += len(unlock.encode()) + size((LOCK,)) + 12  # one boolean row
            extra = {"application_bytes": total, "finalization_bytes": total - final_start}
        connection.execute(update, (Jsonb(extra), run_id))
        connection.execute(unlock, (LOCK,))
        detail.update(extra)
        detail["application_bytes"] = budget["bytes"]
        # Outside invocation: inspection of this connection is not scheduler work.
        budget["audit"] = False
        connection.football_last_budget = budget
        del connection.football_budget
    return {"run_id": str(run_id), "state": state, "policy": POLICY_VERSION, **detail}
