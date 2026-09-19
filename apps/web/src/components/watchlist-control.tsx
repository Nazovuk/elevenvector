import { removeFixtureFromWatchlist, saveFixtureForReview } from "@/app/watchlist/actions";

export function WatchlistControl({ fixtureId, saved }: { fixtureId: string; saved: boolean }) {
  return <div className="watchlist-control" aria-label="Watchlist state">
    {saved ? <span aria-live="polite">Saved</span> : <span>Review later</span>}
    <form action={saved ? removeFixtureFromWatchlist : saveFixtureForReview}>
      <input type="hidden" name="fixtureId" value={fixtureId} />
      <button type="submit">{saved ? "Remove" : "Save"}</button>
    </form>
  </div>;
}
