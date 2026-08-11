#!/usr/bin/env python3

import json
import math
import os
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / ".env.local"
OUT_DIR = Path("/tmp/elevenvector-audit")
OUT_DIR.mkdir(parents=True, exist_ok=True)
OUT_FILE = OUT_DIR / "free-tier-budget-simulation.json"

# Current free-tier design limits. These are versioned operational assumptions,
# not secrets. Provider response headers, when available, are also captured.
LIMITS = {
    "highlightly_daily": 100,
    "odds_api_io_hourly": 100,
    "odds_api_io_daily": 500,
    "the_odds_api_monthly_credits": 500,
}

# Conservative mapped primary universe for the current audit. Unknown/unmapped
# top flights are reported separately rather than silently included/excluded.
APPROVED_SLUGS = {
    # explicit second-tier exceptions
    "england-championship",
    "france-ligue-2",
    "germany-2-bundesliga",
    # Europe top flights observed/mapped so far
    "england-premier-league",
    "france-ligue-1",
    "germany-bundesliga",
    "italy-serie-a",
    "spain-laliga",
    "austria-bundesliga",
    "belgium-first-division-a",
    "netherlands-eredivisie",
    "turkiye-super-lig",
    "norway-eliteserien",
    "portugal-liga-portugal",
    "sweden-allsvenskan",
    "denmark-superligaen",
    "scotland-premiership",
    "finland-veikkausliiga",
    "poland-ekstraklasa",
    "bulgaria-parva-liga",
    "czechia-1-liga",
    "romania-superliga",
    "hungary-nb-i",
    "croatia-hnl",
    "slovenia-prvaliga",
    "slovakia-superliga",
    "russia-premier-league",
    "serbia-super-liga",
    "switzerland-super-league",
    "greece-super-league",
    "iceland-efsta-deild",
    "ireland-premier-division",
    "northern-ireland-premiership",
    # North America
    "usa-mls",
    "mexico-liga-mx-apertura",
    "mexico-liga-mx-clausura",
    # East Asia
    "japan-jleague",
    "republic-of-korea-k-league-1",
    "china-chinese-super-league",
    # South America
    "argentina-primera-lpf-clausura",
    "argentina-primera-lpf-apertura",
    "brazil-brasileiro-serie-a",
    "chile-primera-division",
    "colombia-liga-dimayor-finalizacion",
    "colombia-liga-dimayor-apertura",
    "ecuador-serie-a",
    "paraguay-division-de-honor-clausura",
    "paraguay-division-de-honor-apertura",
    "peru-primera-division-clausura",
    "peru-primera-division-apertura",
    "uruguay-primera-division-clausura",
    "uruguay-primera-division-apertura",
    "venezuela-primera-division",
    "bolivia-division-profesional",
}

# Lower/youth/women/etc. signals that must never be auto-admitted when a slug
# is not explicitly mapped.
EXCLUDED_MARKERS = (
    "women", "femen", "u17", "u18", "u19", "u20", "u21", "u23",
    "reserve", "reserves", "amateur", "league-one", "league-two",
    "serie-b", "segunda", "j2", "j3", "k-league-2", "1st-division",
    "2-liga", "3-liga", "superettan", "championship-1",
)


def load_env_file(path: Path) -> None:
    if not path.exists():
        raise SystemExit(f"Missing {path}. Existing local setup is required.")
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"Required configured connection is missing: {name}")
    return value


def curl_json(url: str, headers=None, capture_headers=False):
    cmd = ["curl", "-sS", "--fail-with-body"]
    header_file = None
    if capture_headers:
        header_file = OUT_DIR / f"headers-{abs(hash(url))}.txt"
        cmd += ["-D", str(header_file)]
    for k, v in (headers or {}).items():
        cmd += ["-H", f"{k}: {v}"]
    cmd.append(url)
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        return None, {}, (p.stderr or p.stdout).strip()
    try:
        data = json.loads(p.stdout)
    except json.JSONDecodeError:
        return None, {}, "non-JSON response"
    parsed_headers = {}
    if header_file and header_file.exists():
        for line in header_file.read_text(errors="ignore").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                parsed_headers[k.strip().lower()] = v.strip()
    return data, parsed_headers, None


def parse_dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:
        return None


def is_explicitly_excluded(slug: str) -> bool:
    s = (slug or "").lower()
    return any(x in s for x in EXCLUDED_MARKERS)


def classify_event(event):
    league = event.get("league") or {}
    slug = str(league.get("slug") or "").lower()
    if slug in APPROVED_SLUGS:
        return "ELIGIBLE_MAPPED"
    if is_explicitly_excluded(slug):
        return "EXCLUDED"
    return "UNMAPPED_REVIEW"


