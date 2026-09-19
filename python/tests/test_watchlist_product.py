"""M13.98 watchlist boundary and product-contract qualification."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "apps/web/src"


def read(path: str) -> str:
    return (WEB / path).read_text(encoding="utf-8")


def test_watchlist_owner_is_derived_server_side_and_fixture_is_validated() -> None:
    actions = read("app/watchlist/actions.ts")
    boundary = read("lib/watchlist.ts")
    page = read("app/watchlist/page.tsx")
    detail = read("components/watchlist-control.tsx")
    assert actions.count("await requireOwner()") == 2
    assert 'canonicalFixtureId(formData.get("fixtureId"))' in actions
    assert "ownerId" not in page
    assert 'name="ownerId"' not in page + detail
    assert 'formData.get("ownerId")' not in actions
    assert "UUID_PATTERN" in boundary
    assert "getOwnerWatchlist" in page
    assert "requireOwner()" in boundary


def test_watchlist_read_model_is_owner_scoped_bounded_and_joined() -> None:
    source = read("lib/db.ts")
    block = source.split("export async function getWatchlist(ownerId", 1)[1].split(
        "function mapFixture", 1
    )[0]
    assert "WATCHLIST_LIST_LIMIT = 50" in source
    assert "WHERE watch.owner_id = $1::uuid" in block
    assert "ORDER BY watch.created_at DESC, watch.fixture_id DESC" in block
    assert "LIMIT $2" in block
    assert "SELECT *" not in block.upper()
    assert block.count("LEFT JOIN LATERAL") == 4
    assert "fixture_current_results" in block
    assert "prediction_snapshots" in block
    assert "fixture_feature_readiness" in block
    assert "decision_snapshots" in block


def test_watchlist_copy_preserves_review_only_semantics_and_empty_state() -> None:
    page = read("app/watchlist/page.tsx")
    control = read("components/watchlist-control.tsx")
    combined = page + control
    assert "Nothing saved yet" in page
    assert "Save a fixture to review it later." in page
    assert all(
        value in combined for value in ("Watchlist", "Save", "Saved", "Remove", "Review later")
    )
    for prohibited in ("Recommended", "Pick", "Best", "Opportunity"):
        assert prohibited not in combined


def test_watchlist_is_personal_without_global_auth_wall() -> None:
    route = read("app/watchlist/page.tsx")
    layout = read("app/layout.tsx")
    navigation = read("components/shell-navigation.tsx")
    detail = read("components/match-intelligence.tsx")
    assert "OwnerAuthorizationError" in route
    assert "Owner sign-in required" in route
    assert 'title="Watchlist"' in route
    assert '["Watchlist", "/watchlist"]' in navigation
    assert "requireOwner" not in layout
    assert "getOptionalWatchlistFixtureState" in detail


def test_watchlist_mutations_are_exact_and_do_not_touch_evidence() -> None:
    source = read("lib/db.ts")
    save = source.split("export async function saveWatchlistFixture", 1)[1].split(
        "export async function removeWatchlistFixture", 1
    )[0]
    remove = source.split("export async function removeWatchlistFixture", 1)[1].split(
        "export async function getWatchlist", 1
    )[0]
    assert "ON CONFLICT (owner_id, fixture_id) DO NOTHING" in save
    assert "SELECT id FROM fixtures" in save
    assert "DELETE FROM personal_watchlist" in remove
    lowered = (save + remove).lower()
    for table in ("fixtures", "prediction_snapshots", "decision_snapshots", "fixture_results"):
        assert f"update {table}" not in lowered
        assert f"delete from {table}" not in lowered
