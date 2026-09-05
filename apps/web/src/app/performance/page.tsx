import { PageHeader, Section } from "@/components/ui";
import { getProductCoverage } from "@/lib/db";
export const dynamic = "force-dynamic";
export default async function PerformancePage() {
  const coverage = await getProductCoverage();
  return <><PageHeader eyebrow="Prospective evidence" title="Performance report unavailable" description="Historical evaluation runs locally. No evaluation or calibration claim is inferred from an unloaded report." />
    <Section title="Current forecast coverage"><p>{coverage.databaseState === "CONNECTED" ? `${coverage.data.shadowForecasts}/${coverage.data.upcomingFixtures} forecasts in the governed horizon` : "Current coverage unavailable"}</p></Section>
    <Section title="Evaluation policy"><p>Comparison requires the same fixture · stage · cutoff · data class. Market evidence is pre-match descriptive only and not a profitability claim.</p><p>A governed persisted report is required to display historical performance.</p></Section>
  </>;
}
