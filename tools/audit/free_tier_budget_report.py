#!/usr/bin/env python3

import json
from pathlib import Path

REPORT = Path('/tmp/elevenvector-audit/free-tier-budget-simulation.json')

if not REPORT.exists():
    raise SystemExit('Simulation report not found. Run free_tier_budget_simulation.py first.')

with REPORT.open() as f:
    d = json.load(f)

print('ELEVENVECTOR FREE-TIER DETAIL REPORT')
print('=' * 60)

print('\nPEAK-DAY USAGE')
for name, p in (d.get('projections') or {}).items():
    peak = p.get('peak_day') or {}
    print(
        f"{name:18} | "
        f"H={peak.get('highlightly_requests', 0):3} | "
        f"OIO={peak.get('odds_api_io_requests', 0):3} | "
        f"TOA={peak.get('the_odds_api_credits', 0):3} | "
        f"passing_days={p.get('passing_days', 0)}/{p.get('days_with_events_in_horizon', 0)}"
    )

print('\nTOP UNMAPPED REVIEW LEAGUES')
rows = ((d.get('discovery') or {}).get('unmapped_review_top20') or [])
if not rows:
    print('none')
else:
    for x in rows:
        print(f"{x.get('events', 0):3} | {x.get('league')} | {x.get('slug')}")

print('\nCONNECTION / QUOTA OBSERVABILITY')
for k, v in (d.get('connections') or {}).items():
    print(f'{k}: {v}')

qh = d.get('quota_headers') or {}
print('Highlightly:', qh.get('highlightly'))
print('The Odds API:', qh.get('the_odds_api'))
print('Odds-API.io:', qh.get('odds_api_io'))