def ceildiv(a, b):
    return 0 if a <= 0 else math.ceil(a / b)


def scenario_for_day(n, shortlist_rate, binary_cap, final_cap, user_selected=0, cold=False):
    shortlist = min(n, max(0, math.ceil(n * shortlist_rate)))
    finalists = min(final_cap, shortlist)
    binary_enriched = min(binary_cap, shortlist)

    # Odds-API.io: one global WH discovery call + ML multi batches (10/event batch).
    oddsio = 1 + ceildiv(n, 10)

    # Highlightly warm steady-state: current decision-relevant enrichment only.
    # Cold mode deliberately stresses missing cache/bootstrap needs.
    per_shortlist = 4 if cold else 2
    highlightly = shortlist * per_shortlist + finalists + user_selected * 3

    # The Odds API credits: BTTS + totals costed as two market credits per enriched event.
    the_odds_credits = binary_enriched * 2 + user_selected * 2

    return {
        "pool": n,
        "shortlist": shortlist,
        "finalists": finalists,
        "binary_enriched": binary_enriched,
        "user_selected": user_selected,
        "odds_api_io_requests": oddsio,
        "highlightly_requests": highlightly,
        "the_odds_api_credits": the_odds_credits,
        "ai_calls": 0,
        "paid_cost": 0.0,
        "cache_mode": "cold" if cold else "warm",
    }


def acceptance(s):
    reasons = []
    ok = True
    if s["highlightly_requests"] > 80:  # preserve ~20% daily reserve
        ok = False
        reasons.append("Highlightly exceeds 80-request normal-operation ceiling")
    if s["odds_api_io_requests"] > 80:  # hourly reserve
        ok = False
        reasons.append("Odds-API.io exceeds 80-request hourly operating ceiling")
    if s["the_odds_api_credits"] > 16:  # daily design envelope to preserve monthly reserve
        ok = False
        reasons.append("The Odds API binary enrichment too high for monthly free-tier reserve")
    if not reasons:
        reasons.append("Within provisional free-tier operating envelope")
    return {"pass": ok, "reasons": reasons}


