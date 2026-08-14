"""Authenticated daily Vercel entrypoint for M13.10 product coverage refresh."""

from __future__ import annotations

import hmac
import json
import os
import sys
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "src"))

from elevenvector_quantitative.product_refresh import (
    execute_product_refresh,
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
            with psycopg.connect(database_url, autocommit=True) as connection:
                result = execute_product_refresh(
                    connection,
                    dict(os.environ),
                    as_of=datetime.now(UTC),
                    trigger_source="VERCEL_CRON",
                )
        except OSError, RuntimeError, ValueError, psycopg.Error:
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
        body = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
