"""Resumable football and governed Shadow market scheduler."""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from .acquisition import AcquisitionService, QuotaPolicy, QuotaState, UrllibTransport
from .adapters import HighlightlyAdapter
from .discovery_pages import (
    DISCOVERY_DEBT_ATOMIC_RUNTIME_SECONDS,
    orphaned_debt_for_page,
    pending_debt_for_page,
)
from .features import PredictionStage
from .operational_features import EvidenceBoundExceeded, operational_engine
from .persistence import PostgresAcquisitionStore
from .product_refresh import (
    _refresh_fixture_horizon,
    acquire_scheduled_shadow_markets,
    ingest_next_discovery_debt,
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
from .universe_population import build_fixture_population_plan, current_registry_version

POLICY_VERSION = "football-scheduler-v1.9.0"
B3_HASH = "6a30f3881b638257b79874dfbca6b575fce87ae4cde7d43d93250b36bf4abf10"
DISCOVERY_CALLS = 2
LIFECYCLE_CALLS = 2
FEATURE_LIMIT = 8
DECISION_FIXTURE_LIMIT = 1
DECISION_MAX_SNAPSHOTS = 7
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
CANONICAL_PHASES = ("debt", "near", "features", "market", "decision", "lifecycle", "far")
MAX_ELIGIBLE_PHASE_WAIT_CYCLES = len(CANONICAL_PHASES)
NETWORK_CAPABLE_PHASES = frozenset({"near", "market", "lifecycle", "far"})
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
               ARRAY['debt','near','features','market','decision','lifecycle','far']::text[],phase
             )
           LIMIT 8""",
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


def shared_daily_usage(connection, now):
    return int(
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


def network_phase_preflight(connection, network_deadline):
    """Admit a provider operation only when its full timeout fits safely."""
    budget = getattr(connection, "football_budget", None)
    clock = budget["clock"] if budget is not None else time.monotonic
    now = clock()
    if now >= network_deadline:
        raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")
    if budget is not None and network_deadline - now < NETWORK_OPERATION_ALLOWANCE_SECONDS:
        raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")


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
        football = url.hostname == "soccer.highlightly.net" and (
            url.path == "/matches" or url.path.startswith("/matches/")
        )
        market = url.hostname == "api.odds-api.io" and url.path in ("/v3/events", "/v3/odds/multi")
        if url.scheme != "https" or not (football or market):
            raise RuntimeError("FOOTBALL_ENDPOINT_NOT_ALLOWED")
        if self.stopped or len(self.calls) >= GLOBAL_CALLS:
            raise RuntimeError("FOOTBALL_NETWORK_BUDGET_EXHAUSTED")
        # The request's 3s connect + 7s read allowance must fit before the
        # existing network deadline. That deadline still leaves three seconds
        # before the scheduler's 43s internal boundary for bounded persistence
        # and finalization.
        network_phase_preflight(self.connection, self.deadline)
        if shared_daily_usage(self.connection, datetime.now(UTC)) >= 80:
            self.stopped = True
            raise RuntimeError("FOOTBALL_RESERVE_STOP")
        preflight(self.connection, 180_000)  # Retention/ingestion room before any live request.
        item = {
            "path": url.path,
            "query": url.query if football else "REDACTED",
            "http_status": None,
        }
        self.calls.append(item)
        try:
            response = self.transport.send(request)
        except Exception:
            self.stopped = True
            raise
        item["http_status"] = response.status_code
        if not 200 <= response.status_code < 300:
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
    population = build_fixture_population_plan(
        connection, as_of=now, used_today=usage(connection, now), catalogue_units=0
    )
    today = now.astimezone(ZoneInfo("Europe/London")).date()
    planned = population.serializable()["work"]
    work = discovery_work(planned, today, far=far)
    if not work:
        return {"pages": 0, "units": 0, "state": "FRESH"}
    registry_version = current_registry_version(connection)
    ordered = sorted(planned, key=lambda row: (row["date"], row["next_offset"]))
    if far:
        candidates = [
            row for row in ordered if row["reason"] == "DATE_MISSING_FROM_CANONICAL_HORIZON"
        ] or ordered
    else:
        candidates = [row for row in ordered if row["date"] <= str(today + timedelta(days=1))]
        candidates = candidates or ordered
    selected = next(
        (
            row
            for row in candidates
            if not pending_debt_for_page(
                connection,
                date.fromisoformat(str(row["date"])),
                int(row["next_offset"]),
                registry_version,
            )
        ),
        None,
    )
    if selected is None:
        selected = work[0]
        day = date.fromisoformat(str(selected["date"]))
        offset = int(selected["next_offset"])
        return {
            "pages": 0,
            "units": 0,
            "state": "DEBT_PENDING",
            "date": str(day),
            "offset": offset,
        }
    work = [selected]
    day = date.fromisoformat(str(selected["date"]))
    offset = int(selected["next_offset"])
    if orphaned_debt_for_page(connection, day, offset, registry_version):
        return {
            "pages": 0,
            "units": 0,
            "state": "BLOCKED_ORPHANED_RETAINED_PAYLOAD",
            "date": str(day),
            "offset": offset,
        }
    # Only the selected page is planned. Never preflight the entire 8-day ceiling.
    work = [{**work[0], "requests_max": 1}]
    units = usage(connection, now)
    service = AcquisitionService(
        transport,
        store=PostgresAcquisitionStore(connection),
        quota_policies={"highlightly": QuotaPolicy("highlightly", reserve_units=20)},
        quota_states={
            "highlightly": QuotaState(remaining=max(0, 100 - units), used=units, limit=100)
        },
        max_attempts=1,
    )
    executor = SimpleNamespace(
        highlightly=HighlightlyAdapter(service, environment.get("HIGHLIGHTLY_API_KEY"))
    )
    plan = SimpleNamespace(
        as_of=now,
        horizon_start=today,
        horizon_end=datetime.combine(
            today + timedelta(days=8), datetime.min.time(), tzinfo=ZoneInfo("Europe/London")
        ),
        fixture_dates_due=1,
        diagnostics={"fixture_population": {"work": work}},
    )
    items, detail, warnings = _refresh_fixture_horizon(connection, executor, plan)
    if detail.get("debt_registered"):
        # A newly retained horizon page must not wait behind the next hourly
        # scheduler cycle or an unrelated historical FIFO page.
        detail["canonicalization"] = service_retained_debt(
            connection, [], set(), inventory_only=True
        )
    return {
        **detail,
        "date": work[0]["date"],
        "offset": work[0]["next_offset"],
        "fixtures": len(items),
        "warnings": warnings,
        "status": "BLOCKED_PROVIDER"
        if any(w.startswith("FIXTURE_SOURCE_") for w in warnings)
        else "PAGE_COMMITTED",
    }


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
           ORDER BY f.kickoff_at,f.id LIMIT 8""",
        (
            now + StageSchedulePolicy().safety_buffer,
            now + StageSchedulePolicy().early_offset,
            B3_HASH,
            now,
        ),
    ).fetchall()