def main():
    load_env_file(ENV_FILE)
    oddsio_key = require_env("ODDS_API_IO_KEY")
    highlightly_key = require_env("HIGHLIGHTLY_API_KEY")
    the_odds_key = require_env("THE_ODDS_API_KEY")

    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=30)

    # One real Odds-API.io discovery request, restricted to William Hill at source.
    params = urlencode({
        "apiKey": oddsio_key,
        "sport": "football",
        "bookmaker": "William Hill",
    })
    events, oddsio_headers, oddsio_error = curl_json(
        f"https://api.odds-api.io/v3/events?{params}", capture_headers=True
    )
    if oddsio_error:
        raise SystemExit(f"Odds-API.io discovery failed: {oddsio_error}")
    if not isinstance(events, list):
        raise SystemExit("Odds-API.io returned unexpected event payload")

    # Lightweight quota probes. These do not expose credentials in output.
    _, h_headers, h_error = curl_json(
        "https://soccer.highlightly.net/leagues?limit=1",
        headers={"x-rapidapi-key": highlightly_key},
        capture_headers=True,
    )
    _, toa_headers, toa_error = curl_json(
        f"https://api.the-odds-api.com/v4/sports/?apiKey={the_odds_key}",
        capture_headers=True,
    )

    classes = Counter()
    day_all = defaultdict(int)
    day_eligible = defaultdict(int)
    eligible_events = []
    unmapped = Counter()

    for e in events:
        dt = parse_dt(e.get("date"))
        if not dt or dt < now or dt > horizon:
            continue
        cls = classify_event(e)
        classes[cls] += 1
        day = dt.date().isoformat()
        day_all[day] += 1
        if cls == "ELIGIBLE_MAPPED":
            day_eligible[day] += 1
            eligible_events.append(e)
        elif cls == "UNMAPPED_REVIEW":
            league = e.get("league") or {}
            unmapped[(league.get("name"), league.get("slug"))] += 1

    # Scenario grid gives cost sensitivity instead of pretending one shortlist rate is truth.
    scenario_defs = {
        "LEAN_WARM": dict(shortlist_rate=0.15, binary_cap=4, final_cap=4, user_selected=0, cold=False),
        "BASE_WARM": dict(shortlist_rate=0.25, binary_cap=5, final_cap=5, user_selected=0, cold=False),
        "USER_STRESS_WARM": dict(shortlist_rate=0.25, binary_cap=5, final_cap=5, user_selected=3, cold=False),
        "STRESS_WARM": dict(shortlist_rate=0.40, binary_cap=8, final_cap=5, user_selected=0, cold=False),
        "COLD_START": dict(shortlist_rate=0.25, binary_cap=5, final_cap=5, user_selected=0, cold=True),
    }

    daily = {}
    for day in sorted(set(day_all) | set(day_eligible)):
        n = day_eligible.get(day, 0)
        daily[day] = {
            "wh_all_events": day_all.get(day, 0),
            "eligible_mapped_events": n,
            "scenarios": {},
        }
        for name, cfg in scenario_defs.items():
            s = scenario_for_day(n, **cfg)
            s["acceptance"] = acceptance(s)
            daily[day]["scenarios"][name] = s

    # Aggregate 30-day projections from actual returned future fixture distribution.
    projections = {}
    for name in scenario_defs:
        sums = Counter()
        passes = 0
        days = 0
        peak = Counter()
        for d in daily.values():
            s = d["scenarios"][name]
            days += 1
            passes += int(s["acceptance"]["pass"])
            for k in ("odds_api_io_requests", "highlightly_requests", "the_odds_api_credits"):
                sums[k] += s[k]
                peak[k] = max(peak[k], s[k])
        projections[name] = {
            "days_with_events_in_horizon": days,
            "passing_days": passes,
            "total_30d": dict(sums),
            "peak_day": dict(peak),
            "the_odds_api_monthly_reserve_pct": round(
                max(0.0, 100 * (LIMITS["the_odds_api_monthly_credits"] - sums["the_odds_api_credits"]) /
                    LIMITS["the_odds_api_monthly_credits"]), 1
            ),
        }

    report = {
        "generated_at": now.isoformat(),
        "horizon_end": horizon.isoformat(),
        "mode": "FREE_ONLY_SIMULATION_NO_AI_NO_PAID_CALLS",
        "limits": LIMITS,
        "connections": {
            "odds_api_io": "READY",
            "highlightly": "READY" if not h_error else "PROBE_FAILED",
            "the_odds_api": "READY" if not toa_error else "PROBE_FAILED",
        },
        "quota_headers": {
            "highlightly": {
                "limit": h_headers.get("x-ratelimit-requests-limit"),
                "remaining": h_headers.get("x-ratelimit-requests-remaining"),
                "probe_error": h_error,
            },
            "the_odds_api": {
                "used": toa_headers.get("x-requests-used"),
                "remaining": toa_headers.get("x-requests-remaining"),
                "last": toa_headers.get("x-requests-last"),
                "probe_error": toa_error,
            },
            "odds_api_io": {
                "headers": {k: v for k, v in oddsio_headers.items() if "rate" in k or "limit" in k or "remaining" in k},
            },
        },
        "discovery": {
            "returned_total": len(events),
            "within_30d": sum(day_all.values()),
            "eligible_mapped_30d": sum(day_eligible.values()),
            "classification_counts": dict(classes),
            "unmapped_review_top20": [
                {"league": k[0], "slug": k[1], "events": v}
                for k, v in unmapped.most_common(20)
            ],
        },
        "daily": daily,
        "projections": projections,
        "notes": [
            "No AI call is made by this audit.",
            "No paid API operation is intentionally invoked.",
            "Odds-API.io discovery is filtered to William Hill at source.",
            "Mapped universe is conservative; UNMAPPED_REVIEW events must be reconciled before final freeze.",
            "Warm-state sustainability is the production target; cold-start is reported separately.",
            "The Odds API credits model assumes two binary market credits (BTTS + totals) per enriched fixture.",
        ],
    }

    OUT_FILE.write_text(json.dumps(report, indent=2, ensure_ascii=False))

    print("ELEVENVECTOR FREE-TIER BUDGET SIMULATION")
    print("=" * 48)
    print("William Hill events returned:", len(events))
    print("30-day WH events:", sum(day_all.values()))
    print("30-day mapped eligible events:", sum(day_eligible.values()))
    print("Unmapped review events:", classes.get("UNMAPPED_REVIEW", 0))
    print()
    print("PROJECTIONS")
    for name, p in projections.items():
        t = p["total_30d"]
        print(
            f"{name:18} | H={t.get('highlightly_requests',0):4} "
            f"| OIO={t.get('odds_api_io_requests',0):4} "
            f"| TOA={t.get('the_odds_api_credits',0):4} "
            f"| TOA reserve={p['the_odds_api_monthly_reserve_pct']:5.1f}%"
        )
    print()
    print("Quota probes:")
    print(" Highlightly remaining:", report["quota_headers"]["highlightly"]["remaining"])
    print(" The Odds API remaining:", report["quota_headers"]["the_odds_api"]["remaining"])
    print()
    print("Report:", OUT_FILE)


if __name__ == "__main__":
    main()
