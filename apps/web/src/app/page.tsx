import type { Metadata } from "next";

import { FixtureIntelligenceCard } from "@/components/fixture-intelligence-card";
import { TodayControls } from "@/components/today-controls";
import { EmptyState } from "@/components/ui";
import { getChampionStatus, getDailyFixtures, getNextFixtureDate, getProductCoverage, getTopSelections } from "@/lib/db";
import { filterFixtures, one, productMode, unique } from "@/lib/filters";
import { displayDateRange, displayTimestamp, formatCoveragePercent, isoDateInLondon } from "@/lib/format";
import { boardQuery, boardView, fixtureUniverse } from "@/lib/product";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Today" };

function validDate(value: string | undefined): string | null {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const parsed = new Date(`${value}T12:00:00Z`);
  return Number.isNaN(parsed.valueOf()) || parsed.toISOString().slice(0, 10) !== value ? null : value;
}

type Search = Promise<Record<string, string | string[] | undefined>>;

export default async function TodayPage({ searchParams }: { searchParams: Search }) {
  const params = await searchParams;
  const parsedMode = productMode(one(params.mode));
  const mode = parsedMode === "SHADOW" ? "SHADOW" : "PRODUCTION";
  const requestedDate = validDate(one(params.date));
  const nextDate = requestedDate ? null : await getNextFixtureDate();
  const selectedDate = requestedDate ?? nextDate?.data ?? isoDateInLondon();
  const view = boardView(one(params.view));
  const [fixtures, champion, opportunities, coverage] = await Promise.all([
    getDailyFixtures(selectedDate, mode, one(params.horizon) === "1"),
    getChampionStatus(),
    getTopSelections(mode, selectedDate, one(params.horizon) === "1"),
    getProductCoverage(),
  ]);
  const filters = {
    competition: one(params.competition),
    wh: one(params.wh),
    decision: one(params.decision),
    prediction: one(params.prediction),
    market: one(params.market),
  };
  const filtered = filterFixtures(fixtures.data, filters);
  const visible = fixtureUniverse(filtered, view, opportunities.data);
  const rankedByFixture = new Map<string, typeof opportunities.data>();
  for (const item of opportunities.data) rankedByFixture.set(item.fixtureId, [...(rankedByFixture.get(item.fixtureId) ?? []), item]);
  const query = boardQuery(params);
  query.set("date", selectedDate);
  if (mode === "SHADOW") query.set("mode", "SHADOW"); else query.delete("mode");
  if (view === "opportunities") query.set("view", "opportunities"); else query.delete("view");
  const competitions = unique(fixtures.data.map((fixture) => fixture.competition));
  const forecastCount = fixtures.data.filter((fixture) => fixture.predictionStage).length;
  const whCount = fixtures.data.filter((fixture) => fixture.marketAvailable).length;
  const decisionReadyOpportunity = opportunities.data.some((item) => item.state === "WATCH" || item.state === "CANDIDATE" || item.state === "ACTIONABLE");

  return <div className="decision-board">
    <TodayControls selectedDate={selectedDate} mode={mode} view={view} competitions={competitions} query={query} filters={filters} />
    {mode === "SHADOW" ? <div className="shadow-notice"><strong>Shadow intelligence</strong><span>Unvalidated</span></div> : champion.data.availability === "NO_CHAMPION" ? <div className="production-notice"><strong>No production model is approved yet.</strong><span>{whCount ? `${whCount} fixtures have persisted market prices.` : "No persisted market prices for this view."}</span></div> : null}
    <a href={`/?date=${selectedDate}&mode=${mode}&horizon=1`}>All governed fixtures · 8-day horizon</a>
    <div className="board-summary" aria-label="Today summary">
      <span>{fixtures.data.length} matches</span><i>·</i><span>{forecastCount} analysed</span><i>·</i><span>{whCount} market-priced</span><i>·</i><span>{opportunities.data.length} {mode.toLowerCase()} opportunities</span><i>·</i><span>£0.00</span>
    </div>
    <section className="horizon-summary" aria-label="Current horizon coverage">
      <div className="horizon-summary-heading"><strong>Current governed horizon</strong><span>{displayDateRange(coverage.data.horizonStart, coverage.data.horizonEnd)} · persisted evidence only</span></div>
      <div className="horizon-coverage-grid">{Object.values(coverage.data.dimensions).slice(0, 4).map((item) => <div key={item.label}><span>{item.label}</span><strong>{item.covered ?? "—"} / {item.denominator ?? "—"}</strong><small>{formatCoveragePercent(item.percentage)}</small></div>)}</div>
      <div className="horizon-summary-meta"><span>Latest persisted refresh: {displayTimestamp(coverage.data.freshness.latestRefreshAt)}</span><span>Next scheduled opportunity: {displayTimestamp(coverage.data.scheduler.nextOpportunityAt)} UTC</span></div>
    </section>
    {visible.length ? <section className="fixture-board" aria-label={view === "opportunities" ? "Opportunities" : "All matches"}>
      <div className="fixture-board-heading"><div><h1>{view === "opportunities" ? "Opportunities" : "Today’s matches"}</h1>{view === "opportunities" ? <p>{decisionReadyOpportunity ? "Persisted policy ranking; decision state remains authoritative." : "No decision-ready matches · Persisted Shadow rankings shown as observational disagreements."}</p> : null}</div><span>{visible.length} shown</span></div>
      <div className="fixture-card-list">{visible.map((fixture) => { const ranks = rankedByFixture.get(fixture.id) ?? []; return <FixtureIntelligenceCard fixture={fixture} mode={mode} query={query} ranked={view === "opportunities" ? ranks[0] : undefined} alternates={view === "opportunities" ? ranks.slice(1) : undefined} key={fixture.id} />; })}</div>
    </section> : fixtures.data.length ? <div className="compact-board-empty"><strong>{view === "opportunities" ? "No matches pass the current opportunity policy." : "No matches match these filters."}</strong><span>{view === "opportunities" && mode === "PRODUCTION" ? "Production remains empty until a model is independently approved." : "Adjust the current Today controls to widen the fixture universe."}</span></div> : <EmptyState title="No canonical fixtures are loaded for this date." body={fixtures.databaseState === "CONNECTED" ? "Use the date controls to inspect another persisted fixture day." : fixtures.message ?? "Persisted fixture state is unavailable."} databaseState={fixtures.databaseState} />}
  </div>;
}
