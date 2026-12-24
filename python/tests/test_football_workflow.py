from __future__ import annotations

import io
import json
import textwrap
import urllib.error
import urllib.request
from pathlib import Path

import pytest


def workflow_script() -> str:
    source = (Path(__file__).resolve().parents[2] / ".github/workflows/football.yml").read_text()
    block = source.split("python3 - <<'PY'\n", 1)[1].split("\n          PY", 1)[0]
    return textwrap.dedent(block)


def execute_http_error(monkeypatch, capsys, body: bytes):
    error = urllib.error.HTTPError(
        "https://elevenvector.vercel.app/api/cron/football",
        503,
        "Service Unavailable",
        {},
        io.BytesIO(body),
    )
    monkeypatch.setenv("CRON_SECRET", "never-print-this-secret")
    monkeypatch.setenv("FOOTBALL_SOURCE", "github-schedule")
    monkeypatch.setenv("RUN_ID", "test-run-id")
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: (_ for _ in ()).throw(error))
    with pytest.raises(SystemExit) as stopped:
        exec(compile(workflow_script(), "football-workflow", "exec"), {})
    assert stopped.value.code == 1
    return capsys.readouterr().out


def test_football_workflow_is_guarded_to_upstream_repo():
    source = (Path(__file__).resolve().parents[2] / ".github/workflows/football.yml").read_text()
    assert "github.repository == 'Nazovuk/elevenvector'" in source


def test_http_error_prints_only_sanitized_scheduler_receipt(monkeypatch, capsys):
    output = execute_http_error(
        monkeypatch,
        capsys,
        json.dumps(
            {
                "state": "FAILED",
                "error_type": "ValueError",
                "error_code": "EXACT_RESPONSE_VERSION_MISSING",
                "run_id": "safe-run-id",
                "application_bytes": 7306,
                "provider_calls": [],
                "secret": "must-not-appear",
                "payload": {"raw": "must-not-appear"},
            }
        ).encode(),
    )
    assert json.loads(output) == {
        "application_bytes": 7306,
        "error_code": "EXACT_RESPONSE_VERSION_MISSING",
        "error_type": "ValueError",
        "http_status": 503,
        "provider_call_count": 0,
        "run_id": "safe-run-id",
        "state": "FAILED",
    }
    assert "must-not-appear" not in output
    assert "never-print-this-secret" not in output


@pytest.mark.parametrize("body", [b"", b"not-json", b'[{"state":"FAILED"}]'])
def test_http_error_handles_empty_malformed_and_non_object_bodies(monkeypatch, capsys, body):
    output = execute_http_error(monkeypatch, capsys, body)
    assert json.loads(output) == {
        "application_bytes": None,
        "error_code": None,
        "error_type": None,
        "http_status": 503,
        "provider_call_count": None,
        "run_id": None,
        "state": None,
    }
