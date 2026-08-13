import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { FilterBar } from "@/components/filters";
import { EmptyState, PageHeader, ProductModeControl, Section } from "@/components/ui";
import { getLatestMarketComparisons, getLatestMarkets } from "@/lib/db";
import { displayTime, displayTimestamp, formatDecimal, formatEdgePp, formatEv, formatPercent, humanize } from "@/lib/format";
import { filterMarkets, one, productMode, unique } from "@/lib/filters";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Markets" };

export default async function MarketsPage({ searchParams }: { searchParams: Promise<Record<string,string|string[]|undefined>> }) {
  const params = await searchParams;
  const mode = productMode(one(params.mode));
  const filters = {date:one(params.date),competition:one(params.competition),market:one(params.market),freshness:one(params.freshness),wh:one(params.wh),conflict:one(params.conflict)};
  const [result, comparisonResult] = await Promise.all([getLatestMarkets(), getLatestMarketComparisons(mode)]);
  const visible = filterMarkets(result.data, filters);
  const comparisons = new Map<string, typeof comparisonResult.data>();
  for (const item of comparisonResult.data) {
    const key = `${item.fixtureId}:${item.market}`;
    comparisons.set(key, [...(comparisons.get(key) ?? []), item]);
  }
  return <>
    <PageHeader eyebrow="William Hill evidence" title="Markets" description={mode === "SHADOW" ? "Persisted William Hill prices beside raw shadow probabilities, edge and EV. Observational only." : "Latest immutable offered prices and de-vigged fair benchmarks. Production comparisons remain unavailable without a champion."} actions={<ProductModeControl mode={mode}/>} />
    <FilterBar preserve={{mode:mode === "SHADOW" ? mode : undefined}} filters={[
      {name:"competition",label:"Competition",value:filters.competition,options:unique(result.data.map(i=>i.competition)).map(v=>[v,v])},
      {name:"market",label:"Market family",value:filters.market,options:unique(result.data.map(i=>i.market)).map(v=>[v,humanize(v)])},
      {name:"freshness",label:"Freshness",value:filters.freshness,options:[["FRESH","Fresh"],["AGING","Aging"],["STALE","Stale"],["UNKNOWN","Unknown"]]},
      {name:"wh",label:"WH state",value:filters.wh,options:[["WH_CONFIRMED","Confirmed"],["WH_ASSUMED","Assumed"],["WH_UNAVAILABLE","Unavailable"]]},
      {name:"conflict",label:"Conflict",value:filters.conflict,options:[["CONFLICTED","Conflicted"],["CLEAR","Clear"]]},
    ]}/>
    {visible.length ? <Section title="Latest snapshots" meta={`${visible.length} shown · ${result.data.length} markets`}><div className="table-scroll"><table className="data-table"><thead><tr><th>Fixture</th><th>Market</th><th>Offered odds</th><th>{mode === "SHADOW" ? "Shadow model" : "Model"}</th><th>WH fair</th><th>Edge / EV</th><th>Freshness</th><th>Provider</th></tr></thead><tbody>{visible.map((market) => { const values=comparisons.get(`${market.fixtureId}:${market.market}`)??[]; return <tr key={market.id}><td><Link href={`/matches/${market.fixtureId}?mode=${mode}`}><strong>{market.fixtureLabel}</strong><br/><span>{market.competition} · <span className="numeric">{displayTime(market.kickoffAt)}</span></span></Link></td><td>{humanize(market.market)}<br/><Badge value={market.qualityState}/></td><td className="numeric">{Object.entries(market.odds).map(([outcome, odds]) => `${outcome} ${Number(odds).toFixed(2)}`).join(" · ") || "Incomplete"}</td><td className="numeric">{values.length?values.map(value=><div key={value.id}>{humanize(value.outcome)} {formatPercent(value.modelProbability)}</div>):"Unavailable"}</td><td className="numeric">{values.length?values.map(value=><div key={value.id}>{humanize(value.outcome)} {formatPercent(value.marketProbability)}</div>):market.fairProbabilities?Object.entries(market.fairProbabilities).map(([outcome,value])=><div key={outcome}>{humanize(outcome)} {formatPercent(Number(value))}</div>):"Incomplete"}</td><td className="numeric">{values.length?values.map(value=><div key={value.id}>{humanize(value.outcome)} {formatDecimal(value.offeredOdds)} · {formatEdgePp(value.edgePp)} · EV {formatEv(value.expectedValue)}</div>):"No comparison"}</td><td><Badge value={market.freshnessState}/><br/><span>{displayTimestamp(market.observedAt)}</span></td><td>{humanize(market.sourceProvider)}<br/><Badge value={market.evidenceState}/></td></tr>})}</tbody></table></div></Section> : <EmptyState title={result.data.length ? "No market snapshots match these filters." : "No William Hill market snapshots are loaded."} body={result.databaseState === "CONNECTED" ? result.data.length ? "Reset filters to return to the complete persisted market view." : "Missing odds are not inferred as bookmaker unavailability, and this page never requests fresh prices." : result.message ?? "Market state is unavailable."} databaseState={result.databaseState}/>}</>;
}
