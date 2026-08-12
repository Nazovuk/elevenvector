import type { Metadata } from "next";

import { Badge } from "@/components/badge";
import { EmptyState, PageHeader } from "@/components/ui";
import { humanize } from "@/lib/format";
import { getCostSummary } from "@/lib/db";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Cost / Quota" };

export default async function CostPage() {
  const result = await getCostSummary();
  return <><PageHeader eyebrow="Preflight economics" title="Cost / Quota" description="Provider-neutral M9 planning state. Unknown quota remains unknown; no missing value is converted to zero." /><div className="cost-banner"><div><strong>Automatic paid operations: BLOCKED</strong><br/><span>Active acquisition policy is FREE_ONLY. This interface has no provider execution route.</span></div><Badge value="BLOCKED" /></div>{result.data.length ? <div className="cost-grid">{result.data.map((cost) => <article className="cost-card" key={cost.provider}><header><h2>{humanize(cost.provider)}</h2><Badge value={cost.status} /></header><dl className="definition-list"><div className="definition-row"><dt>Used today</dt><dd className="numeric">{cost.usedToday}</dd></div><div className="definition-row"><dt>Planned</dt><dd className="numeric">{cost.estimatedPlanned}</dd></div><div className="definition-row"><dt>Known remaining</dt><dd className="numeric">{cost.knownRemaining ?? "Unknown"}</dd></div><div className="definition-row"><dt>Reserve</dt><dd className="numeric">{cost.reserve}</dd></div><div className="definition-row"><dt>Cache hits</dt><dd className="numeric">{cost.cacheHits}</dd></div><div className="definition-row"><dt>Real requests</dt><dd className="numeric">{cost.realRequests}</dd></div><div className="definition-row"><dt>Blocked</dt><dd className="numeric">{cost.blockedRequests}</dd></div><div className="definition-row"><dt>Monetary cost</dt><dd className="numeric">£{cost.monetaryCostGbp.toFixed(2)}</dd></div></dl></article>)}</div> : <EmptyState title="No daily cost plan is persisted." body={result.databaseState === "CONNECTED" ? "The database is connected and the planner ledger is empty. No quota or monetary use is inferred from missing summaries." : result.message ?? "Cost planning state is unavailable."} databaseState={result.databaseState} />}</>;
}
