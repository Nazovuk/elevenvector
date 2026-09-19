import { Badge } from "@/components/badge";
import { PageHeader, Section } from "@/components/ui";
import { getChampionStatus, getProductCoverage, getSystemStatus } from "@/lib/db";
import { displayDateRange, displayTimestamp, formatCoveragePercent, reasonLabel } from "@/lib/format";
export const dynamic = "force-dynamic";
export default async function SystemPage() {
  const [system, coverage, champion] = await Promise.all([getSystemStatus(), getProductCoverage(), getChampionStatus()]);
  const connected = coverage.databaseState === "CONNECTED";
  return <>
    <PageHeader eyebrow="Operational provenance" title="System" description="Current governed horizon and persisted runtime metadata." />
    <Section title="Runtime health"><div className="panel-body">
      <p>Database <Badge value={system.databaseState} /></p>
      <p>Latest migration: {system.latestMigration ?? "Unavailable"}</p>
      <p>Production <Badge value={champion.data.availability} /></p>
      <p>Storage: {system.storage.bytes === null ? "Unavailable" : `${(system.storage.bytes / 1_000_000).toFixed(2)} MB`}</p>
    </div></Section>
    <Section title="Current canonical horizon"><div className="panel-body">
      {connected ? <><p><strong>Current governed horizon</strong><br />{displayDateRange(coverage.data.horizonStart, coverage.data.horizonEnd)}</p><div className="coverage-dimension-grid">{Object.values(coverage.data.dimensions).map((item) => <div className="coverage-dimension" key={item.label}><span>{item.label}</span><strong>{item.covered ?? "—"} / {item.denominator ?? "—"}</strong><small>{formatCoveragePercent(item.percentage)}</small></div>)}</div><dl className="definition-list"><div className="definition-row"><dt>Latest refresh</dt><dd>{displayTimestamp(coverage.data.freshness.latestRefreshAt)}</dd></div><div className="definition-row"><dt>Latest forecast</dt><dd>{displayTimestamp(coverage.data.freshness.latestForecastAt)}</dd></div><div className="definition-row"><dt>Latest market observation</dt><dd>{displayTimestamp(coverage.data.freshness.latestMarketObservedAt)}</dd></div><div className="definition-row"><dt>Latest decision</dt><dd>{displayTimestamp(coverage.data.freshness.latestDecisionAt)}</dd></div></dl><dl className="definition-list"><div className="definition-row"><dt>Canonical clock</dt><dd>{coverage.data.scheduler.clock}</dd></div><div className="definition-row"><dt>Last scheduler run</dt><dd>{displayTimestamp(coverage.data.scheduler.lastRunAt)} · {coverage.data.scheduler.lastState ?? "UNKNOWN"}</dd></div><div className="definition-row"><dt>Next scheduled opportunity</dt><dd>{displayTimestamp(coverage.data.scheduler.nextOpportunityAt)} UTC</dd></div></dl>
        <dl>{coverage.data.unavailable.map(item => <div className="definition-row" key={item.reason}><dt>{reasonLabel(item.reason)}</dt><dd>{item.count}</dd></div>)}</dl></> : <p>Current coverage unavailable</p>}
    </div></Section>
    <Section title="Historical analytics"><div className="panel-body"><p>Research, evaluation and cumulative provider usage are available through governed offline reports. No current report is loaded here.</p></div></Section>
  </>;
}
