#!/usr/bin/env python3

import json
import os
import subprocess
from pathlib import Path
from datetime import datetime, timezone

KEY = os.getenv("HIGHLIGHTLY_API_KEY")
BASE = "https://soccer.highlightly.net"

if not KEY:
    raise SystemExit("HIGHLIGHTLY_API_KEY missing")

OUT = Path("/tmp/elevenvector-audit/highlightly-cross")
OUT.mkdir(parents=True, exist_ok=True)

LEAGUES = {
    "Bulgaria": "First League",
    "Serbia": "Super Liga",
    "Switzerland": "Super League",
    "Japan": "J1 League",
    "Brazil": "Serie A",
}

def curl_json(url, outfile):
    cmd = [
        "curl", "-sS",
        "-H", f"x-rapidapi-key: {KEY}",
        url,
        "-o", str(outfile),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        return None, r.stderr.strip()

    try:
        return json.loads(outfile.read_text()), None
    except Exception as e:
        return None, str(e)

def find_completed_fixture(country, league_name):
    # Search a reasonable historical window.
    dates = [
        "2026-08-10",
        "2026-08-09",
        "2026-08-08",
        "2026-08-07",
        "2026-08-06",
        "2026-08-05",
        "2026-08-04",
        "2026-08-03",
    ]

    for date in dates:
        path = OUT / f"{country.lower()}-{date}.json"

        data, err = curl_json(
            f"{BASE}/matches?date={date}&limit=100",
            path
        )

        if err or not isinstance(data, dict):
            continue

        for m in data.get("data", []):
            if (m.get("country") or {}).get("name") != country:
                continue

            if (m.get("league") or {}).get("name") != league_name:
                continue

            if (m.get("state") or {}).get("description") != "Finished":
                continue

            return m

    return None

def get(path, label):
    outfile = OUT / f"{label}.json"
    data, err = curl_json(f"{BASE}{path}", outfile)

    if err:
        return {"state": "ERROR", "error": err}

    if data == [] or data == {}:
        return {"state": "EMPTY"}

    return {
        "state": "DATA",
        "type": type(data).__name__,
        "items": len(data) if isinstance(data, list) else None,
        "data": data,
    }

def lineup_count(d):
    if not isinstance(d, dict):
        return None

    total = 0
    for side in ("homeTeam", "awayTeam"):
        team = d.get(side, {})
        rows = team.get("initialLineup", [])
        for row in rows:
            if isinstance(row, list):
                total += len(row)

    return total

report = {}

for country, league in LEAGUES.items():
    print(f"\n=== {country} / {league} ===")

    fixture = find_completed_fixture(country, league)

    if not fixture:
        print("NO COMPLETED FIXTURE FOUND")
        report[country] = {"fixture": "NOT_FOUND"}
        continue

    mid = fixture["id"]

    print(
        fixture.get("date"),
        "|",
        (fixture.get("homeTeam") or {}).get("name"),
        "vs",
        (fixture.get("awayTeam") or {}).get("name"),
        "| id=", mid
    )

    lineup = get(f"/lineups/{mid}", f"{country}-lineup")
    stats = get(f"/statistics/{mid}", f"{country}-stats")
    box = get(f"/box-score/{mid}", f"{country}-box")

    lineup_data = lineup.get("data")
    stats_data = stats.get("data")
    box_data = box.get("data")

    starters = lineup_count(lineup_data)

    stats_per_team = None
    if isinstance(stats_data, list) and stats_data:
        stats_per_team = len(stats_data[0].get("statistics", []))

    players_per_team = None
    if isinstance(box_data, list) and box_data:
        players_per_team = len(box_data[0].get("players", []))

    report[country] = {
        "fixture_id": mid,
        "lineup_state": lineup["state"],
        "starter_entries_total": starters,
        "stats_state": stats["state"],
        "stats_per_team": stats_per_team,
        "box_state": box["state"],
        "players_per_team": players_per_team,
    }

    print("lineup:", lineup["state"], "| starters total:", starters)
    print("stats:", stats["state"], "| stats/team:", stats_per_team)
    print("box:", box["state"], "| players/team:", players_per_team)

print("\n=== SUMMARY ===")
print(json.dumps(report, indent=2, ensure_ascii=False))
