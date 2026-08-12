import type { Metadata } from "next";

import { Badge } from "@/components/badge";
import { PageHeader, Section } from "@/components/ui";
import { foundationVersionManifest } from "@/foundation-version";
import { displayTimestamp } from "@/lib/format";
import { getSystemStatus } from "@/lib/db";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "System" };

const versions = [
  ["Feature schema", foundationVersionManifest.feature_schema_version],
  ["Goal model", foundationVersionManifest.model_version],
  ["Research protocol", foundationVersionManifest.research_protocol_version],
  ["Registry", foundationVersionManifest.model_registry_policy_version],
  ["De-vig", foundationVersionManifest.devig_version],
  ["Decision", foundationVersionManifest.decision_policy_version],
  ["Daily funnel", foundationVersionManifest.daily_funnel_policy_version],
  ["Cost planning", foundationVersionManifest.cost_planning_policy_version],
] as const;

export default async function SystemPage() {
  const system = await getSystemStatus();
  return <><PageHeader eyebrow="Operational provenance" title="System" description="Compact health and executable version state. Environment values and credentials are never displayed." /><div className="two-column"><Section title="Runtime health"><div className="panel-body"><dl className="definition-list"><div className="definition-row"><dt>Database</dt><dd><Badge value={system.databaseState} /></dd></div><div className="definition-row"><dt>Latest migration</dt><dd className="numeric">{system.latestMigration ?? "Not available"}</dd></div><div className="definition-row"><dt>Production champion</dt><dd><Badge value={system.champion.availability} /></dd></div><div className="definition-row"><dt>Champion reason</dt><dd>{system.champion.reason}</dd></div><div className="definition-row"><dt>Latest canonical fixture</dt><dd>{displayTimestamp(system.latestFixtureAt)}</dd></div><div className="definition-row"><dt>Latest quote evidence</dt><dd>{displayTimestamp(system.latestQuoteAt)}</dd></div><div className="definition-row"><dt>Application timezone</dt><dd>Europe/London</dd></div><div className="definition-row"><dt>Mode</dt><dd><Badge value="PRODUCTION" /></dd></div></dl></div></Section><Section title="Version manifest"><div className="panel-body versions">{versions.map(([label, value]) => <dl className="definition-list" key={label}><div className="definition-row"><dt>{label}</dt><dd className="numeric">{value}</dd></div></dl>)}</div></Section></div></>;
}
