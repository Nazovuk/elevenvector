import type { DailyFixture, DecisionView, IntelligenceView } from "@/lib/types";

export type BoardView = "all" | "opportunities";

export interface BoardFilters {
  competition?: string;
  wh?: string;
  decision?: string;
  prediction?: string;
  market?: string;
}

export function boardView(value: string | undefined): BoardView {
  return value === "opportunities" ? "opportunities" : "all";
}

export function largestDisagreement(values: IntelligenceView[]): IntelligenceView | null {
  return values
    .filter((value) => value.state === "COMPARISON_AVAILABLE" && value.edgePp !== null)
    .reduce<IntelligenceView | null>((best, value) => {
      if (!best || Math.abs(value.edgePp ?? 0) > Math.abs(best.edgePp ?? 0)) return value;
      return best;
    }, null);
}

export function isOneXTwoMarket(value: string): boolean {
  return value === "MATCH_RESULT_1X2" || value === "1X2" || value === "ONE_X_TWO";
}

export function orderedOneXTwo(values: IntelligenceView[]): IntelligenceView[] {
  const order = new Map([["HOME", 0], ["DRAW", 1], ["AWAY", 2]]);
  return values
    .filter((value) => isOneXTwoMarket(value.market) && order.has(value.outcome))
    .toSorted((left, right) => (order.get(left.outcome) ?? 9) - (order.get(right.outcome) ?? 9));
}

export function fixtureUniverse(
  fixtures: DailyFixture[],
  view: BoardView,
  opportunities: DecisionView[],
): DailyFixture[] {
  if (view === "all") return fixtures;
  const byId = new Map(fixtures.map((fixture) => [fixture.id, fixture]));
  const seen = new Set<string>();
  const result: DailyFixture[] = [];
  for (const opportunity of opportunities) {
    const fixture = byId.get(opportunity.fixtureId);
    if (fixture && !seen.has(fixture.id)) {
      seen.add(fixture.id);
      result.push(fixture);
    }
  }
  return result;
}

export function neighbourFixtures(fixtures: DailyFixture[], fixtureId: string) {
  const index = fixtures.findIndex((fixture) => fixture.id === fixtureId);
  return {
    previous: index > 0 ? fixtures[index - 1] : null,
    next: index >= 0 && index < fixtures.length - 1 ? fixtures[index + 1] : null,
  };
}

const ALLOWED_KEYS = ["horizon", "date", "mode", "view", "competition", "wh", "decision", "prediction", "market"] as const;

export function boardQuery(params: Record<string, string | string[] | undefined>): URLSearchParams {
  const query = new URLSearchParams();
  for (const key of ALLOWED_KEYS) {
    const raw = params[key];
    const value = Array.isArray(raw) ? raw[0] : raw;
    if (!value) continue;
    if (key === "mode" && value !== "SHADOW") continue;
    if (key === "view" && value !== "opportunities") continue;
    if (key === "date" && !/^\d{4}-\d{2}-\d{2}$/.test(value)) continue;
    query.set(key, value);
  }
  return query;
}

export function matchHref(fixtureId: string, query: URLSearchParams): string {
  const value = query.toString();
  return `/matches/${fixtureId}${value ? `?${value}` : ""}`;
}

export function todayHref(query: URLSearchParams, fixtureId?: string): string {
  const value = query.toString();
  return `/${value ? `?${value}` : ""}${fixtureId ? `#fixture-${fixtureId}` : ""}`;
}
