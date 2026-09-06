"""Football-only, resumable scheduler. No market, history acquisition or research path."""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from .acquisition import AcquisitionService, QuotaPolicy, QuotaState, UrllibTransport
from .adapters import HighlightlyAdapter
from .features import PredictionStage
from .forecast_readiness import persist_readiness
from .operational_features import EvidenceBoundExceeded, operational_engine
from .persistence import PostgresAcquisitionStore
from .product_refresh import _refresh_fixture_horizon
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
from .scheduler_budget import SchedulerBudgetExceeded
from .shadow import ProspectiveValidity, StageSchedulePolicy, validate_prospective_prediction
from .universe_population import build_fixture_population_plan

POLICY_VERSION = "football-scheduler-v1.0.0"
B3_HASH = "6a30f3881b638257b79874dfbca6b575fce87ae4cde7d43d93250b36bf4abf10"
DISCOVERY_CALLS = 2
LIFECYCLE_CALLS = 2
FEATURE_LIMIT = 8
GLOBAL_CALLS = 4
RUN_SECONDS = 45
LOCK = "elevenvector-football-scheduler"


def usage(connection, now):
    return int(
        connection.execute(
            "SELECT coalesce(sum(actual_units),0) FROM usage_ledger "
            "WHERE provider='highlightly' "
            "AND occurred_at>=date_trunc('day',%s::timestamptz) LIMIT 1",
            (now,),
        ).fetchone()[0]
    )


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
        if url.hostname != "soccer.highlightly.net" or not (
            url.path == "/matches" or url.path.startswith("/matches/")
        ):
            raise RuntimeError("FOOTBALL_ENDPOINT_NOT_ALLOWED")
        if self.stopped or len(self.calls) >= GLOBAL_CALLS or time.monotonic() >= self.deadline:
            raise RuntimeError("FOOTBALL_NETWORK_BUDGET_EXHAUSTED")
        if usage(self.connection, datetime.now(UTC)) >= 80:
            self.stopped = True
            raise RuntimeError("FOOTBALL_RESERVE_STOP")
        item = {"path": url.path, "query": url.query, "http_status": None}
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
    work = discovery_work(population.serializable()["work"], today, far=far)
    if not work:
        return {"pages": 0, "units": 0, "state": "FRESH"}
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
                 AND a.retry_after>%s)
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
            break
        cutoff = now
        if not StageSchedulePolicy().due(PredictionStage.EARLY, kickoff, cutoff):
            continue
        feature = None
        prediction = None
        exhausted = False
        state = "FEATURE_READY"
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
                    persist_readiness(connection, feature.content(), feature.content_hash)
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
        except SchedulerBudgetExceeded:
            feature = None
            prediction = None
            state = "EVIDENCE_READ_BUDGET_EXCEEDED"
            exhausted = True
            connection.football_budget["audit"] = True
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
        if exhausted:
            connection.football_budget["audit"] = False
            raise SchedulerBudgetExceeded("EVIDENCE_READ_BUDGET_EXCEEDED")
    return outcomes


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
    ready = connection.execute(
        "SELECT to_regclass('football_scheduler_runs') IS NOT NULL "
        "AND to_regclass('football_materialization_attempts') IS NOT NULL LIMIT 1"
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
    deadline = clock() + RUN_SECONDS
    network = GovernedTransport(
        transport or UrllibTransport(connect_timeout_seconds=3, read_timeout_seconds=7),
        connection,
        deadline - 5,
    )
    detail = {"provider_calls": network.calls, "phases": {}, "monetary_cost_gbp": "0.00"}
    connection.football_budget = {"bytes": 0, "deadline": deadline, "audit": False}
    state = "PARTIAL"
    try:
        previous = connection.execute(
            "SELECT phase FROM football_scheduler_runs ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        connection.execute(
            """INSERT INTO football_scheduler_runs(id,trigger_source,request_id,code_commit,
               policy_version,state,phase) VALUES (%s,%s,%s,%s,%s,'RUNNING','START')""",
            (run_id, trigger_source, (request_id or "")[:128], commit, POLICY_VERSION),
        )
        # Alternate the first network phase if a prior run was interrupted before lifecycle.
        phases = ["near", "features", "lifecycle", "far"]
        if previous and previous[0] in ("near", "features"):
            phases = ["lifecycle", "features", "near", "far"]
        for phase in phases:
            if clock() >= deadline:
                break
            connection.execute(
                "UPDATE football_scheduler_runs SET phase=%s,detail=%s WHERE id=%s",
                (phase, Jsonb(detail), run_id),
            )
            if phase == "features":
                result = materialize(connection, datetime.now(UTC), commit, deadline)
            elif network.stopped:
                break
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
            detail["phases"][phase] = result
            connection.execute(
                "UPDATE football_scheduler_runs SET detail=%s WHERE id=%s", (Jsonb(detail), run_id)
            )
        blocked = any(
            isinstance(v, dict) and str(v.get("status", "")).startswith("BLOCKED")
            for v in detail["phases"].values()
        )
        state = (
            "COMPLETE"
            if len(detail["phases"]) == 4 and not network.stopped and not blocked
            else "PARTIAL"
        )
    except Exception as error:
        state = "FAILED"
        # Persist types and phase only; exception messages may contain secrets.
        detail["error_type"] = type(error).__name__
        detail["error_code"] = getattr(error, "sqlstate", None)
        if isinstance(error, EvidenceBoundExceeded):
            detail["error_code"] = str(error)
    finally:
        connection.football_budget["audit"] = True
        detail["application_bytes"] = connection.football_budget["bytes"]
        connection.execute(
            "UPDATE football_scheduler_runs SET state=%s,ended_at=CURRENT_TIMESTAMP,"
            "detail=%s WHERE id=%s",
            (state, Jsonb(detail), run_id),
        )
        connection.execute("SELECT pg_advisory_unlock(hashtext(%s)) LIMIT 1", (LOCK,))
    return {"run_id": str(run_id), "state": state, "policy": POLICY_VERSION, **detail}
