import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { FilterBar } from "@/components/filters";
import { EmptyState, PageHeader, Section } from "@/components/ui";
import { getLatestMarkets } from "@/lib/db";
import { displayTime, displayTimestamp, formatPercent, humanize } from "@/lib/format";
import { filterMarkets, one, unique } from "@/lib/filters";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Markets" };

export default async function MarketsPage({ searchParams }: { searchParams: Promise<Record<string,string|string[]|undefined>> }) {
  const params = await searchParams;
  const filters = {date:one(params.date),competition:one(params.competition),market:one(params.market),freshness:one(params.freshness),wh:one(params.wh),conflict:one(params.conflict)};
  const result = await getLatestMarkets();
  const visible = filterMarkets(result.data, filters);
  return <>
    <PageHeader eyebrow="William Hill evidence" title="Markets" description="Latest immutable offered prices and de-vigged fair benchmarks. This is persisted evidence observability, not a bookmaker browser." />
    <FilterBar filters={[
      {name:"competition",label:"Competition",value:filters.competition,options:unique(result.data.map(i=>i.competition)).map(v=>[v,v])},
      {name:"market",label:"Market family",value:filters.market,options:unique(result.data.map(i=>i.market)).map(v=>[v,humanize(v)])},
      {name:"freshness",label:"Freshness",value:filters.freshness,options:[["FRESH","Fresh"],["AGING","Aging"],["STALE","Stale"],["UNKNOWN","Unknown"]]},
      {name:"wh",label:"WH state",value:filters.wh,options:[["WH_CONFIRMED","Confirmed"],["WH_ASSUMED","Assumed"],["WH_UNAVAILABLE","Unavailable"]]},
      {name:"conflict",label:"Conflict",value:filters.conflict,options:[["CONFLICTED","Conflicted"],["CLEAR","Clear"]]},
    ]}/>
    {visible.length ? <Section title="Latest snapshots" meta={`${visible.length} shown · ${result.data.length} markets`}><div className="table-scroll"><table className="data-table"><thead><tr><th>Fixture</th><th>Market</th><th>Offered odds</th><th>Raw implied</th><th>WH fair</th><th>Overround</th><th>Freshness</th><th>Provider</th></tr></thead><tbody>{visible.map((market) => <tr key={market.id}><td><Link href={`/matches/${market.fixtureId}`}><strong>{market.fixtureLabel}</strong><br/><span>{market.competition} · <span className="numeric">{displayTime(market.kickoffAt)}</span></span></Link></td><td>{humanize(market.market)}<br/><Badge value={market.qualityState}/></td><td className="numeric">{Object.entries(market.odds).map(([outcome, odds]) => `${outcome} ${Number(odds).toFixed(2)}`).join(" · ") || "Incomplete"}</td><td className="numeric">{market.rawImpliedProbabilities ? Object.entries(market.rawImpliedProbabilities).map(([outcome,value])=>`${outcome} ${formatPercent(Number(value))}`).join(" · ") : "Incomplete"}</td><td className="numeric">{market.fairProbabilities ? Object.entries(market.fairProbabilities).map(([outcome,value])=>`${outcome} ${formatPercent(Number(value))}`).join(" · ") : "Incomplete"}</td><td className="numeric">{formatPercent(market.overround)}</td><td><Badge value={market.freshnessState}/><br/><span>{displayTimestamp(market.observedAt)}</span></td><td>{humanize(market.sourceProvider)}<br/><Badge value={market.evidenceState}/></td></tr>)}</tbody></table></div></Section> : <EmptyState title={result.data.length ? "No market snapshots match these filters." : "No William Hill market snapshots are loaded."} body={result.databaseState === "CONNECTED" ? result.data.length ? "Reset filters to return to the complete persisted market view." : "Missing odds are not inferred as bookmaker unavailability, and this page never requests fresh prices." : result.message ?? "Market state is unavailable."} databaseState={result.databaseState}/>}</>;
}
