#!/usr/bin/env python3

import json
import os
import subprocess
from pathlib import Path

KEY = os.environ["HIGHLIGHTLY_API_KEY"]
BASE = "https://soccer.highlightly.net"
OUT = Path("/tmp/elevenvector-audit/highlightly-final-wave")
OUT.mkdir(parents=True, exist_ok=True)

TARGETS = [
    {
        "label": "England Championship",
        "country": "England",
        "league": "Championship",
    },
    {
        "label": "Germany 2. Bundesliga",
        "country": "Germany",
        "league": "2. Bundesliga",
    },
    {
        "label": "France Ligue 2",
        "country": "France",
        "league": "Ligue 2",
    },
    {
        "label": "Uruguay Primera Division",
        "country": "Uruguay",
        "league": "Primera División",
    },
    {
        "label": "Bolivia Division Profesional",
        "country": "Bolivia",
        "league": "Primera División",
    },
]

CRITICAL = [
    "Expected Goals",
    "Expected Assists",
    "Big Chances Created",
    "Possession",
    "Shots on target",
    "Shots off target",
    "Key Passes",
    "Passes Into Final Third",
    "Successful Tackles",
    "Interceptions",
    "Yellow cards",
    "Red cards",
]

def curl_json(url, outfile):
    subprocess.run(
        [
            "curl",
            "-sS",
            "-H",
            f"x-rapidapi-key: {KEY}",
            url,
            "-o",
            str(outfile),
        ],
        check=True,
    )

    with open(outfile) as f:
        return json.load(f)

def rows_of(d):
    if isinstance(d, dict):
        return d.get("data", [])
    if isinstance(d, list):
        return d
    return []

def resolve_league(target):
    from urllib.parse import urlencode

    q = urlencode({
        "countryName": target["country"],
        "leagueName": target["league"],
        "limit": 100,
    })

    path = OUT / (
        target["label"]
        .lower()
        .replace(" ", "-")
        .replace(".", "")
        + "-league.json"
    )

    d = curl_json(
        f"{BASE}/leagues?{q}",
        path,
    )

    rows = rows_of(d)

    exact = []

    for x in rows:
        country = (x.get("country") or {}).get("name")
        name = x.get("name")

        if country == target["country"] and name == target["league"]:
            exact.append(x)

    if not exact:
        return None

    return exact[0]

def latest_season(league):
    seasons = league.get("seasons", [])

    values = []

    for s in seasons:
        if isinstance(s, dict):
            v = s.get("season")
        else:
            v = s

        if isinstance(v, int):
            values.append(v)

    if not values:
        return None

    return max(values)

def find_finished(league_id, season, slug):
    offset = 0
    limit = 100

    while True:
        path = OUT / f"{slug}-matches-{offset}.json"

        d = curl_json(
            f"{BASE}/matches?"
            f"leagueId={league_id}&season={season}"
            f"&limit={limit}&offset={offset}",
            path,
        )

        rows = rows_of(d)

        finished = [
            m
            for m in rows
            if (m.get("state") or {}).get("description") == "Finished"
        ]

        if finished:
            finished.sort(
                key=lambda m: m.get("date", ""),
                reverse=True,
            )
            return finished[0], d

        pagination = d.get("pagination", {}) if isinstance(d, dict) else {}

        total = pagination.get("totalCount", len(rows))

        if offset + len(rows) >= total:
            return None, d

        offset += limit

def starters_count(lineup):
    if not isinstance(lineup, dict):
        return None

    total = 0

    for side in ("homeTeam", "awayTeam"):
        for row in (lineup.get(side) or {}).get("initialLineup", []):
            if isinstance(row, list):
                total += len(row)

    return total

report = {}

for target in TARGETS:
    label = target["label"]
    slug = (
        label.lower()
        .replace(" ", "-")
        .replace(".", "")
    )

    print("\n" + "=" * 80)
    print(label)
    print("=" * 80)

    league = resolve_league(target)

    if not league:
        print("LEAGUE IDENTITY NOT FOUND")
        report[label] = {
            "state": "IDENTITY_UNRESOLVED"
        }
        continue

    league_id = league.get("id")
    season = latest_season(league)

    print("league id:", league_id)
    print("season:", season)

    if not league_id or not season:
        report[label] = {
            "state": "IDENTITY_INCOMPLETE"
        }
        continue

    fixture, discovery = find_finished(
        league_id,
        season,
        slug,
    )

    if not fixture:
        print("NO FINISHED FIXTURE AFTER PAGINATION")
        report[label] = {
            "league_id": league_id,
            "season": season,
            "state": "NO_COMPLETED_SAMPLE"
        }
        continue

    mid = fixture["id"]

    print(
        fixture.get("date"),
        "|",
        (fixture.get("homeTeam") or {}).get("name"),
        "vs",
        (fixture.get("awayTeam") or {}).get("name"),
        "| id=", mid,
    )

    lineup = curl_json(
        f"{BASE}/lineups/{mid}",
        OUT / f"{slug}-lineup.json",
    )

    stats = curl_json(
        f"{BASE}/statistics/{mid}",
        OUT / f"{slug}-stats.json",
    )

    box = curl_json(
        f"{BASE}/box-score/{mid}",
        OUT / f"{slug}-box.json",
    )

    stats_n = (
        len(stats[0].get("statistics", []))
        if isinstance(stats, list) and stats
        else None
    )

    players_n = (
        len(box[0].get("players", []))
        if isinstance(box, list) and box
        else None
    )

    names = set()

    if isinstance(stats, list) and stats:
        names = {
            x.get("displayName")
            for x in stats[0].get("statistics", [])
        }

    critical = {
        feature: feature in names
        for feature in CRITICAL
    }

    print("starters total:", starters_count(lineup))
    print("stats/team:", stats_n)
    print("players/team:", players_n)

    print("critical:")
    for k, v in critical.items():
        print(f"  {k:28}: {'YES' if v else 'NO'}")

    report[label] = {
        "league_id": league_id,
        "season": season,
        "fixture_id": mid,
        "starters_total": starters_count(lineup),
        "stats_per_team": stats_n,
        "players_per_team": players_n,
        "critical": critical,
    }

print("\n" + "=" * 80)
print("FINAL REPORT")
print("=" * 80)

print(json.dumps(
    report,
    indent=2,
    ensure_ascii=False
))
