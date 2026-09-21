"""Vercel adapters expose real handlers without changing the shared HTTP contract."""

import ast
import base64
import hashlib
import hmac
import importlib.util
import io
import json
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest.mock import Mock

import pytest

from elevenvector_quantitative import football_http
from elevenvector_quantitative.scheduler_budget import SchedulerCursor

ROOT = Path(__file__).resolve().parents[2]
ROUTES = ("football", "product", "results", "outcomes")


def load_adapter(route):
    path = ROOT / "api" / "cron" / f"{route}.py"
    spec = importlib.util.spec_from_file_location(f"football_adapter_{route}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.handler


@pytest.fixture(params=ROUTES)
def adapter(request, monkeypatch):
    connect = Mock(side_effect=AssertionError("unexpected database access"))
    run = Mock(side_effect=AssertionError("unexpected scheduler execution"))
    monkeypatch.setattr(football_http.psycopg, "connect", connect)
    monkeypatch.setattr(football_http, "run_football_scheduler", run)
    first = load_adapter(request.param)
    second = load_adapter(request.param)
    connect.assert_not_called()
    run.assert_not_called()
    for cls in (first, second):
        assert issubclass(cls, BaseHTTPRequestHandler)
        assert cls.do_GET is football_http.handler.do_GET
        assert cls.respond is football_http.handler.respond
    return first


def request_instance(adapter, headers, *, body=b"", method="GET"):
    instance = object.__new__(adapter)
    instance.headers = headers
    instance.command = method
    instance.rfile = io.BytesIO(body)
    instance.wfile = io.BytesIO()
    instance.send_response = Mock()
    instance.send_header = Mock()
    instance.end_headers = Mock()
    return instance


def qstash_signature(body, *, key="current-test-key", subject="https://example.test/cron"):
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256"}).encode()).decode().rstrip("=")
    claims = {
        "iss": "Upstash",
        "sub": subject,
        "nbf": 0,
        "exp": 2_000_000_000,
        "jti": "qstash-test-message",
        "body": base64.urlsafe_b64encode(hashlib.sha256(body).digest()).decode(),
    }
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    signed = f"{header}.{payload}"
    signature = (
        base64.urlsafe_b64encode(hmac.new(key.encode(), signed.encode(), hashlib.sha256).digest())
        .decode()
        .rstrip("=")
    )
    return f"{signed}.{signature}"


def response(instance, status):
    instance.send_response.assert_called_once_with(status)
    body = instance.wfile.getvalue()
    headers = dict(call.args for call in instance.send_header.call_args_list)
    assert headers == {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
        "Content-Length": str(len(body)),
    }
    instance.end_headers.assert_called_once_with()
    return json.loads(body)


def test_explicit_handler_declarations_and_cron_mapping():
    for route in ROUTES:
        tree = ast.parse((ROOT / "api" / "cron" / f"{route}.py").read_text())
        classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
        assert len(classes) == 1
        assert classes[0].name == "handler"
        # Methods stay inherited: no independent business logic in an adapter.
        assert not any(isinstance(node, ast.FunctionDef) for node in classes[0].body)
    config = json.loads((ROOT / "vercel.json").read_text())
    assert config["functions"]["api/**/*.py"]["maxDuration"] == 60
    assert {row["path"] for row in config["crons"]} == {
        "/api/cron/results",
        "/api/cron/product",
        "/api/cron/outcomes",
    }


def test_authentication_failure_has_no_side_effects(adapter, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "test-only")
    instance = request_instance(adapter, {"Authorization": "Bearer wrong"})
    instance.do_GET()
    assert response(instance, 401) == {"state": "UNAUTHORIZED", "provider_calls": 0}
    football_http.psycopg.connect.assert_not_called()
    football_http.run_football_scheduler.assert_not_called()


def test_missing_database_contract(adapter, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "test-only")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL_UNPOOLED", raising=False)
    instance = request_instance(adapter, {"Authorization": "Bearer test-only"})
    instance.do_GET()
    assert response(instance, 503) == {"state": "DATABASE_NOT_CONFIGURED", "provider_calls": 0}
    football_http.psycopg.connect.assert_not_called()


@pytest.mark.parametrize(
    "expected,deployed",
    [
        ("", "a" * 40),
        ("not-a-sha", "a" * 40),
        ("a" * 40, ""),
        ("a" * 40, "b" * 40),
    ],
)
def test_public_clock_fails_closed_before_database_access(adapter, monkeypatch, expected, deployed):
    monkeypatch.setenv("CRON_SECRET", "test-only")
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://local-test-only")
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", deployed)
    instance = request_instance(
        adapter,
        {
            "Authorization": "Bearer test-only",
            "X-Football-Trigger": "github-public-schedule",
            "X-Football-Expected-SHA": expected,
        },
    )
    instance.do_GET()
    assert response(instance, 409) == {
        "state": "AUTHORITY_MISMATCH",
        "provider_calls": 0,
    }
    football_http.psycopg.connect.assert_not_called()
    football_http.run_football_scheduler.assert_not_called()


def test_public_clock_delegates_only_for_exact_deployment_sha(adapter, monkeypatch):
    commit = "a" * 40
    monkeypatch.setenv("CRON_SECRET", "test-only")
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://local-test-only")
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", commit)
    connection = object()
    monkeypatch.setattr(
        football_http.psycopg, "connect", Mock(return_value=nullcontext(connection))
    )
    result = {"state": "COMPLETE", "provider_calls": 0, "run_id": "scheduler-run"}
    run = Mock(return_value=result)
    monkeypatch.setattr(football_http, "run_football_scheduler", run)
    instance = request_instance(
        adapter,
        {
            "Authorization": "Bearer test-only",
            "X-Football-Trigger": "github-public-schedule",
            "X-Football-Expected-SHA": commit,
            "X-Football-Run-Id": "public-clock-run",
        },
    )
    instance.do_GET()
    assert response(instance, 200) == {**result, "code_commit": commit}
    run.assert_called_once_with(
        connection,
        dict(football_http.os.environ),
        trigger_source="PUBLIC_GITHUB_SCHEDULE_CLAIMED",
        request_id="public-clock-run",
    )


def test_qstash_clock_delegates_without_cron_secret(adapter, monkeypatch):
    commit = "a" * 40
    body = b"{}"
    url = "https://example.test/cron"
    monkeypatch.delenv("CRON_SECRET", raising=False)
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://local-test-only")
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", commit)
    monkeypatch.setenv("QSTASH_SCHEDULER_URL", url)
    monkeypatch.setenv("QSTASH_CURRENT_SIGNING_KEY", "current-test-key")
    monkeypatch.setenv("QSTASH_NEXT_SIGNING_KEY", "next-test-key")
    connection = object()
    monkeypatch.setattr(
        football_http.psycopg, "connect", Mock(return_value=nullcontext(connection))
    )
    result = {"state": "COMPLETE", "provider_calls": 0, "run_id": "scheduler-run"}
    run = Mock(return_value=result)
    monkeypatch.setattr(football_http, "run_football_scheduler", run)
    instance = request_instance(
        adapter,
        {
            "Content-Length": "2",
            "Upstash-Signature": qstash_signature(body),
            "Upstash-Message-Id": "msg_qstash_test",
            "X-Football-Trigger": "qstash-schedule",
            "X-Football-Expected-SHA": commit,
        },
        body=body,
        method="POST",
    )
    instance.do_POST()
    assert response(instance, 200) == {**result, "code_commit": commit}
    run.assert_called_once_with(
        connection,
        dict(football_http.os.environ),
        trigger_source="QSTASH_SCHEDULE_CLAIMED",
        request_id="qstash-test-message",
    )


@pytest.mark.parametrize(
    "case",
    ["missing", "invalid", "wrong-subject", "tampered-body", "get"],
)
def test_qstash_clock_fails_closed_before_database_access(adapter, monkeypatch, case):
    body = b"{}"
    signed_body = b'{"tampered":true}' if case == "tampered-body" else body
    subject = "https://wrong.test/cron" if case == "wrong-subject" else "https://example.test/cron"
    signature = qstash_signature(signed_body, subject=subject)
    if case == "missing":
        signature = ""
    elif case == "invalid":
        signature = f"{signature[:-1]}A"
    monkeypatch.setenv("QSTASH_SCHEDULER_URL", "https://example.test/cron")
    monkeypatch.setenv("QSTASH_CURRENT_SIGNING_KEY", "current-test-key")
    monkeypatch.setenv("QSTASH_NEXT_SIGNING_KEY", "next-test-key")
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", "a" * 40)
    instance = request_instance(
        adapter,
        {
            "Content-Length": "2",
            "Upstash-Signature": signature,
            "X-Football-Trigger": "qstash-schedule",
            "X-Football-Expected-SHA": "a" * 40,
        },
        body=body,
        method="GET" if case == "get" else "POST",
    )
    getattr(instance, "do_GET" if case == "get" else "do_POST")()
    expected_status = 400 if case == "get" else 401
    expected = {
        "state": "INVALID_REQUEST" if case == "get" else "UNAUTHORIZED",
        "provider_calls": 0,
    }
    if case != "get":
        expected["error_code"] = {
            "missing": "QSTASH_SIGNATURE_MISSING",
            "invalid": "QSTASH_SIGNATURE_INVALID",
            "wrong-subject": "QSTASH_SUBJECT_INVALID",
            "tampered-body": "QSTASH_BODY_HASH_INVALID",
        }[case]
    assert response(instance, expected_status) == expected
    football_http.psycopg.connect.assert_not_called()
    football_http.run_football_scheduler.assert_not_called()


@pytest.mark.parametrize("content_length", ["invalid", "-1", "1025"])
def test_qstash_clock_rejects_malformed_body_length(adapter, content_length):
    instance = request_instance(
        adapter,
        {
            "Content-Length": content_length,
            "X-Football-Trigger": "qstash-schedule",
        },
        body=b"{}",
        method="POST",
    )
    instance.do_POST()
    assert response(instance, 400) == {"state": "INVALID_REQUEST", "provider_calls": 0}
    football_http.psycopg.connect.assert_not_called()
    football_http.run_football_scheduler.assert_not_called()


def test_qstash_clock_sha_mismatch_precedes_database_access(adapter, monkeypatch):
    body = b"{}"
    monkeypatch.setenv("QSTASH_SCHEDULER_URL", "https://example.test/cron")
    monkeypatch.setenv("QSTASH_CURRENT_SIGNING_KEY", "current-test-key")
    monkeypatch.setenv("QSTASH_NEXT_SIGNING_KEY", "next-test-key")
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", "a" * 40)
    instance = request_instance(
        adapter,
        {
            "Content-Length": "2",
            "Upstash-Signature": qstash_signature(body),
            "X-Football-Trigger": "qstash-schedule",
            "X-Football-Expected-SHA": "b" * 40,
        },
        body=body,
        method="POST",
    )
    instance.do_POST()
    assert response(instance, 409) == {"state": "AUTHORITY_MISMATCH", "provider_calls": 0}
    football_http.psycopg.connect.assert_not_called()
    football_http.run_football_scheduler.assert_not_called()


def test_unknown_trigger_is_rejected_before_database_access(adapter, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "test-only")
    instance = request_instance(
        adapter,
        {"Authorization": "Bearer test-only", "X-Football-Trigger": "unknown-clock"},
    )
    instance.do_GET()
    assert response(instance, 400) == {"state": "UNTRUSTED_TRIGGER", "provider_calls": 0}
    football_http.psycopg.connect.assert_not_called()
    football_http.run_football_scheduler.assert_not_called()


def test_post_does_not_expand_legacy_bearer_authority(adapter, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "test-only")
    instance = request_instance(
        adapter,
        {"Authorization": "Bearer test-only", "Content-Length": "2"},
        body=b"{}",
        method="POST",
    )
    instance.do_POST()
    assert response(instance, 400) == {"state": "INVALID_REQUEST", "provider_calls": 0}
    football_http.psycopg.connect.assert_not_called()
    football_http.run_football_scheduler.assert_not_called()


@pytest.mark.parametrize(
    "state,status",
    [("COMPLETE", 200), ("PARTIAL", 200), ("SKIPPED_RUN_IN_PROGRESS", 200), ("FAILED", 503)],
)
def test_valid_cron_delegates_once_and_preserves_response(adapter, monkeypatch, state, status):
    monkeypatch.setenv("CRON_SECRET", "test-only")
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://local-test-only")
    connection = object()
    connect = Mock(return_value=nullcontext(connection))
    result = {"state": state, "provider_calls": 0, "detail": {"test": True}}
    run = Mock(return_value=result)
    monkeypatch.setattr(football_http.psycopg, "connect", connect)
    monkeypatch.setattr(football_http, "run_football_scheduler", run)
    instance = request_instance(
        adapter,
        {
            "Authorization": "Bearer test-only",
            "User-Agent": "vercel-cron/1.0",
            "X-Vercel-Id": "local-test-request",
        },
    )
    instance.do_GET()
    assert response(instance, status) == result
    run.assert_called_once()
    assert run.call_args.args[0] is connection
    assert run.call_args.kwargs == {
        "trigger_source": "VERCEL_CRON_CLAIMED",
        "request_id": "local-test-request",
    }
    assert connect.call_args.kwargs == {
        "autocommit": True,
        "cursor_factory": SchedulerCursor,
        "connect_timeout": 5,
        "options": "-c statement_timeout=5000 -c lock_timeout=1000",
    }


@pytest.mark.parametrize("error", [OSError, ValueError, RuntimeError, football_http.psycopg.Error])
def test_exception_mapping_unchanged(adapter, monkeypatch, error):
    monkeypatch.setenv("CRON_SECRET", "test-only")
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://local-test-only")
    monkeypatch.setattr(football_http.psycopg, "connect", Mock(return_value=nullcontext(object())))
    run = Mock(side_effect=error("sensitive-test-message"))
    monkeypatch.setattr(football_http, "run_football_scheduler", run)
    instance = request_instance(adapter, {"Authorization": "Bearer test-only"})
    instance.do_GET()
    assert response(instance, 500) == {
        "state": "FAILED",
        "error_type": error.__name__,
        "provider_calls": "UNKNOWN_CHECK_DURABLE_RUN",
    }
    assert b"sensitive-test-message" not in instance.wfile.getvalue()
    run.assert_called_once()
