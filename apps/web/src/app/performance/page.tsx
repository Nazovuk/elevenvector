import type { Metadata } from "next";

import { Badge } from "@/components/badge";
import { EmptyState, Metric, PageHeader, Section } from "@/components/ui";
import { getProductCoverage, getProspectivePerformance, getSystemStatus } from "@/lib/db";
import { displayTimestamp, reasonLabel } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Performance" };

function metric(value: number | null): string {
  return value === null ? "—" : value.toFixed(4);
}

export default async function PerformancePage() {
  const [performance, system, coverage] = await Promise.all([getProspectivePerformance(), getSystemStatus(), getProductCoverage()]);
  const data = performance.data;
  const empty = data.evaluatedObservations === 0;
  return <>
    <PageHeader eyebrow="Prospective shadow evaluation" title="Performance" description="Only immutable pre-kickoff observations joined to completed outcomes appear here. Proper scoring is primary; small samples remain explicitly insufficient." />
    <div className="summary-grid summary-grid-six">
      <Metric label="Observations" value={data.observations} detail={`${data.validObservations} prospective-valid`} />
      <Metric label="Evaluated" value={data.evaluatedObservations} detail={`${data.headlineEvaluations} headline-valid`} />
      <Metric label="Calibration" value={data.sampleState} detail={`${data.calibrationMinimum} sample floor`} tone={data.sampleState === "SUFFICIENT_FOR_CALIBRATION" ? "good" : "quiet"} />
      <Metric label="Scheduler" value={system.prospective.schedulerStatus} detail="Daily free-safe dispatcher" />
      <Metric label="External cost" value="£0.00" detail="Paid operations blocked" tone="good" />
      <Metric label="Next cycle" value={displayTimestamp(system.prospective.nextExpectedRun)} detail="UTC Hobby Cron window" />
    </div>
    <div className="no-champion-note"><div><Badge value="NO_CHAMPION" /><strong>No production champion promoted</strong><span>Shadow artifacts may accumulate evidence without affecting production decisions.</span></div><Badge value="SHADOW" /></div>
    <Section title="Current product coverage" meta="next 12 persisted fixtures"><div className="summary-grid summary-grid-four"><Metric label="Shadow forecasts" value={`${coverage.data.shadowForecasts}/${coverage.data.upcomingFixtures}`} detail="Immutable challenger snapshots" /><Metric label="WH priced" value={`${coverage.data.williamHillPriced}/${coverage.data.upcomingFixtures}`} detail="Persisted William Hill 1X2" /><Metric label="Compared" value={`${coverage.data.shadowComparisons}/${coverage.data.upcomingFixtures}`} detail="Model versus market" /><Metric label="Unavailable" value={coverage.data.upcomingFixtures-coverage.data.shadowForecasts} detail="Exact reasons below" tone="quiet" /></div>{coverage.data.unavailable.length?<div className="coverage-reasons">{coverage.data.unavailable.map(item=><div key={item.reason}><Badge value={item.reason}/><span>{reasonLabel(item.reason)}</span><strong>{item.count}</strong></div>)}</div>:<p className="subtle-note no-border">Every fixture in the current 12-fixture window has a shadow forecast.</p>}</Section>
    <Section title="Stage coverage" meta="valid, skipped, missing evidence, quota blocked"><div className="table-wrap"><table className="data-table"><thead><tr><th>Stage</th><th>Observed</th><th>Valid</th><th>Evaluated</th><th>Skipped</th><th>Missing evidence</th><th>Quota blocked</th></tr></thead><tbody>{data.stages.map((stage) => <tr key={stage.stage}><td>{stage.stage}</td><td>{stage.observations}</td><td>{stage.valid}</td><td>{stage.evaluated}</td><td>{stage.skipped}</td><td>{stage.missingEvidence}</td><td>{stage.quotaBlocked}</td></tr>)}</tbody></table></div></Section>
    <Section title="Latest scheduler funnel" meta="exact terminal reasons"><div className="table-wrap"><table className="data-table"><thead><tr><th>Funnel step</th><th>Reason</th><th>Fixtures</th></tr></thead><tbody>{data.skipReasons.length ? data.skipReasons.map((item) => <tr key={`${item.funnelStep}-${item.reason}`}><td>{item.funnelStep}</td><td><Badge value={item.reason} /></td><td>{item.count}</td></tr>) : <tr><td colSpan={3}>No skipped, blocked or failed stages in the latest scheduler run.</td></tr>}</tbody></table></div></Section>
    {empty ? <EmptyState title="Prospective evaluation has started. No completed evaluable fixtures yet." body="The dashboard is intentionally empty until a genuinely pre-kickoff prediction is joined to an official final outcome. No demo metrics are seeded." databaseState={performance.databaseState} /> : <>
      <Section title="Proper scoring" meta="M6 definitions"><div className="summary-grid summary-grid-six"><Metric label="1X2 log loss" value={metric(data.properScoring.oneXTwoLogLoss)} detail="lower is better" /><Metric label="1X2 Brier" value={metric(data.properScoring.oneXTwoBrier)} detail="lower is better" /><Metric label="1X2 RPS" value={metric(data.properScoring.oneXTwoRps)} detail="lower is better" /><Metric label="BTTS log loss" value={metric(data.properScoring.bttsLogLoss)} detail="lower is better" /><Metric label="BTTS Brier" value={metric(data.properScoring.bttsBrier)} detail="lower is better" /><Metric label="O/U Brier" value={metric(data.properScoring.overBrier)} detail="lower is better" /></div></Section>
      <Section title="Calibration" meta={`ECE; ${data.calibrationMinimum}-sample sufficiency floor`}><div className="summary-grid summary-grid-four"><Metric label="State" value={data.calibration.state} detail={`${data.evaluatedObservations} evaluated`} tone={data.calibration.state === "SUFFICIENT" ? "good" : "quiet"} /><Metric label="1X2 ECE" value={metric(data.calibration.oneXTwoEce)} detail="lower is better" /><Metric label="BTTS ECE" value={metric(data.calibration.bttsEce)} detail="lower is better" /><Metric label="O/U ECE" value={metric(data.calibration.overEce)} detail="lower is better" /></div></Section>
      <Section title="Matched artifact comparison" meta="same fixture, stage and data class"><div className="table-wrap"><table><thead><tr><th>Artifact</th><th>Role</th><th>Matched samples</th><th>1X2 log loss</th><th>Brier</th><th>RPS</th><th>Status</th></tr></thead><tbody>{data.models.length ? data.models.map((model) => <tr key={model.artifact}><td className="numeric">{model.artifact.slice(0, 12)}…</td><td>{model.role}</td><td>{model.matchedSamples}</td><td>{metric(model.logLoss)}</td><td>{metric(model.brier)}</td><td>{metric(model.rps)}</td><td><Badge value={model.status} /></td></tr>) : <tr><td colSpan={7}>No matched shadow artifacts with completed outcomes.</td></tr>}</tbody></table></div></Section>
      <Section title="Recent evaluated fixtures"><div className="table-wrap"><table><thead><tr><th>Fixture</th><th>Stage</th><th>Artifact</th><th>Evaluated</th><th>Validity</th></tr></thead><tbody>{data.recent.map((item) => <tr key={`${item.fixtureId}-${item.artifact}-${item.stage}`}><td>{item.fixtureLabel}</td><td>{item.stage}</td><td className="numeric">{item.artifact.slice(0, 12)}…</td><td>{displayTimestamp(item.evaluatedAt)}</td><td><Badge value={item.valid ? "VALID" : "EXCLUDED"} /></td></tr>)}</tbody></table></div></Section>
    </>}
  </>;
}
