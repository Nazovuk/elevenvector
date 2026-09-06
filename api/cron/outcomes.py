"""Canonical bounded football scheduler entrypoint."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "src"))

from elevenvector_quantitative.football_http import handler as SchedulerHandler  # noqa: E402


class handler(SchedulerHandler):
    """Expose the shared HTTP handler to Vercel's source-level entrypoint detector."""
