import type { ContextView, PredictionView, ScheduleView, WhyModelView, WhySignalView } from "@/lib/types";

const VERSION = "why-presentation-v1.0.0" as const;
const PARITY_TOLERANCE = 1e-9;

function numberMap(value: unknown): Record<string, number> | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const entries = Object.entries(value);
  if (!entries.length || entries.some(([, item]) => typeof item !== "number" || !Number.isFinite(item))) return null;
  return Object.fromEntries(entries) as Record<string, number>;
}

function direction(value: number): WhySignalView["direction"] {
  if (Math.abs(value) < 1e-10) return "NEUTRAL";
  return value > 0 ? "UP" : "DOWN";
}

function contribution(label: string, value: number, positiveWord: string, negativeWord: string): WhySignalView {
  const state = Math.abs(value) < 1e-10 ? "Neutral" : value > 0 ? positiveWord : negativeWord;
  return { label, state, direction: direction(value), role: "MODEL_DRIVER", detail: `${value >= 0 ? "+" : ""}${value.toFixed(4)} log goals` };
}

export function buildWhyModel(args: {
  prediction: PredictionView | null;
  competitionId: string;
  homeTeamId: string;
  awayTeamId: string;
  schedule: ScheduleView | null;
  context: ContextView | null;
}): WhyModelView {
  const { prediction, competitionId, homeTeamId, awayTeamId, schedule, context } = args;
  const homeRestDays = schedule?.home.restDays ?? null;
  const awayRestDays = schedule?.away.restDays ?? null;
  const contextSignals: WhySignalView[] = [
    {
      label: "Rest and schedule",
      state: homeRestDays === null || awayRestDays === null ? "Not available" : `${homeRestDays}d home · ${awayRestDays}d away`,
      direction: "UNKNOWN",
      role: schedule ? "CONTEXT_ONLY" : "UNAVAILABLE",
      detail: schedule ? "Persisted pre-match context; not an active driver for this forecast." : null,
    },
    {
      label: "Competition context",
      state: context ? context.competitionState.replaceAll("_", " ").toLowerCase() : "Not available",
      direction: "UNKNOWN",
      role: context ? "CONTEXT_ONLY" : "UNAVAILABLE",
      detail: context ? "Objective persisted context; causal only when linked to an adjustment." : null,
    },
  ];
  if (!prediction) return { version: VERSION, parityPassed: false, baselineHeavy: false, lambdaDeltaHome: null, lambdaDeltaAway: null, diagnostic: "Driver breakdown unavailable · No forecast is persisted.", signals: contextSignals };

  const intercepts = numberMap(prediction.fittedParameters.competition_intercepts);
  const advantages = numberMap(prediction.fittedParameters.home_advantages);
  const attacks = numberMap(prediction.fittedParameters.attack);
  const defences = numberMap(prediction.fittedParameters.defence);
  const intercept = intercepts?.[competitionId];
  const homeAdvantage = advantages?.[competitionId];
  const homeAttack = attacks?.[homeTeamId];
  const awayAttack = attacks?.[awayTeamId];
  const homeDefence = defences?.[homeTeamId];
  const awayDefence = defences?.[awayTeamId];
  const required = [intercept, homeAdvantage, homeAttack, awayAttack, homeDefence, awayDefence];
  if (required.some((value) => value === undefined)) {
    return { version: VERSION, parityPassed: false, baselineHeavy: false, lambdaDeltaHome: null, lambdaDeltaAway: null, diagnostic: "Driver breakdown unavailable · Forecast values remain valid.", signals: contextSignals };
  }
  const xiHome = prediction.xiAdjustments?.home ?? 0;
  const xiAway = prediction.xiAdjustments?.away ?? 0;
  const contextHome = prediction.contextAdjustments?.home ?? 0;
  const contextAway = prediction.contextAdjustments?.away ?? 0;
  const etaHome = intercept! + homeAdvantage! + homeAttack! - awayDefence! + xiHome + contextHome;
  const etaAway = intercept! + awayAttack! - homeDefence! + xiAway + contextAway;
  const reconstructedHome = Math.exp(etaHome);
  const reconstructedAway = Math.exp(etaAway);
  const persistedHome = prediction.lambdas.home;
  const persistedAway = prediction.lambdas.away;
  const deltaHome = Math.abs(reconstructedHome - persistedHome);
  const deltaAway = Math.abs(reconstructedAway - persistedAway);
  const parityPassed = deltaHome <= PARITY_TOLERANCE && deltaAway <= PARITY_TOLERANCE;
  if (!parityPassed) return { version: VERSION, parityPassed, baselineHeavy: false, lambdaDeltaHome: deltaHome, lambdaDeltaAway: deltaAway, diagnostic: "Driver breakdown unavailable · Forecast values remain valid.", signals: contextSignals };

  const drivers: Array<{ magnitude: number; signal: WhySignalView }> = [
    { magnitude: Math.abs(intercept!), signal: contribution("Competition scoring environment", intercept!, "Above baseline", "Below baseline") },
    { magnitude: Math.abs(homeAdvantage!), signal: contribution("Home advantage", homeAdvantage!, "Active", "Reduced") },
    { magnitude: Math.abs(homeAttack!), signal: contribution("Home attack", homeAttack!, "Above baseline", "Below baseline") },
    { magnitude: Math.abs(awayDefence!), signal: contribution("Away defence", -awayDefence!, "Raises home expectation", "Suppresses home expectation") },
    { magnitude: Math.abs(awayAttack!), signal: contribution("Away attack", awayAttack!, "Above baseline", "Below baseline") },
    { magnitude: Math.abs(homeDefence!), signal: contribution("Home defence", -homeDefence!, "Raises away expectation", "Suppresses away expectation") },
  ];
  if (prediction.xiAdjustments) drivers.push({ magnitude: Math.abs(xiHome - xiAway), signal: contribution("XI adjustment", xiHome - xiAway, "Raises home balance", "Raises away balance") });
  if (prediction.contextAdjustments) drivers.push({ magnitude: Math.abs(contextHome - contextAway), signal: contribution("Objective context adjustment", contextHome - contextAway, "Raises home balance", "Raises away balance") });
  const baselineHeavy = [homeAttack!, awayAttack!, homeDefence!, awayDefence!].every((value) => Math.abs(value) <= 1e-10);
  const signals = drivers.toSorted((left, right) => right.magnitude - left.magnitude).map((item) => item.signal);
  return { version: VERSION, parityPassed, baselineHeavy, lambdaDeltaHome: deltaHome, lambdaDeltaAway: deltaAway, diagnostic: null, signals: [...signals, ...contextSignals] };
}
