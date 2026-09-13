"""Shared production entrypoint; trigger claims require external run-log corroboration."""

from __future__ import annotations

import hmac
import json
import os
import re
from http.server import BaseHTTPRequestHandler

import psycopg

from .football_scheduler import run_football_scheduler
from .scheduler_budget import SchedulerCursor


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        secret = os.environ.get("CRON_SECRET", "").strip()
        if not secret or not hmac.compare_digest(
            self.headers.get("Authorization", ""), f"Bearer {secret}"
        ):
            self.respond(401, {"state": "UNAUTHORIZED", "provider_calls": 0})
            return
        trigger = self.headers.get("X-Football-Trigger")
        code_commit = os.environ.get("VERCEL_GIT_COMMIT_SHA", "").strip()
        if trigger == "github-public-schedule":
            expected_commit = self.headers.get("X-Football-Expected-SHA", "").strip()
            if (
                re.fullmatch(r"[0-9a-f]{40}", expected_commit) is None
                or re.fullmatch(r"[0-9a-f]{40}", code_commit) is None
                or not hmac.compare_digest(expected_commit, code_commit)
            ):
                self.respond(
                    409,
                    {"state": "AUTHORITY_MISMATCH", "provider_calls": 0},
                )
                return
        url = os.environ.get("DATABASE_URL_UNPOOLED") or os.environ.get("DATABASE_URL")
        if not url:
            self.respond(503, {"state": "DATABASE_NOT_CONFIGURED", "provider_calls": 0})
            return
        source = "MANUAL_CANONICAL"
        if self.headers.get("User-Agent", "") == "vercel-cron/1.0":
            source = "VERCEL_CRON_CLAIMED"
        elif trigger == "github-schedule":
            source = "GITHUB_SCHEDULE_CLAIMED"
        elif trigger == "github-public-schedule":
            source = "PUBLIC_GITHUB_SCHEDULE_CLAIMED"
        try:
            with psycopg.connect(
                url,
                autocommit=True,
                cursor_factory=SchedulerCursor,
                connect_timeout=5,
                options="-c statement_timeout=5000 -c lock_timeout=1000",
            ) as connection:
                result = run_football_scheduler(
                    connection,
                    dict(os.environ),
                    trigger_source=source,
                    request_id=self.headers.get("X-Football-Run-Id")
                    or self.headers.get("X-Vercel-Id"),
                )
        except (OSError, ValueError, RuntimeError, psycopg.Error) as error:
            self.respond(
                500,
                {
                    "state": "FAILED",
                    "error_type": type(error).__name__,
                    "provider_calls": "UNKNOWN_CHECK_DURABLE_RUN",
                },
            )
            return
        response = dict(result)
        if trigger == "github-public-schedule":
            response["code_commit"] = code_commit
        self.respond(
            200 if result["state"] in ("COMPLETE", "PARTIAL", "SKIPPED_RUN_IN_PROGRESS") else 503,
            response,
        )

    def respond(self, status, body):
        value = json.dumps(body, sort_keys=True, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(value)))
        self.end_headers()
        self.wfile.write(value)
