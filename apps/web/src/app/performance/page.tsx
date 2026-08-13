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
    <header className="performance-hero"><span className="eyebrow">Prospective evidence</span><h1>{tooEarly ? "Too early to judge" : "Performance evidence"}</h1><p>{data.observations} real prospective forecasts captured · {data.completedFixtures} fixtures completed · {data.evaluatedObservations} forecasts evaluated.</p><strong>Current Shadow model · {system.prospective.activeShadowArtifactVersion ?? "Available"} · Uncalibrated and not production validated</strong></header>
    <div className="performance-headline">
      <Metric label="Captured" value={data.observations} detail={`${data.validObservations} prospective-valid`} />
      <Metric label="Completed" value={data.completedFixtures} detail="official final fixtures" />
      <Metric label="Evaluated" value={data.evaluatedObservations} detail={`${data.headlineEvaluations} headline-valid forecasts`} />
      <Metric label="Calibration" value={tooEarly ? "Unavailable" : data.calibration.state} detail="No claim before the evidence floor" tone="quiet" />
      <Metric label="Current coverage" value={`${coverage.data.shadowForecasts}/${coverage.data.upcomingFixtures}`} detail={`${coverage.data.williamHillPriced}/${coverage.data.upcomingFixtures} William Hill priced`} />
      <Metric label="Validation gap" value={Math.max(0, data.calibrationMinimum - data.evaluatedObservations)} detail={`evaluations to ${data.calibrationMinimum}-sample floor`} tone="quiet" />
    </div>
    <Section title="Evidence progress" meta="next 12 persisted fixtures"><div className="coverage-strip"><span><strong>{coverage.data.shadowForecasts}/{coverage.data.upcomingFixtures}</strong> forecasts</span><span><strong>{coverage.data.williamHillPriced}/{coverage.data.upcomingFixtures}</strong> WH priced</span><span><strong>{coverage.data.shadowComparisons}/{coverage.data.upcomingFixtures}</strong> compared</span></div></Section>
    <Section title="Current model evidence" meta={data.sampleState.replaceAll("_", " ")}><div className="performance-headline"><Metric label="B3 team-specific" value={data.modelEvidence.teamSpecific} detail="evaluated observations" /><Metric label="Pooled baseline" value={data.modelEvidence.pooled} detail="evaluated observations" /><Metric label="Matched cohorts" value={data.modelEvidence.matched} detail="same fixture · stage · cutoff · data class" /></div></Section>
    {data.evaluatedObservations === 0 ? <div className="compact-board-empty performance-empty"><strong>Prospective forecasts are live. Waiting for completed matches.</strong><span>Scores and calibration remain hidden until a genuine pre-kickoff forecast is joined to an official final result.</span></div> : <>
      <Section title="1X2 proper scoring" meta="lower is better"><div className="performance-headline"><Metric label="Log loss" value={metric(data.properScoring.oneXTwoLogLoss)} /><Metric label="Brier" value={metric(data.properScoring.oneXTwoBrier)} /><Metric label="RPS" value={metric(data.properScoring.oneXTwoRps)} /></div></Section>
      <Section title="Goal-market scoring" meta={`${data.evaluatedObservations} evaluated forecasts`}><div className="performance-headline"><Metric label="BTTS log loss" value={metric(data.properScoring.bttsLogLoss)} /><Metric label="BTTS Brier" value={metric(data.properScoring.bttsBrier)} /><Metric label="O/U log loss" value={metric(data.properScoring.overLogLoss)} /><Metric label="O/U Brier" value={metric(data.properScoring.overBrier)} /><Metric label="Scoreline NLL" value={metric(data.properScoring.scorelineNll)} /></div></Section>
      <Section title="Calibration" meta={`${data.calibrationMinimum}-sample floor`}><div className="performance-headline"><Metric label="State" value={data.calibration.state} /><Metric label="1X2 ECE" value={metric(data.calibration.oneXTwoEce)} /></div></Section>
      <Section title="Matched model comparison" meta="descriptive until sufficient"><div className="performance-headline">{data.models.map((model) => <Metric key={model.artifact} label={model.route} value={metric(model.logLoss)} detail={`${model.matchedSamples} matched · ${model.status.replaceAll("_", " ")}`} />)}</div></Section>
      <Section title="Market comparison" meta="pre-match descriptive only"><div className="performance-headline"><Metric label="Market-linked forecasts" value={data.market.evaluatedObservations} /><Metric label="Outcome comparisons" value={data.market.comparisons} /><Metric label="Realized outcomes" value={data.market.realizedWins} detail="not a profitability claim" /></div></Section>
      {data.edgeBins.length ? <Section title="Absolute edge diagnostics" meta="descriptive bins · no betting threshold"><div className="performance-headline">{data.edgeBins.map((item) => <Metric key={item.bin} label={item.bin.replaceAll("_", " ")} value={item.sampleCount} detail={`${item.realizedWins} realized · no quality claim`} />)}</div></Section> : null}
      <Section title="Evidence slices" meta="sample count shown beside every metric"><div className="performance-headline">{data.slices.map((slice) => <Metric key={`${slice.dimension}:${slice.value}`} label={`${slice.dimension} · ${slice.value}`} value={metric(slice.logLoss)} detail={`${slice.sampleCount} samples · 1X2 log loss`} />)}</div></Section>
      <p className="comparison-note">FEQ and BAQ/freshness slices appear only when frozen observation evidence supports them; unavailable slices are not inferred.</p>
    </>}
  </div>;
}
