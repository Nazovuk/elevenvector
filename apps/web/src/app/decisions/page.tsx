import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { FilterBar } from "@/components/filters";
import { EmptyState, PageHeader, ProductModeControl, Section } from "@/components/ui";
import { getChampionStatus, getDecisions } from "@/lib/db";
import { displayTimestamp, formatEdgePp, formatEv, formatQuality, humanize, reasonLabel } from "@/lib/format";
import { filterDecisions, one, productMode, unique } from "@/lib/filters";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Decisions" };

const groups = ["ACTIONABLE", "CANDIDATE", "WATCH", "PASS", "WITHDRAWN", "EXPIRED"] as const;

export default async function DecisionsPage({ searchParams }: { searchParams: Promise<Record<string,string|string[]|undefined>> }) {
  const params = await searchParams;
  const mode = productMode(one(params.mode));
  const filters = {mode,state:one(params.state),date:one(params.date),market:one(params.market),competition:one(params.competition)};
  const [result, champion] = await Promise.all([getDecisions(), getChampionStatus()]);
  const visible = filterDecisions(result.data, filters);
  const actionable = visible.filter((item) => item.state === "ACTIONABLE" && item.primary).length;
  const noChampion = mode === "PRODUCTION" && champion.data.availability === "NO_CHAMPION";
  return <>
    <PageHeader eyebrow="Decision audit" title="Decisions" description={mode === "SHADOW" ? "Immutable observational WATCH, CANDIDATE and PASS states. Shadow is never styled as production actionability." : "Immutable production decision evidence. No shadow state is substituted."} actions={<ProductModeControl mode={mode}/>} />
    <FilterBar preserve={{mode:mode === "SHADOW" ? mode : undefined}} filters={[
      {name:"state",label:"State",value:filters.state,options:[["ACTIONABLE","Actionable"],["CANDIDATE","Candidate"],["WATCH","Watch"],["PASS","Pass"],["WITHDRAWN","Withdrawn"],["EXPIRED","Expired"]]},
      {name:"competition",label:"Competition",value:filters.competition,options:unique(result.data.map(i=>i.competition)).map(v=>[v,v])},
      {name:"market",label:"Market",value:filters.market,options:unique(result.data.map(i=>i.market)).map(v=>[v,humanize(v)])},
    ]}/>
    <div className="cost-banner"><div><strong>{actionable ? `${actionable} ${mode.toLowerCase()} primary selection${actionable === 1 ? "" : "s"}` : `No ${mode.toLowerCase()} actionable selections`}</strong><br/><span>{noChampion ? "No production champion is currently promoted." : "The ledger shows only decisions that satisfy the selected persisted mode and filters."}</span></div><Badge value={mode}/></div>
    {visible.length ? <div className="stack">{groups.map((group) => { const items = visible.filter((item) => group === "PASS" ? item.state.startsWith("PASS") : item.state === group); return <div key={group}><div className="group-heading"><h2>{humanize(group)}</h2><span>{items.length}</span></div>{items.length ? <Section title={`${humanize(group)} · ${humanize(mode)}`}><div className="table-scroll"><table className="data-table"><thead><tr><th>Fixture</th><th>Market</th><th>State</th><th>Quality</th><th>Value</th><th>Reason</th><th>Time</th></tr></thead><tbody>{items.map((item) => <tr key={item.id}><td><Link href={`/matches/${item.fixtureId}?mode=${mode}`}><strong>{item.fixtureLabel}</strong><br/><span>{item.competition}</span></Link></td><td>{humanize(item.market)} · {humanize(item.outcome)}<br/><span>{item.primary ? `Primary #${item.rank}` : "Secondary"}</span></td><td><Badge value={item.state}/><br/><span>{item.robustnessTier}{item.nearTie ? " · near tie" : ""}</span></td><td>{formatQuality(item.feq,"FEQ")}<br/>{formatQuality(item.baq,"BAQ")}</td><td className="numeric">{formatEdgePp(item.edge === null ? null : item.edge*100)}<br/>EV {formatEv(item.expectedValue)}</td><td>{reasonLabel(item.reasonCodes[0] ?? null)}<br/><span>{item.policyVersion}</span></td><td className="numeric">{displayTimestamp(item.decidedAt)}</td></tr>)}</tbody></table></div></Section> : <div className="panel panel-body"><span className="scope-label">No {humanize(group).toLowerCase()} records in this view</span></div>}</div>})}</div> : <EmptyState title="No decision snapshots match this view." body={result.databaseState === "CONNECTED" ? noChampion ? "The production ledger is abstaining because no champion is promoted. No fake selections are generated." : "Adjust the mode or filters. Persisted decision history is not deleted or hidden." : result.message ?? "Decision data is unavailable."} databaseState={result.databaseState}/>}</>;
}
