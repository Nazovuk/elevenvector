from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "apps" / "web" / "src"


def test_web_is_read_only_and_has_no_provider_or_http_dependency() -> None:
    source = "\n".join(path.read_text(encoding="utf-8") for path in WEB.rglob("*.ts*"))
    forbidden = (
        "elevenvector_quantitative.acquisition",
        "HighlightlyAdapter",
        "OddsApiIoAdapter",
        "TheOddsApiAdapter",
        'fetch("https://soccer.highlightly.net',
        'fetch("https://api.odds-api.io',
        'fetch("https://api.the-odds-api.com',
    )
    assert all(marker not in source for marker in forbidden)
    assert not list((WEB / "app").rglob("route.ts"))


def test_db_adapter_enforces_read_only_transactions() -> None:
    source = (WEB / "lib" / "db.ts").read_text(encoding="utf-8")
    assert "BEGIN READ ONLY" in source
    assert "INSERT INTO" not in source.upper()
    assert "UPDATE " not in source.upper()
    assert "DELETE FROM" not in source.upper()
