"""Shared production entrypoint; trigger claims require external run-log corroboration."""

from __future__ import annotations

import hmac
import json
import os
import re
from http.server import BaseHTTPRequestHandler

import psycopg

from .football_scheduler import run_football_scheduler
from .qstash_auth import QStashSignatureError, verify_qstash_signature
from .scheduler_budget import SchedulerCursor


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._handle_request(b"")

    def do_POST(self):
        if self.headers.get("X-Football-Trigger") != "qstash-schedule":
            self.respond(400, {"state": "INVALID_REQUEST", "provider_calls": 0})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if length < 0 or length > 1024:
            self.respond(400, {"state": "INVALID_REQUEST", "provider_calls": 0})
            return
        self._handle_request(self.rfile.read(length))

    def _handle_request(self, body):
        trigger = self.headers.get("X-Football-Trigger")
        trusted_external_triggers = {
            "github-public-schedule": "PUBLIC_GITHUB_SCHEDULE_CLAIMED",
            "qstash-schedule": "QSTASH_SCHEDULE_CLAIMED",
        }
        if trigger == "qstash-schedule":
            if getattr(self, "command", "GET") != "POST" or body != b"{}":
                self.respond(400, {"state": "INVALID_REQUEST", "provider_calls": 0})
                return
            try:
                claims = verify_qstash_signature(
                    self.headers.get("Upstash-Signature", ""),
                    body,
                    os.environ.get("QSTASH_SCHEDULER_URL", "").strip(),
                    os.environ.get("QSTASH_CURRENT_SIGNING_KEY", "").strip(),
                    os.environ.get("QSTASH_NEXT_SIGNING_KEY", "").strip(),
                )
            except QStashSignatureError as error:
                self.respond(
                    401,
                    {
                        "state": "UNAUTHORIZED",
                        "error_code": error.code,
                        "provider_calls": 0,
                    },
                )
                return
        else:
            secret = os.environ.get("CRON_SECRET", "").strip()
            if not secret or not hmac.compare_digest(
                self.headers.get("Authorization", ""), f"Bearer {secret}"
            ):
                self.respond(401, {"state": "UNAUTHORIZED", "provider_calls": 0})
                return
            if trigger and trigger not in {"github-schedule", *trusted_external_triggers}:
                self.respond(400, {"state": "UNTRUSTED_TRIGGER", "provider_calls": 0})
                return
        code_commit = os.environ.get("VERCEL_GIT_COMMIT_SHA", "").strip()
        if trigger in trusted_external_triggers:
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
        elif trigger in trusted_external_triggers:
            source = trusted_external_triggers[trigger]
        request_id = self.headers.get("X-Football-Run-Id") or self.headers.get("X-Vercel-Id")
        if trigger == "qstash-schedule":
            request_id = claims["jti"]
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
                    request_id=request_id,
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
        if trigger in trusted_external_triggers:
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