def materialize(connection, now, commit, deadline):
    rows = due_fixtures(connection, now)
    if not rows:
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
            connection.football_next_fixture = str(fixture_id)
            break
        cutoff = now
        if not StageSchedulePolicy().due(PredictionStage.EARLY, kickoff, cutoff):
            continue
        feature = None
        prediction = None
        state = "FEATURE_READY"
        try:
            preflight(connection, FEATURE_ESTIMATE)
        except SchedulerYield:
            connection.football_next_fixture = str(fixture_id)
            break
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
                    engine.persist(feature)  # Unavailable fixtures retain actual evidence too.
                    try:
                        result = infer_with_artifact(
                            artifact,
                            feature,
                            competition_id=competition,
                            home_team_id=home,
                            away_team_id=away,
                        )
                    except CompatibilityError:
                        state = "ARTIFACT_OR_FEATURE_INCOMPATIBLE"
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
                        connection.execute(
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
                        state = "B3_SHADOW_CAPTURED"
        except EvidenceBoundExceeded as error:
            state = str(error)
        except SchedulerYield:
            # Transaction rollback affects only this uncommitted fixture. Do not
            # install a six-hour retry penalty for ordinary resource deferral.
            connection.football_next_fixture = str(fixture_id)
            break
        retry = kickoff if prediction else cutoff + timedelta(hours=6)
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
        outcomes.append(
            {
                "fixture_id": str(fixture_id),
                "state": state,
                "feature_hash": feature.content_hash if feature else None,
                "prediction_id": str(prediction) if prediction else None,
            }
        )
    return outcomes


def materialize_decisions(connection, now):
    """Persist one zero-acquisition, daily-idempotent decision work unit."""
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
        "AND to_regclass('football_market_attempts') IS NOT NULL LIMIT 1"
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
            phases = queue
            detail["resumed_from"] = previous[1]
        elif previous and previous[0] in ("near", "features"):
            # Retain the original legacy-failure fairness policy, including E's Run 1.
            phases = ["debt", "lifecycle", "features", "near", "far"]
        # Historical cleanup is background work. It cannot consume the opening
        # admission slot while a current-horizon acquisition is due.
        if "debt" in phases and retained_debt_selection_policy(connection)["mode"] == "HISTORICAL":
            phases = [phase for phase in phases if phase != "debt"] + ["debt"]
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
                next_owed = _next_owed_phase(phases, owed_phases)
                downstream_application_reserve = (
                    PHASE_ESTIMATES[next_owed] if phase == "decision" and next_owed else 0
                )
                preflight(
                    connection,
                    PHASE_ESTIMATES[phase] + downstream_application_reserve,
                )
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
                    )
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
                admitted = False
            detail["phases"][phase] = result
            if phase in owed_phases:
                if satisfy_service_debt(connection, phase):
                    detail["fairness"]["service_satisfied"].append(
                        {"phase": phase, "result": "BOUNDED_RESULT_OR_NOOP"}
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
            if phase == "market" and result.get("continuation_required"):
                deferred.append("market")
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
        phases = list(all_phases) if debt_remaining else deferred
        detail["continuation"] = {"phases": phases} if phases else None
        blocked = any(
            isinstance(v, dict) and str(v.get("status", "")).startswith("BLOCKED")
            for v in detail["phases"].values()
        )
        state = "COMPLETE" if not phases and not network.stopped and not blocked else "PARTIAL"
        if state == "PARTIAL":
            detail["result"] = (
                "PARTIAL_FORWARD_PROGRESS" if useful_progress else "PARTIAL_BUDGET_DEFERRED"
            )
        elif not useful_progress:
            detail["result"] = "NO_WORK"
    except SchedulerYield:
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
