import type { Route } from "next";
import Link from "next/link";

import { displayDate, isoDateInLondon, shiftIsoDate } from "@/lib/format";
import type { ProductMode } from "@/lib/filters";
import type { BoardView } from "@/lib/product";

function hrefWith(base: URLSearchParams, updates: Record<string, string | null>): Route {
  const query = new URLSearchParams(base);
  for (const [key, value] of Object.entries(updates)) value ? query.set(key, value) : query.delete(key);
  return `/?${query.toString()}` as Route;
}

export function TodayControls({
  selectedDate,
  mode,
  view,
  competitions,
  query,
  filters,
}: {
  selectedDate: string;
  mode: ProductMode;
  view: BoardView;
  competitions: string[];
  query: URLSearchParams;
  filters: Record<string, string | undefined>;
}) {
  const preserved = Object.fromEntries(query.entries());
  return <header className="decision-board-header">
    <div className="date-control" aria-label="Fixture date">
      <Link href={hrefWith(query, { date: shiftIsoDate(selectedDate, -1) })} aria-label="Previous day">←</Link>
      <div><span>Fixtures</span><strong>{displayDate(selectedDate)}</strong></div>
      {selectedDate !== isoDateInLondon() ? <Link href={hrefWith(query, { date: isoDateInLondon() })}>Today</Link> : null}
      <Link href={hrefWith(query, { date: shiftIsoDate(selectedDate, 1) })} aria-label="Next day">→</Link>
    </div>
    <nav className="segmented-control" aria-label="Product mode">
      <Link href={hrefWith(query, { mode: null })} aria-current={mode === "PRODUCTION" ? "page" : undefined}>Production</Link>
      <Link href={hrefWith(query, { mode: "SHADOW" })} aria-current={mode === "SHADOW" ? "page" : undefined}>Shadow</Link>
    </nav>
    <nav className="segmented-control" aria-label="Today view">
      <Link href={hrefWith(query, { view: null })} aria-current={view === "all" ? "page" : undefined}>All matches</Link>
      <Link href={hrefWith(query, { view: "opportunities" })} aria-current={view === "opportunities" ? "page" : undefined}>Opportunities</Link>
    </nav>
    <form className="competition-control" method="get">
      {Object.entries(preserved).filter(([name]) => name !== "competition").map(([name, value]) => <input key={name} type="hidden" name={name} value={value} />)}
      <label><span>Competition</span><select name="competition" defaultValue={filters.competition ?? ""}><option value="">All competitions</option>{competitions.map((competition) => <option key={competition}>{competition}</option>)}</select></label>
      <button type="submit">Apply</button>
    </form>
    <details className="advanced-filters">
      <summary>More filters</summary>
      <form method="get">
        {Object.entries(preserved).filter(([name]) => !["wh", "decision", "prediction", "market"].includes(name)).map(([name, value]) => <input key={name} type="hidden" name={name} value={value} />)}
        <label>William Hill<select name="wh" defaultValue={filters.wh ?? ""}><option value="">Any</option><option value="WH_CONFIRMED">Available</option><option value="WH_UNAVAILABLE">Unavailable</option></select></label>
        <label>Decision<select name="decision" defaultValue={filters.decision ?? ""}><option value="">Any</option><option value="PASS">Pass</option><option value="WATCH">Watch</option><option value="CANDIDATE">Candidate</option></select></label>
        <label>Forecast<select name="prediction" defaultValue={filters.prediction ?? ""}><option value="">Any</option><option value="AVAILABLE">Available</option><option value="MISSING">Missing</option></select></label>
        <label>Market<select name="market" defaultValue={filters.market ?? ""}><option value="">Any</option><option value="AVAILABLE">Available</option><option value="MISSING">Missing</option></select></label>
        <button type="submit">Apply filters</button>
        <Link href={hrefWith(query, { wh: null, decision: null, prediction: null, market: null })}>Clear</Link>
      </form>
    </details>
  </header>;
}
