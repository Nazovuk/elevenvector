"""Count DB application payload once, before fetch; reserve durable continuation writes.

SQL and fully serialized parameters are conservative request estimates. PostgreSQL
result column bytes and row framing are measured from libpq, including unread rows.
TLS/protocol setup is not a billing meter. No credential or row value is logged.
"""

from __future__ import annotations

import hashlib
import json
import time
from contextlib import contextmanager

import psycopg
from psycopg.rows import tuple_row

MAX_APPLICATION_BYTES = 750_000
FINALIZATION_RESERVE = 32_000
PHASE_ESTIMATES = {
    "debt": 300_000,
    "near": 180_000,
    "features": 220_000,
    "market": 180_000,
    "decision": 300_000,
    "lifecycle": 180_000,
    "statistics": 420_000,
    "far": 180_000,
}
FEATURE_ESTIMATE = 160_000
RUNTIME_SAFETY_SECONDS = 2


class SchedulerBudgetExceeded(RuntimeError):
    """An unexpected response violated its reservation; never label it success."""


class SchedulerYield(RuntimeError):
    """The next bounded operation was refused before sending its payload."""


def serial(value):
    if hasattr(value, "obj"):  # Jsonb.__str__ truncates! Count its complete content.
        return value.obj
    if isinstance(value, (bytes, memoryview)):
        return bytes(value).hex()
    return str(value)


def size(value):
    return len(json.dumps(value, default=serial, separators=(",", ":")).encode())


def start_budget(connection, deadline, *, clock=time.monotonic):
    connection.football_budget = {
        "bytes": 0,
        "deadline": deadline,
        "clock": clock,
        "atomic_depth": 0,
        "phase": "authority",
        "audit": False,
        "trace": {},
        "local_cache_hits": 0,
    }


def remaining(connection):
    budget = getattr(connection, "football_budget", None)
    if budget is None:
        return MAX_APPLICATION_BYTES
    return (
        MAX_APPLICATION_BYTES - budget["bytes"] - (0 if budget["audit"] else FINALIZATION_RESERVE)
    )


def preflight(connection, estimate):
    budget = getattr(connection, "football_budget", None)
    if budget is not None and estimate > remaining(connection):
        raise SchedulerYield("APPLICATION_BUDGET_CONTINUATION")
    if (
        budget is not None
        and not budget["audit"]
        and not budget["atomic_depth"]
        and runtime_remaining(connection) <= 0
    ):
        raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")


def runtime_remaining(connection):
    """Seconds available before the scheduler's internal safety boundary."""
    budget = getattr(connection, "football_budget", None)
    if budget is None:
        return float("inf")
    return budget["deadline"] - RUNTIME_SAFETY_SECONDS - budget["clock"]()


def runtime_preflight(connection, required_seconds):
    """Refuse a bounded atomic unit before its transaction starts."""
    if required_seconds <= 0:
        raise ValueError("required runtime must be positive")
    budget = getattr(connection, "football_budget", None)
    if (
        budget is not None
        and not budget["audit"]
        and runtime_remaining(connection) < required_seconds
    ):
        raise SchedulerYield("RUNTIME_BUDGET_CONTINUATION")


@contextmanager
def runtime_atomic_section(connection, required_seconds):
    """Own one prequalified transaction without mid-unit scheduler-time yields.

    Byte accounting and database failures remain active. The caller must keep the
    unit structurally bounded and commit before leaving this context.
    """
    runtime_preflight(connection, required_seconds)
    budget = getattr(connection, "football_budget", None)
    if budget is not None:
        budget["atomic_depth"] += 1
    try:
        yield
    finally:
        if budget is not None:
            budget["atomic_depth"] -= 1


def record(connection, query, request_bytes, response_bytes, rows):
    budget = getattr(connection, "football_budget", None)
    if budget is None:
        return
    # Stable query hashes and counts only; values never enter the ledger.
    key = budget["phase"] + ":" + hashlib.sha256(query.encode()).hexdigest()[:16]
    entry = budget["trace"].setdefault(
        key,
        {
            "calls": 0,
            "rows": 0,
            "request_bytes": 0,
            "response_bytes": 0,
        },
    )
    entry["category"] = category(query, budget["phase"])
    entry["calls"] += 1
    entry["rows"] += rows
    entry["request_bytes"] += request_bytes
    entry["response_bytes"] += response_bytes
    budget["bytes"] += request_bytes + response_bytes
    if budget["bytes"] > MAX_APPLICATION_BYTES:
        raise SchedulerBudgetExceeded("SCHEDULER_APPLICATION_BUDGET_EXCEEDED")


