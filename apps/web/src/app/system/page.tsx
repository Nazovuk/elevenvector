import { Badge } from "@/components/badge";
import { PageHeader, Section } from "@/components/ui";
import { getChampionStatus, getProductCoverage, getSystemStatus } from "@/lib/db";
import { reasonLabel } from "@/lib/format";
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
      {connected ? <><p>{coverage.data.upcomingFixtures} fixtures · {coverage.data.shadowForecasts} forecasts · {coverage.data.upcomingFixtures-coverage.data.shadowForecasts} unavailable</p>
        <dl>{coverage.data.unavailable.map(item => <div className="definition-row" key={item.reason}><dt>{reasonLabel(item.reason)}</dt><dd>{item.count}</dd></div>)}</dl></> : <p>Current coverage unavailable</p>}
    </div></Section>
    <Section title="Historical analytics"><div className="panel-body"><p>Research, evaluation and cumulative provider usage are available through governed offline reports. No current report is loaded here.</p></div></Section>
  </>;
}
