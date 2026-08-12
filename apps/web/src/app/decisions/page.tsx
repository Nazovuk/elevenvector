import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { EmptyState, PageHeader, Section } from "@/components/ui";
import { displayTimestamp, humanize } from "@/lib/format";
import { getChampionStatus, getDecisions } from "@/lib/db";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Decisions" };

const groups = ["ACTIONABLE", "CANDIDATE", "WATCH", "PASS", "WITHDRAWN", "EXPIRED"] as const;

export default async function DecisionsPage() {
  const [result, champion] = await Promise.all([getDecisions(), getChampionStatus()]);
  const production = result.data.filter((item) => item.mode === "PRODUCTION");
  const nonProduction = result.data.filter((item) => item.mode !== "PRODUCTION");
  const actionable = production.filter((item) => item.state === "ACTIONABLE").length;
  const noChampion = champion.data.availability === "NO_CHAMPION";
  return <><PageHeader eyebrow="Decision ledger" title="Decisions" description="Immutable M9 decisions grouped by policy state. Production and research evidence remain visibly separated." /><div className="cost-banner"><div><strong>{actionable ? `${actionable} production actionable selection${actionable === 1 ? "" : "s"}` : "No production actionable selections"}</strong><br/><span>{noChampion ? "No production champion is currently promoted." : "No persisted decision currently satisfies the production actionability policy."}</span></div><Badge value={champion.data.availability} /></div>{result.data.length ? <div className="stack">{groups.map((group) => { const items = production.filter((item) => group === "PASS" ? item.state.startsWith("PASS") : item.state === group); return <div key={group}><div className="group-heading"><h2>{humanize(group)}</h2><span>{items.length}</span></div>{items.length ? <Section title={`${group} · Production`}><table className="data-table"><thead><tr><th>Fixture</th><th>Market</th><th>State</th><th>Evidence</th><th>Reason</th><th>Time</th></tr></thead><tbody>{items.map((item) => <tr key={item.id}><td><Link href={`/matches/${item.fixtureId}`}><strong>{item.fixtureLabel}</strong></Link></td><td>{humanize(item.market)} · {humanize(item.outcome)}</td><td><Badge value={item.state} /></td><td>{item.robustnessTier} · FEQ {item.feq === null ? "—" : Math.round(item.feq)} · BAQ {Math.round(item.baq)}</td><td>{humanize(item.reasonCodes[0] ?? "UNSPECIFIED")}</td><td className="numeric">{displayTimestamp(item.decidedAt)}</td></tr>)}</tbody></table></Section> : <div className="panel panel-body"><span className="scope-label">No {humanize(group).toLowerCase()} production records</span></div>}</div>})}{nonProduction.length ? <><div className="group-heading"><h2>Research / shadow</h2><span>{nonProduction.length}</span></div><Section title="Explicitly non-production"><table className="data-table"><tbody>{nonProduction.map((item) => <tr key={item.id}><td><Link href={`/matches/${item.fixtureId}`}><strong>{item.fixtureLabel}</strong></Link></td><td><Badge value={item.mode} /></td><td><Badge value={item.state} /></td><td>{humanize(item.reasonCodes[0] ?? "UNSPECIFIED")}</td></tr>)}</tbody></table></Section></> : null}</div> : <EmptyState title="No decision snapshots are persisted yet." body={result.databaseState === "CONNECTED" ? "The M9 ledger is available and empty. Production remains intentionally abstaining until a champion and compatible evidence exist." : result.message ?? "Decision data is unavailable."} databaseState={result.databaseState} />}</>;
}
