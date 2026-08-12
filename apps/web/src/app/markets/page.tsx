import type { Metadata } from "next";
import Link from "next/link";

import { Badge } from "@/components/badge";
import { EmptyState, PageHeader, Section } from "@/components/ui";
import { displayTime, displayTimestamp, formatPercent, humanize } from "@/lib/format";
import { getLatestMarkets } from "@/lib/db";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Markets" };

export default async function MarketsPage() {
  const result = await getLatestMarkets();
  return <><PageHeader eyebrow="William Hill evidence" title="Markets" description="Latest immutable market snapshots by fixture and market. This is evidence observability, not a bookmaker browser." />{result.data.length ? <Section title="Latest snapshots" meta={`${result.data.length} markets`}><table className="data-table"><thead><tr><th>Fixture</th><th>Market</th><th>Prices</th><th>Fair probability</th><th>Overround</th><th>Freshness</th><th>Provider</th></tr></thead><tbody>{result.data.map((market) => <tr key={market.id}><td><Link href={`/matches/${market.fixtureId}`}><strong>{market.fixtureLabel}</strong><br/><span className="numeric">{displayTime(market.kickoffAt)}</span></Link></td><td>{humanize(market.market)}<br/><Badge value={market.qualityState} /></td><td className="numeric">{Object.entries(market.odds).map(([outcome, odds]) => `${outcome} ${Number(odds).toFixed(2)}`).join(" · ") || "Incomplete"}</td><td className="numeric">{market.fairProbabilities ? Object.entries(market.fairProbabilities).map(([outcome, value]) => `${outcome} ${formatPercent(Number(value))}`).join(" · ") : "Incomplete"}</td><td className="numeric">{formatPercent(market.overround)}</td><td><Badge value={market.freshnessState} /><br/><span>{displayTimestamp(market.observedAt)}</span></td><td>{humanize(market.sourceProvider)}</td></tr>)}</tbody></table></Section> : <EmptyState title="No William Hill market snapshots are loaded." body={result.databaseState === "CONNECTED" ? "The M8 tables are available but empty. Missing odds are not inferred as bookmaker unavailability, and this page never requests fresh prices." : result.message ?? "Market state is unavailable."} databaseState={result.databaseState} />}</>;
}
