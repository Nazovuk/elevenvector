#!/usr/bin/env python3

import json
import os
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timezone

BASE = "https://soccer.highlightly.net"
KEY = os.environ.get("HIGHLIGHTLY_API_KEY")

if not KEY:
    raise SystemExit("HIGHLIGHTLY_API_KEY is not loaded.")

OUT = Path("/tmp/elevenvector-audit/highlightly")
OUT.mkdir(parents=True, exist_ok=True)

request_count = 0


def get(path, label):
    global request_count
    request_count += 1

    url = f"{BASE}{path}"
    outfile = OUT / f"{label}.json"
    headerfile = OUT / f"{label}.headers"

    cmd = [
        "curl",
        "-sS",
        "--max-time", "30",
        "-D", str(headerfile),
        "-o", str(outfile),
        "-w", "%{http_code}",
        "-H", f"x-rapidapi-key: {KEY}",
        url,
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
        )
    except Exception as e:
        return {
            "label": label,
            "state": "PROVIDER_ERROR",
            "error": str(e),
        }

    try:
        status = int(result.stdout.strip()[-3:])
    except Exception:
        status = None

    if result.returncode != 0:
        return {
            "label": label,
            "state": "PROVIDER_ERROR",
            "http": status,
            "error": result.stderr.strip() or "curl failed",
        }

    try:
        body = outfile.read_bytes()
        data = json.loads(body)
    except Exception:
        preview = ""
        try:
            preview = outfile.read_text(errors="replace")[:200]
        except Exception:
            pass

        return {
            "label": label,
            "state": "PROVIDER_ERROR",
            "http": status,
            "error": f"Non-JSON response: {preview}",
        }

    if status == 429:
        state = "RATE_LIMITED"
    elif status in {401, 403}:
        state = "AUTH_OR_ACCESS_ERROR"
    elif status is not None and status >= 400:
        state = "PROVIDER_ERROR"
    elif data == [] or data == {}:
        state = "SUCCESS_EMPTY"
    else:
        state = "SUCCESS_DATA"

    return {
        "label": label,
        "state": state,
        "http": status,
        "data": data,
    }


def describe(result):
    data = result.get("data")

    summary = {
        "state": result["state"],
        "http": result.get("http"),
    }

    if isinstance(data, list):
        summary["items"] = len(data)
        if data and isinstance(data[0], dict):
            summary["first_keys"] = list(data[0].keys())

    elif isinstance(data, dict):
        summary["keys"] = list(data.keys())
        if isinstance(data.get("data"), list):
            summary["items"] = len(data["data"])

    if result.get("error"):
        summary["error"] = result["error"]

    return summary


def first_player_id(box):
    data = box.get("data")

    if not isinstance(data, list):
        return None

    for team in data:
        for player in team.get("players", []):
            pid = player.get("id")
            minutes = player.get("minutesPlayed") or 0

            if pid and minutes:
                return pid

    return None

if len(sys.argv) == 3 and sys.argv[1] == "--smoke":
    match_id = sys.argv[2]

    result = get(
        f"/matches/{match_id}",
        "smoke_match",
    )

    report = {
        "provider": "Highlightly",
        "mode": "smoke",
        "transport": "curl",
        "run_at": datetime.now(timezone.utc).isoformat(),
        "match_id": match_id,
        "requests_used": request_count,
        "result": describe(result),
    }

    print(json.dumps(report, indent=2, ensure_ascii=False))
    sys.exit(0)
if len(sys.argv) != 4:
    raise SystemExit(
        "Usage: highlightly_audit.py MATCH_ID HOME_TEAM_ID AWAY_TEAM_ID"
    )

match_id, home_id, away_id = sys.argv[1:4]

results = {}

tests = [
    ("match", f"/matches/{match_id}"),
    ("lineups", f"/lineups/{match_id}"),
    ("statistics", f"/statistics/{match_id}"),
    ("box_score", f"/box-score/{match_id}"),
    ("home_last5", f"/last-five-games?teamId={home_id}"),
    ("away_last5", f"/last-five-games?teamId={away_id}"),
]

for label, path in tests:
    results[label] = get(path, label)

player_id = first_player_id(results["box_score"])

if player_id:
    results["player_summary"] = get(
        f"/players/{player_id}",
        "player_summary",
    )
    results["player_statistics"] = get(
        f"/players/{player_id}/statistics",
        "player_statistics",
    )

report = {
    "provider": "Highlightly",
    "transport": "curl",
    "run_at": datetime.now(timezone.utc).isoformat(),
    "match_id": match_id,
    "home_team_id": home_id,
    "away_team_id": away_id,
    "sample_player_id": player_id,
    "requests_used": request_count,
    "results": {
        key: describe(value)
        for key, value in results.items()
    },
}

(OUT / "report.json").write_text(
    json.dumps(report, indent=2, ensure_ascii=False)
)

print(json.dumps(report, indent=2, ensure_ascii=False))
print(f"\nRaw audit files: {OUT}")
