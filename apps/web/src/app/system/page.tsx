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
  ["M10 feature schema", foundationVersionManifest.m10_feature_schema_version],
  ["M11 feature schema", foundationVersionManifest.m11_feature_schema_version],
  ["Goal model", foundationVersionManifest.model_version],
  ["Research protocol", foundationVersionManifest.research_protocol_version],
  ["Registry", foundationVersionManifest.model_registry_policy_version],
  ["De-vig", foundationVersionManifest.devig_version],
  ["Decision", foundationVersionManifest.decision_policy_version],
  ["Daily funnel", foundationVersionManifest.daily_funnel_policy_version],
  ["Cost planning", foundationVersionManifest.cost_planning_policy_version],
  ["Player impact", foundationVersionManifest.player_impact_policy_version],
  ["Expected XI", foundationVersionManifest.expected_xi_policy_version],
  ["Delta XI", foundationVersionManifest.delta_xi_adjustment_version],
  ["Context schema", foundationVersionManifest.context_schema_version],
  ["Context policy", foundationVersionManifest.context_policy_version],
  ["Context adjustment", foundationVersionManifest.context_adjustment_policy_version],
  ["Prospective protocol", foundationVersionManifest.prospective_protocol_version],
  ["Stage scheduler", foundationVersionManifest.stage_scheduler_policy_version],
  ["Evaluation schema", foundationVersionManifest.prospective_evaluation_schema_version],
  ["Outcome join", foundationVersionManifest.outcome_join_policy_version],
  ["Shadow comparison", foundationVersionManifest.shadow_comparison_policy_version],
] as const;

export default async function SystemPage() {
  const system = await getSystemStatus();
  const storageMb = system.storage.bytes / 1_000_000;
  return <><PageHeader eyebrow="Operational provenance" title="System" description="Compact health and executable version state. Environment values and credentials are never displayed." /><div className="two-column"><Section title="Runtime health"><div className="panel-body"><dl className="definition-list"><div className="definition-row"><dt>Database</dt><dd><Badge value={system.databaseState} /></dd></div><div className="definition-row"><dt>Latest migration</dt><dd className="numeric">{system.latestMigration ?? "Not available"}</dd></div><div className="definition-row"><dt>Production champion</dt><dd><Badge value={system.champion.availability} /></dd></div><div className="definition-row"><dt>Champion reason</dt><dd>{system.champion.reason}</dd></div><div className="definition-row"><dt>Latest canonical fixture</dt><dd>{displayTimestamp(system.latestFixtureAt)}</dd></div><div className="definition-row"><dt>Latest historical evidence</dt><dd>{displayTimestamp(system.latestHistoricalEvidenceAt)}</dd></div><div className="definition-row"><dt>Latest quote evidence</dt><dd>{displayTimestamp(system.latestQuoteAt)}</dd></div><div className="definition-row"><dt>Provider requests / units</dt><dd className="numeric">{system.providerRequestCount} / {system.providerUsageUnits}</dd></div><div className="definition-row"><dt>Application timezone</dt><dd>Europe/London</dd></div><div className="definition-row"><dt>Mode</dt><dd><Badge value="PRODUCTION" /></dd></div></dl></div></Section><Section title="Prospective shadow"><div className="panel-body"><dl className="definition-list"><div className="definition-row"><dt>Scheduler</dt><dd><Badge value={system.prospective.schedulerStatus} /></dd></div><div className="definition-row"><dt>Last run</dt><dd>{displayTimestamp(system.prospective.lastRunAt)}</dd></div><div className="definition-row"><dt>Next expected run</dt><dd>{displayTimestamp(system.prospective.nextExpectedRun)}</dd></div><div className="definition-row"><dt>Registered shadow artifacts</dt><dd>{system.prospective.shadowArtifactCount}</dd></div><div className="definition-row"><dt>Active shadow artifact</dt><dd className="numeric">{system.prospective.activeShadowArtifactId ?? "None"}</dd></div><div className="definition-row"><dt>Shadow model version</dt><dd className="numeric">{system.prospective.activeShadowArtifactVersion ?? "None"}</dd></div><div className="definition-row"><dt>Observations / valid</dt><dd className="numeric">{system.prospective.observations} / {system.prospective.validObservations}</dd></div><div className="definition-row"><dt>Evaluated fixtures</dt><dd>{system.prospective.evaluated}</dd></div><div className="definition-row"><dt>Latest evaluation</dt><dd>{displayTimestamp(system.prospective.latestEvaluatedAt)}</dd></div></dl><p className="muted-copy">Shadow artifacts are raw, uncalibrated challengers and cannot become a production champion implicitly. Hobby Cron is daily and hourly-imprecise. Timely PRE_XI, CONFIRMED_XI and FINAL capture uses the controlled Python CLI.</p></div></Section><Section title="M10 Player / XI"><div className="panel-body"><dl className="definition-list"><div className="definition-row"><dt>Player impact snapshots</dt><dd>{system.m10.playerImpactSnapshots}</dd></div><div className="definition-row"><dt>Expected XI snapshots</dt><dd>{system.m10.expectedXiSnapshots}</dd></div><div className="definition-row"><dt>Confirmed XI snapshots</dt><dd>{system.m10.confirmedXiSnapshots}</dd></div><div className="definition-row"><dt>Latest XI evidence</dt><dd>{displayTimestamp(system.m10.latestXiEvidenceAt)}</dd></div></dl></div></Section><Section title="M11 Objective context"><div className="panel-body"><dl className="definition-list"><div className="definition-row"><dt>Context schema</dt><dd className="numeric">{system.m11.contextSchemaVersion}</dd></div><div className="definition-row"><dt>Context snapshots</dt><dd>{system.m11.contextSnapshots}</dd></div><div className="definition-row"><dt>Manager observations</dt><dd>{system.m11.managerRegimeObservations}</dd></div><div className="definition-row"><dt>Weather observations</dt><dd>{system.m11.weatherObservations}</dd></div><div className="definition-row"><dt>Latest context evidence</dt><dd>{displayTimestamp(system.m11.latestContextEvidenceAt)}</dd></div></dl></div></Section><Section title="Hosted storage"><div className="panel-body"><dl className="definition-list"><div className="definition-row"><dt>Current database size</dt><dd className="numeric">{storageMb.toFixed(2)} MB</dd></div><div className="definition-row"><dt>Free storage budget</dt><dd className="numeric">500 MB</dd></div><div className="definition-row"><dt>Budget used</dt><dd className="numeric">{system.storage.usedPercent.toFixed(3)}%</dd></div><div className="definition-row"><dt>Measured</dt><dd>{displayTimestamp(system.storage.measuredAt)}</dd></div><div className="definition-row"><dt>Largest tables</dt><dd>{system.storage.largestTables.length ? system.storage.largestTables.map((table) => `${table.table} ${(table.bytes / 1_000_000).toFixed(2)} MB`).join(" · ") : "Not available"}</dd></div></dl></div></Section><Section title="Version manifest"><div className="panel-body versions">{versions.map(([label, value]) => <dl className="definition-list" key={label}><div className="definition-row"><dt>{label}</dt><dd className="numeric">{value}</dd></div></dl>)}</div></Section></div></>;
}
