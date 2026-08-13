import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { FilterBar } from "@/components/filters";
import { EmptyState, FixtureRow, Metric, PageHeader, ProductModeControl, Section } from "@/components/ui";
import { getChampionStatus, getCostSummary, getDailyFixtures, getNextFixtureDate, getTopSelections } from "@/lib/db";
import { displayDate, formatEdgePp, formatEv, humanize, isoDateInLondon, shiftIsoDate } from "@/lib/format";
import { filterFixtures, one, productMode, unique } from "@/lib/filters";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Today" };

function validDate(value: string | undefined): string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return isoDateInLondon();
  const parsed = new Date(`${value}T12:00:00Z`);
  return Number.isNaN(parsed.valueOf()) || parsed.toISOString().slice(0, 10) !== value
    ? isoDateInLondon()
    : value;
}

type Search = Promise<Record<string, string | string[] | undefined>>;

export default async function TodayPage({ searchParams }: { searchParams: Search }) {
  const params = await searchParams;
  const mode = productMode(one(params.mode));
  const requestedDate = one(params.date);
  const nextDate = requestedDate ? null : await getNextFixtureDate();
  const selectedDate = requestedDate ? validDate(requestedDate) : nextDate?.data ?? isoDateInLondon();
  const [fixtures, champion, costs, top] = await Promise.all([
    getDailyFixtures(selectedDate, mode),
    getChampionStatus(),
    getCostSummary(),
    getTopSelections(mode, selectedDate),
  ]);
  const filters = {
    competition: one(params.competition), wh: one(params.wh), decision: one(params.decision),
    prediction: one(params.prediction), market: one(params.market),
  };
  const visible = filterFixtures(fixtures.data, filters);
  const predicted = fixtures.data.filter((item) => item.predictionStage).length;
  const whConfirmed = fixtures.data.filter((item) => item.whState === "WH_CONFIRMED").length;
  const counts = fixtures.data.reduce<Record<string, number>>((memo, item) => {
    const key = item.decisionState.startsWith("PASS") ? "PASS" : item.decisionState;
    memo[key] = (memo[key] ?? 0) + 1;
    return memo;
  }, {});
  const monetaryCost = costs.data.reduce((sum, item) => sum + item.monetaryCostGbp, 0);
  const competitions = unique(fixtures.data.map((item) => item.competition));

  const modeQuery = mode === "SHADOW" ? "&mode=SHADOW" : "";
  return <>
    <PageHeader eyebrow="Daily intelligence" title={displayDate(selectedDate)} description={mode === "SHADOW" ? "Upcoming fixtures with real persisted shadow forecasts and William Hill comparisons. Shadow is not production validated." : "Production remains strictly empty until a model is promoted. No shadow probability is substituted."} actions={<div className="page-action-stack"><ProductModeControl mode={mode} preserve={{date:selectedDate}}/><div className="date-nav" aria-label="Select fixture date"><Link href={`/?date=${shiftIsoDate(selectedDate,-1)}${modeQuery}`} aria-label="Previous day">←</Link><Link href={`/?date=${isoDateInLondon()}${modeQuery}`}><strong>Today</strong></Link><Link href={`/?date=${shiftIsoDate(selectedDate,1)}${modeQuery}`} aria-label="Next day">→</Link></div></div>} />
    <div className="summary-grid summary-grid-six"><Metric label="Fixtures" value={fixtures.data.length} detail={`${competitions.length} competitions`} /><Metric label="Forecasts" value={predicted} detail={`${mode === "SHADOW" ? "Shadow" : "Production"} snapshots`} /><Metric label="WH confirmed" value={whConfirmed} detail="Persisted prices" /><Metric label="Watch / candidate" value={(counts.WATCH ?? 0) + (counts.CANDIDATE ?? 0)} detail={`${counts.PASS ?? 0} pass`} tone="quiet" /><Metric label="Top" value={top.data.length} detail="Maximum five" tone={top.data.length ? "good" : "quiet"} /><Metric label="External cost" value={`£${monetaryCost.toFixed(2)}`} detail="This view: £0.00" tone="good" /></div>
    <div className="no-champion-note"><div><Badge value={mode === "SHADOW" ? "NOT_PRODUCTION_VALIDATED" : champion.data.availability}/><strong>{mode === "SHADOW" ? "Shadow football intelligence" : champion.data.availability === "NO_CHAMPION" ? "Production model not promoted yet" : "Production champion available"}</strong><span>{mode === "SHADOW" ? "Raw, uncalibrated challenger forecasts for observation only." : champion.data.reason}</span></div><Badge value={mode} /></div>
    <FilterBar preserve={{date:selectedDate,mode:mode === "SHADOW" ? mode : undefined}} filters={[
      {name:"competition",label:"Competition",value:filters.competition,options:competitions.map((value)=>[value,value])},
      {name:"wh",label:"William Hill",value:filters.wh,options:[["WH_CONFIRMED","Confirmed"],["WH_ASSUMED","Assumed"],["WH_UNAVAILABLE","Unavailable"]]},
      {name:"decision",label:"Decision",value:filters.decision,options:[["NO_DECISION","No decision"],["WATCH","Watch"],["CANDIDATE","Candidate"],["ACTIONABLE","Actionable"],["PASS","Pass"]]},
      {name:"prediction",label:"Prediction",value:filters.prediction,options:[["AVAILABLE","Available"],["MISSING","Missing"]]},
      {name:"market",label:"Market",value:filters.market,options:[["AVAILABLE","Available"],["MISSING","Missing"]]},
    ]}/>
    {top.data.length ? <Section title={mode === "SHADOW" ? "Top shadow opportunities" : "Top production opportunities"} meta={`${top.data.length} of 5`}><div className="top-list">{top.data.map((item)=><Link href={`/matches/${item.fixtureId}?mode=${mode}`} key={item.id}><span className="rank">#{item.rank}</span><strong>{item.fixtureLabel}</strong><span>{humanize(item.market)} · {humanize(item.outcome)}</span><span className="numeric">{formatEdgePp(item.edge === null ? null : item.edge*100)} · EV {formatEv(item.expectedValue)}</span></Link>)}</div></Section> : <div className="compact-empty"><div><strong>No {mode.toLowerCase()} opportunities</strong><span>{mode === "PRODUCTION" ? "No production champion is promoted; this list stays empty." : "No persisted positive shadow model-market comparison is available for this date."}</span></div><Badge value={mode === "PRODUCTION" ? "NO_CHAMPION" : "NO_SHADOW_EDGE"}/></div>}
    {visible.length ? <Section title="Fixture universe" meta={`${visible.length} shown · ${fixtures.data.length} persisted`}><div>{visible.map((fixture) => <FixtureRow fixture={fixture} mode={mode} key={fixture.id} />)}</div></Section> : <EmptyState title={fixtures.data.length ? "No fixtures match these filters." : "No canonical fixtures are currently loaded for this date."} body={fixtures.databaseState === "CONNECTED" ? fixtures.data.length ? "Adjust filters to widen the view." : "Use the date controls to inspect the next persisted fixture day." : fixtures.message ?? "Persisted fixture state is unavailable."} databaseState={fixtures.databaseState} />}
  </>;
}
