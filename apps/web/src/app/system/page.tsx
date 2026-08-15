import type { Metadata } from "next";
import type { ReactNode } from "react";

import { Badge } from "@/components/badge";
import { PageHeader, Section } from "@/components/ui";
import { foundationVersionManifest } from "@/foundation-version";
import { displayTimestamp, reasonLabel } from "@/lib/format";
import { getProductCoverage, getProspectivePerformance, getSystemStatus } from "@/lib/db";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "System" };

const versions = [
  ["Feature schema", foundationVersionManifest.feature_schema_version],
  ["Goal model", foundationVersionManifest.model_version],
  ["Research protocol", foundationVersionManifest.research_protocol_version],
  ["Prospective protocol", foundationVersionManifest.prospective_protocol_version],
  ["Stage scheduler", foundationVersionManifest.stage_scheduler_policy_version],
  ["Evaluation schema", foundationVersionManifest.prospective_evaluation_schema_version],
] as const;

function Row({ label, children }: { label: string; children: ReactNode }) {
  return <div className="definition-row"><dt>{label}</dt><dd>{children}</dd></div>;
}

export default async function SystemPage() {
  const [system, performance, productCoverage] = await Promise.all([getSystemStatus(), getProspectivePerformance(), getProductCoverage()]);
  const storageMb = system.storage.bytes / 1_000_000;
  const unavailableReasons = [...productCoverage.data.unavailable].sort((left, right) => right.count - left.count).slice(0, 3);
  return <>
    <PageHeader eyebrow="Operational provenance" title="System" description="Compact health and executable version state. Environment values and credentials are never displayed." />
    <div className="two-column">
      <Section title="Runtime health"><div className="panel-body"><dl className="definition-list">
        <Row label="Database"><Badge value={system.databaseState} /></Row>
        <Row label="Latest migration"><span className="numeric">{system.latestMigration ?? "Not available"}</span></Row>
        <Row label="Production champion"><Badge value={system.champion.availability} /></Row>
        <Row label="Champion reason">{system.champion.reason}</Row>
        <Row label="Latest historical evidence">{displayTimestamp(system.latestHistoricalEvidenceAt)}</Row>
        <Row label="Provider requests / units"><span className="numeric">{system.providerRequestCount} / {system.providerUsageUnits}</span></Row>
      </dl></div></Section>
      <Section title="Canonical universe"><div className="panel-body"><dl className="definition-list">
        <Row label="Registry version"><span className="numeric">{system.universe.registryVersion ?? "Not available"}</span></Row>
        <Row label="Europe Tier 1 / Tier 2"><span className="numeric">{system.universe.europeTierOne} / {system.universe.europeTierTwo}</span></Row>
        <Row label="South America Tier 1">{system.universe.southAmericaTierOne}</Row>
        <Row label="MLS / J1 / K1 / CSL active">{system.universe.specialTargetsActive} / 4</Row>
        <Row label="Target / active associations"><span className="numeric">{system.universe.countries} / {system.universe.activeCompetitions}</span></Row>
        <Row label="Pending catalogue evidence">{system.universe.pendingAssociations}</Row>
        <Row label="Review required / proven unavailable"><span className="numeric">{system.universe.reviewRequired} / {system.universe.providerUnavailableCountries}</span></Row>
        <Row label="Catalogue pages complete / pending"><span className="numeric">{system.universe.cataloguePagesComplete} / {system.universe.cataloguePagesPending}</span></Row>
        <Row label="Population status"><Badge value={system.universe.populationStatus} /></Row>
      </dl></div></Section>
      <Section title="Current canonical horizon"><div className="panel-body"><dl className="definition-list">
        <Row label="Expected / provider-known"><span className="numeric">{system.universe.expectedFixtures ?? "Pending"} / {system.universe.providerKnownFixtures}</span></Row>
        <Row label="Canonical / persisted / visible"><span className="numeric">{system.universe.canonicalFixtures} / {system.universe.persistedFixtures} / {system.universe.visibleFixtures}</span></Row>
        <Row label="Forecasts / unavailable"><span className="numeric">{system.universe.forecasts} / {system.universe.unavailableForecasts}</span></Row>
        <Row label="Team-specific / pooled"><span className="numeric">{system.universe.teamSpecific} / {system.universe.pooled}</span></Row>
        <Row label="Upcoming unavailable reasons">{unavailableReasons.length ? unavailableReasons.map((item) => `${reasonLabel(item.reason)}: ${item.count}`).join(" · ") : "None"}</Row>
        <Row label="Market-priced">{system.universe.marketPriced}</Row>
      </dl></div></Section>
      <Section title="Persisted evidence"><div className="panel-body"><dl className="definition-list">
        <Row label="Competitions / teams"><span className="numeric">{system.coverage.competitions} / {system.coverage.teams}</span></Row>
        <Row label="Fixtures upcoming / completed"><span className="numeric">{system.coverage.upcomingFixtures} / {system.coverage.completedFixtures}</span></Row>
        <Row label="Feature snapshots / fixtures"><span className="numeric">{system.coverage.featureSnapshots} / {system.coverage.featureFixtures}</span></Row>
        <Row label="Shadow predictions">{system.coverage.shadowPredictions}</Row>
        <Row label="William Hill evidence">{system.coverage.williamHillEvidence}</Row>
      </dl></div></Section>
      <Section title="Product coverage · next 7 days"><div className="panel-body"><dl className="definition-list">
        <Row label="Refresh status"><Badge value={system.product.status} /></Row>
        <Row label="Covered competitions / upcoming"><span className="numeric">{system.product.coveredCompetitions} / {system.product.upcomingFixtures}</span></Row>
        <Row label="Fixture coverage"><span className="numeric">{system.product.fixtureCoveragePercent.toFixed(2)}%</span></Row>
        <Row label="Forecast / team-specific"><span className="numeric">{system.product.forecastCoveragePercent.toFixed(2)}% / {system.product.teamSpecificCoveragePercent.toFixed(2)}%</span></Row>
        <Row label="Synchronized forecasts"><span className="numeric">{system.product.synchronizedForecastCoveragePercent.toFixed(2)}%</span></Row>
        <Row label="William Hill / synchronized"><span className="numeric">{system.product.whCoveragePercent.toFixed(2)}% / {system.product.synchronizedWhCoveragePercent.toFixed(2)}%</span></Row>
        <Row label="Comparisons / decisions"><span className="numeric">{system.product.comparisonCoveragePercent.toFixed(2)}% / {system.product.decisionCoveragePercent.toFixed(2)}%</span></Row>
        <Row label="FEQ ≥ 70 / BAQ sufficient"><span className="numeric">{system.product.feqAtLeast70} / {system.product.baqSufficient}</span></Row>
        <Row label="PASS data / market"><span className="numeric">{system.product.decisionStates.passData} / {system.product.decisionStates.passMarket}</span></Row>
        <Row label="PASS no edge / uncertainty"><span className="numeric">{system.product.decisionStates.passNoEdge} / {system.product.decisionStates.passUncertainty}</span></Row>
        <Row label="Watch / candidate / decision-ready"><span className="numeric">{system.product.decisionStates.watch} / {system.product.decisionStates.candidate} / {system.product.decisionReady}</span></Row>
        <Row label="Latest product refresh">{displayTimestamp(system.product.latestRefreshAt)}</Row>
        <Row label="Next scheduled refresh">{displayTimestamp(system.product.nextScheduledRefresh)}</Row>
      </dl><p className="muted-copy">Daily 03:17 UTC on the free scheduler; controlled intraday refresh remains manual.</p></div></Section>
      <Section title="Research readiness"><div className="panel-body"><dl className="definition-list">
        <Row label="Historical samples / eligible"><span className="numeric">{system.research.samples} / {system.research.eligibleSamples}</span></Row>
        <Row label="Excluded">{system.research.excludedSamples}</Row>
        <Row label="Next threshold"><span className="numeric">{system.research.gapRemaining} to {system.research.requiredThreshold}</span></Row>
        <Row label="Temporal policy"><span className="numeric">{system.research.temporalPolicyVersion}</span></Row>
        <Row label="Readiness"><Badge value={system.research.state} /></Row>
        <Row label="Exclusions">{system.research.exclusions.length ? system.research.exclusions.map((item) => `${item.reason}: ${item.count}`).join(" · ") : "None"}</Row>
      </dl></div></Section>
      <Section title="Prospective shadow"><div className="panel-body"><dl className="definition-list">
        <Row label="Scheduler"><Badge value={system.prospective.schedulerStatus} /></Row>
        <Row label="Last run">{displayTimestamp(system.prospective.lastRunAt)}</Row>
        <Row label="Registered artifacts">{system.prospective.shadowArtifactCount}</Row>
        <Row label="Observations / valid"><span className="numeric">{system.prospective.observations} / {system.prospective.validObservations}</span></Row>
        <Row label="Evaluated fixtures">{system.prospective.evaluated}</Row>
      </dl><p className="muted-copy">Shadow artifacts remain uncalibrated challengers and cannot become a production champion implicitly.</p></div></Section>
      <Section title="Scheduler stage coverage"><div className="panel-body"><dl className="definition-list">{performance.data.stages.map((stage) => <Row label={stage.stage} key={stage.stage}><span className="numeric">{stage.observations} observed · {stage.valid} valid · {stage.skipped} skipped · {stage.quotaBlocked} quota-blocked</span></Row>)}</dl></div></Section>
      <Section title="Latest scheduler terminal reasons"><div className="panel-body"><dl className="definition-list">{performance.data.skipReasons.length ? performance.data.skipReasons.map((item) => <Row label={item.funnelStep} key={`${item.funnelStep}-${item.reason}`}><span>{item.reason} · {item.count}</span></Row>) : <Row label="Latest run">No terminal skip or block reasons</Row>}</dl></div></Section>
      <Section title="Hosted storage"><div className="panel-body"><dl className="definition-list">
        <Row label="Current database size"><span className="numeric">{storageMb.toFixed(2)} MB</span></Row>
        <Row label="Budget used"><span className="numeric">{system.storage.usedPercent.toFixed(3)}%</span></Row>
        <Row label="Largest tables">{system.storage.largestTables.length ? system.storage.largestTables.map((table) => `${table.table} ${(table.bytes / 1_000_000).toFixed(2)} MB`).join(" · ") : "Not available"}</Row>
      </dl></div></Section>
      <Section title="Version manifest"><div className="panel-body versions">{versions.map(([label, value]) => <dl className="definition-list" key={label}><Row label={label}><span className="numeric">{value}</span></Row></dl>)}</div></Section>
    </div>
  </>;
}
