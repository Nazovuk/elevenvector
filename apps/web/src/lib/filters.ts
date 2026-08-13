import type { DailyFixture, DecisionView, MarketView } from "@/lib/types";
import { isoDateInLondon } from "@/lib/format";

export type ProductMode = "PRODUCTION" | "SHADOW" | "RESEARCH";

export function productMode(value: string | undefined): ProductMode {
  return value === "SHADOW" || value === "RESEARCH" ? value : "PRODUCTION";
}

export function one(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

export function filterFixtures(
  fixtures: DailyFixture[],
  filters: Record<string, string | undefined>,
): DailyFixture[] {
  return fixtures.filter((fixture) =>
    (!filters.competition || fixture.competition === filters.competition)
    && (!filters.wh || fixture.whState === filters.wh)
    && (!filters.decision || (filters.decision === "PASS"
      ? fixture.decisionState.startsWith("PASS")
      : fixture.decisionState === filters.decision))
    && (!filters.prediction || (filters.prediction === "AVAILABLE") === Boolean(fixture.predictionStage))
    && (!filters.market || (filters.market === "AVAILABLE") === fixture.marketAvailable));
}

export function filterMarkets(
  markets: MarketView[],
  filters: Record<string, string | undefined>,
): MarketView[] {
  return markets.filter((market) =>
    (!filters.date || isoDateInLondon(new Date(market.kickoffAt)) === filters.date)
    && (!filters.competition || market.competition === filters.competition)
    && (!filters.market || market.market === filters.market)
    && (!filters.freshness || market.freshnessState === filters.freshness)
    && (!filters.wh || market.evidenceState === filters.wh)
    && (!filters.conflict || (filters.conflict === "CONFLICTED") === (market.qualityState === "CONFLICTED")));
}

export function filterDecisions(
  decisions: DecisionView[],
  filters: Record<string, string | undefined>,
): DecisionView[] {
  return decisions.filter((decision) =>
    (!filters.mode || decision.mode === filters.mode)
    && (!filters.state || (filters.state === "PASS"
      ? decision.state.startsWith("PASS")
      : decision.state === filters.state))
    && (!filters.date || isoDateInLondon(new Date(decision.kickoffAt)) === filters.date)
    && (!filters.market || decision.market === filters.market)
    && (!filters.competition || decision.competition === filters.competition));
}

export function unique(values: Array<string | null | undefined>): string[] {
  return [...new Set(values.filter((value): value is string => Boolean(value)))].sort();
}
