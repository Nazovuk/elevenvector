import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { FilterBar } from "@/components/filters";
import { EmptyState, PageHeader, Section } from "@/components/ui";
import { getChampionStatus, getTopSelections } from "@/lib/db";
import { formatEdgePp, formatEv, formatPercent, humanize, isoDateInLondon, reasonLabel } from "@/lib/format";
import { one, productMode } from "@/lib/filters";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Top" };

export default async function TopPage({ searchParams }: { searchParams: Promise<Record<string,string|string[]|undefined>> }) {
  const params = await searchParams;
  const mode = productMode(one(params.mode));
  const date = one(params.date) ?? isoDateInLondon();
  const [result, champion] = await Promise.all([getTopSelections(mode, date), getChampionStatus()]);
  const noProductionChampion = mode === "PRODUCTION" && champion.data.availability === "NO_CHAMPION";
  return <>
    <PageHeader eyebrow="Ranked opportunities" title="Top" description="Persisted primary selections only. Five is a maximum, never a quota; production, shadow and research remain explicitly separated." />
    <FilterBar preserve={{date}} filters={[{name:"mode",label:"Product mode",value:mode,options:[["PRODUCTION","Production"],["SHADOW","Shadow"],["RESEARCH","Research"]]}]}/>
    <div className="mode-banner"><Badge value={mode}/><div><strong>{humanize(mode)} opportunity view</strong><span>{mode === "PRODUCTION" ? "Only production-governed M9 selections are eligible." : "This evidence is non-production and cannot be presented as a live pick."}</span></div></div>
    {result.data.length ? <Section title={`${humanize(mode)} selections`} meta={`${result.data.length} of 5`}><div className="selection-list">{result.data.map((item)=><Link href={`/matches/${item.fixtureId}?mode=${mode}`} key={item.id}><span className="rank">#{item.rank}</span><div><strong>{item.fixtureLabel}</strong><small>{item.competition} · {humanize(item.market)} · {humanize(item.outcome)}</small></div><div><Badge value={item.robustnessTier}/><span>FEQ {item.feq === null ? "—" : Math.round(item.feq)} · BAQ {Math.round(item.baq)}</span></div><div className="selection-numbers"><strong>{formatPercent(item.modelProbability)}</strong><span>{formatEdgePp(item.edge === null ? null : item.edge*100)} · EV {formatEv(item.expectedValue)}</span></div></Link>)}</div></Section> : <EmptyState title={noProductionChampion ? "No production actionable selections" : `No ${mode.toLowerCase()} actionable selections`} body={noProductionChampion ? "No production champion is currently promoted. ElevenVector does not weaken policy gates or create picks to fill this view." : `No persisted ${mode.toLowerCase()} primary selection satisfies the requested date and mode.`} databaseState={result.databaseState}><div className="badge-row" style={{marginTop:16}}><Badge value={champion.data.availability}/><Badge value="TOP_MAX_5" label="Top ≤ 5"/></div></EmptyState>}
    {!result.data.length && !noProductionChampion ? <p className="subtle-note">{reasonLabel("NO_DECISION_SNAPSHOT")}</p> : null}
  </>;
}