def category(query, phase):
    q = query.lower()
    write = q.lstrip().startswith(("insert", "update", "delete"))
    if (
        "football_scheduler_runs" in q
        or "football_scheduler_phase_service_debts" in q
        or "checkpoint" in q
    ):
        return "scheduler_checkpoint_accounting"
    if phase == "authority" or phase == "finalization":
        return (
            "scheduler_authority_preflight"
            if phase == "authority"
            else "scheduler_checkpoint_accounting"
        )
    if "provider_response_cache" in q or "provider_response_versions" in q:
        return "retained_response_reads" if not write else "retained_response_writes"
    if "model_artifacts" in q:
        return "artifact_registry_reads"
    if "prospective_observations" in q:
        return "prospective_observation_writes"
    if "prediction_snapshots" in q:
        return "prediction_materialization"
    if "feature_snapshots" in q or "fixture_feature_readiness" in q:
        return "feature_snapshot_writes" if write else "feature_input_reads"
    if phase == "features":
        return (
            "work_selection" if "football_materialization_attempts" in q else "feature_input_reads"
        )
    if phase == "lifecycle":
        return "lifecycle_candidate_reads" if not write else "lifecycle_persistence"
    if write:
        return "fixture_persistence"
    return "fixture_identity_registry_reads"


def result_bytes(result):
    if result is None:
        return 0
    # Include per-column length and per-row framing, even when callers never fetch.
    return sum(
        7 + sum(4 + len(result.get_value(r, c) or b"") for c in range(result.nfields))
        for r in range(result.ntuples)
    )


class SchedulerCursor(psycopg.Cursor):
    def execute(self, query, params=None, **kwargs):
        budget = getattr(self.connection, "football_budget", None)
        release = isinstance(query, str) and query.lstrip().startswith("SELECT pg_advisory_unlock(")
        if budget is not None and release:
            audit = budget["audit"]
            budget["audit"] = True  # Mutex release spends reserved bytes, still fully counted.
            try:
                return self._execute_budgeted(query, params, **kwargs)
            finally:
                budget["audit"] = audit
        return self._execute_budgeted(query, params, **kwargs)

    def _execute_budgeted(self, query, params=None, **kwargs):
        budget = getattr(self.connection, "football_budget", None)
        if budget is None:
            return super().execute(query, params, **kwargs)
        sql = query if isinstance(query, str) else query.as_string(self.connection)
        request_bytes = len(sql.encode()) + size(params)
        preflight(self.connection, request_bytes + 1024)
        read = sql.lstrip().upper().startswith(("SELECT", "WITH"))
        # Do not execute volatile lock functions twice. The remaining selectors
        # have bounded projections; size probes return two scalars, never payloads.
        probe = read and not any(
            name in sql.lower()
            for name in (
                "pg_try_advisory_lock(",
                "pg_try_advisory_xact_lock(",
                "pg_advisory_unlock(",
                "to_regclass(",
            )
        )
        if probe:
            sizing = (
                "SELECT coalesce(sum(octet_length(row_to_json(b)::text)),0),count(*) "
                "FROM (" + sql.rstrip().rstrip(";") + ") b LIMIT 1"
            )
            probe_request = len(sizing.encode()) + size(params)
            preflight(self.connection, probe_request + request_bytes + 1024)
            with psycopg.Cursor(self.connection, row_factory=tuple_row) as c:
                c.execute(sizing, params)
                payload, rows = c.fetchone()
                record(self.connection, sizing, probe_request, result_bytes(c.pgresult), 1)
            # Includes conservative headroom for row framing/type representation.
            preflight(self.connection, request_bytes + 2 * int(payload) + 128 * rows + 1024)
        try:
            result = super().execute(query, params, **kwargs)
        except psycopg.Error:
            record(self.connection, sql, request_bytes, 0, 0)
            raise
        record(
            self.connection,
            sql,
            request_bytes,
            result_bytes(self.pgresult),
            self.rowcount if self.rowcount > 0 else 0,
        )
        return result
