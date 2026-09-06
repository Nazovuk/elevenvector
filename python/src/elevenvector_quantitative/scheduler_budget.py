"""Application-byte and wall-clock guard for the canonical scheduler connection."""

from __future__ import annotations

import json
import time

import psycopg

MAX_APPLICATION_BYTES = 750_000


class SchedulerBudgetExceeded(RuntimeError):
    pass


def size(value):
    return len(json.dumps(value, default=str, separators=(",", ":")).encode())


class SchedulerCursor(psycopg.Cursor):
    def charge(self, value):
        budget = getattr(self.connection, "football_budget", None)
        if budget is not None and not budget["audit"]:
            budget["bytes"] += size(value)
            if budget["bytes"] > MAX_APPLICATION_BYTES or time.monotonic() > budget["deadline"]:
                raise SchedulerBudgetExceeded("SCHEDULER_APPLICATION_BUDGET_EXCEEDED")

    def execute(self, query, params=None, **kwargs):
        self.charge((query, params))
        return super().execute(query, params, **kwargs)

    def fetchone(self):
        row = super().fetchone()
        self.charge(row)
        return row

    def fetchall(self):
        rows = super().fetchall()
        self.charge(rows)
        return rows
