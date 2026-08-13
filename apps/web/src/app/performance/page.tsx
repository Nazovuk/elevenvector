import type { Metadata } from "next";

import { Metric, Section } from "@/components/ui";
import { getProductCoverage, getProspectivePerformance, getSystemStatus } from "@/lib/db";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Performance" };

function metric(value: number | null): string { return value === null ? "—" : value.toFixed(4); }

export default async function PerformancePage() {
  const [performance, system, coverage] = await Promise.all([getProspectivePerformance(), getSystemStatus(), getProductCoverage()]);
  const data = performance.data;
  const tooEarly = data.evaluatedObservations < data.calibrationMinimum;
  return <div className="performance-page">
    <header className="performance-hero"><span className="eyebrow">Prospective evidence</span><h1>{tooEarly ? "Too early to judge" : "Performance evidence"}</h1><p>{data.observations} real prospective forecasts captured · {data.evaluatedObservations} completed forecasts evaluated · {data.calibrationMinimum} required before calibration assessment.</p><strong>No production model is approved. Shadow evidence cannot promote itself.</strong></header>
    <div className="performance-headline">
      <Metric label="Captured" value={data.observations} detail={`${data.validObservations} prospective-valid`} />
      <Metric label="Evaluated" value={data.evaluatedObservations} detail={`${data.headlineEvaluations} headline-valid`} />
      <Metric label="Evidence sufficiency" value={tooEarly ? "Insufficient" : "Sufficient"} detail={`${Math.max(0, data.calibrationMinimum - data.evaluatedObservations)} evaluations to floor`} tone="quiet" />
      <Metric label="Current Shadow model" value={system.prospective.activeShadowArtifactVersion ?? "Available"} detail="Uncalibrated · not production validated" />
    </div>
    <Section title="Evidence progress" meta="next 12 persisted fixtures"><div className="coverage-strip"><span><strong>{coverage.data.shadowForecasts}/{coverage.data.upcomingFixtures}</strong> forecasts</span><span><strong>{coverage.data.williamHillPriced}/{coverage.data.upcomingFixtures}</strong> WH priced</span><span><strong>{coverage.data.shadowComparisons}/{coverage.data.upcomingFixtures}</strong> compared</span></div></Section>
    {data.evaluatedObservations === 0 ? <div className="compact-board-empty performance-empty"><strong>Performance · No completed evaluations yet</strong><span>Scores and calibration remain hidden until a genuine pre-kickoff forecast is joined to an official final result.</span></div> : <>
      <Section title="1X2 proper scoring" meta="lower is better"><div className="performance-headline"><Metric label="Log loss" value={metric(data.properScoring.oneXTwoLogLoss)} /><Metric label="Brier" value={metric(data.properScoring.oneXTwoBrier)} /><Metric label="RPS" value={metric(data.properScoring.oneXTwoRps)} /></div></Section>
      <Section title="Calibration" meta={`${data.calibrationMinimum}-sample floor`}><div className="performance-headline"><Metric label="State" value={data.calibration.state} /><Metric label="1X2 ECE" value={metric(data.calibration.oneXTwoEce)} /></div></Section>
    </>}
  </div>;
}
