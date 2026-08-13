"""Authenticated daily Vercel entrypoint for M13.9 outcome collection."""

from __future__ import annotations

import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "src"))

from elevenvector_quantitative.outcome_collection import (
    ProspectiveOutcomeCollector,
)


class handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        expected = os.environ.get("CRON_SECRET", "").strip()
        supplied = self.headers.get("Authorization", "")
        if not expected or not hmac.compare_digest(supplied, f"Bearer {expected}"):
            self._json(401, {"status": "UNAUTHORIZED", "provider_calls": 0})
            return
        database_url = (
            os.environ.get("DATABASE_URL_UNPOOLED")
            or os.environ.get("DATABASE_URL")
            or ""
        ).strip()
        if not database_url:
            self._json(503, {"status": "DATABASE_NOT_CONFIGURED", "provider_calls": 0})
            return
        try:
            with psycopg.connect(database_url) as connection:
                result = ProspectiveOutcomeCollector(connection).run(
                    api_key=os.environ.get("HIGHLIGHTLY_API_KEY"),
                    trigger_source="VERCEL_CRON",
                )
        except psycopg.Error, OSError, ValueError:
            self._json(
                500,
                {
                    "status": "FAILED",
                    "provider_calls": 0,
                    "monetary_cost_gbp": "0.00",
                },
            )
            return
        self._json(200, result)

    def _json(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
