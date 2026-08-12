import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { EmptyState, FixtureRow, Metric, PageHeader, Section } from "@/components/ui";
import { displayDate, isoDateInLondon, shiftIsoDate } from "@/lib/format";
import { getDailyFixtures } from "@/lib/db";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Today" };

function validDate(value: string | undefined): string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return isoDateInLondon();
  const parsed = new Date(`${value}T12:00:00Z`);
  return Number.isNaN(parsed.valueOf()) || parsed.toISOString().slice(0, 10) !== value
    ? isoDateInLondon()
    : value;
}

export default async function TodayPage({ searchParams }: { searchParams: Promise<{ date?: string }> }) {
  const selectedDate = validDate((await searchParams).date);
  const fixtures = await getDailyFixtures(selectedDate);
  const predicted = fixtures.data.filter((item) => item.predictionStage).length;
  const markets = fixtures.data.filter((item) => item.whState === "WH_CONFIRMED").length;
  const active = fixtures.data.filter((item) => ["WATCH", "CANDIDATE", "ACTIONABLE"].includes(item.decisionState)).length;

  return <><PageHeader eyebrow="Daily universe" title={displayDate(selectedDate)} description="Canonical fixtures and downstream evidence, read directly from persisted ElevenVector state. No page render initiates provider acquisition." actions={<div className="date-nav" aria-label="Select fixture date"><Link href={`/?date=${shiftIsoDate(selectedDate,-1)}`} aria-label="Previous day">←</Link><Link href={`/?date=${isoDateInLondon()}`}><strong>Today</strong></Link><Link href={`/?date=${shiftIsoDate(selectedDate,1)}`} aria-label="Next day">→</Link></div>} /><div className="summary-grid"><Metric label="S0 universe" value={fixtures.data.length} detail="Canonical fixtures" /><Metric label="Predictions" value={predicted} detail="Persisted M7 snapshots" /><Metric label="WH confirmed" value={markets} detail="Fixture-level evidence" /><Metric label="Open states" value={active} detail="Watch / candidate" tone="quiet" /></div>{fixtures.data.length ? <Section title="Fixture universe" meta={`${fixtures.data.length} persisted`}><div>{fixtures.data.map((fixture) => <FixtureRow fixture={fixture} key={fixture.id} />)}</div></Section> : <EmptyState title="No canonical fixtures are currently loaded for this date." body={fixtures.databaseState === "CONNECTED" ? "The database is connected, but S0 contains no persisted fixtures for the selected Europe/London date. The interface will populate from local ingestion output without requesting a provider." : fixtures.message ?? "Persisted fixture state is unavailable."} databaseState={fixtures.databaseState}><div className="badge-row" style={{marginTop:16}}><Badge value="NO_CHAMPION" label="No production champion" /><Badge value="WH_ASSUMED" label="No market evidence loaded" /></div></EmptyState>}</>;
}
