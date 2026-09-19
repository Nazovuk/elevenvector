export type DatabaseState = "CONNECTED" | "NOT_CONFIGURED" | "UNAVAILABLE";

export interface DataEnvelope<T> {
  data: T;
  databaseState: DatabaseState;
  message: string | null;
}

export interface WatchlistItem {
  fixtureId: string;
  savedAt: string;
  kickoffAt: string;
  fixtureStatus: string;
  competition: string;
  homeTeam: string;
  awayTeam: string;
  resultFinality: string | null;
  homeScore: number | null;
  awayScore: number | null;
  forecastAvailable: boolean;
  supportState: string;
  decisionState: string;
}

export interface WatchlistMutationResult {
  fixtureExists: boolean;
  changed: boolean;
  saved: boolean;
}

export interface DailyFixture {
  id: string;
  kickoffAt: string;
  fixtureStatus: string;
  competition: string;
  associationCode: string | null;
  homeTeam: string;
  awayTeam: string;
  dataClass: string | null;
  predictionStage: string | null;
  predictionRole: string | null;
  routeLabel: "Team-specific" | "Team-specific · Broad evidence" | "Pooled baseline" | "Pooled baseline · Broad evidence" | null;
  whState: string;
  marketFreshness: string | null;
  decisionState: string;
  decisionMode: string | null;
  decisionSnapshotId: string | null;
  reasonCodes: string[];
  feq: number | null;
  baq: number | null;
  probabilitySource: "CALIBRATED" | "RAW" | null;
  probabilities: Record<string, Record<string, number>> | null;
  lambdas: Record<string, number> | null;
  marketAvailable: boolean;
  largestDisagreement: {
    market: string;
    outcome: string;
    edgePp: number | null;
    expectedValue: number | null;
  } | null;
  marketOdds: Record<string, number> | null;
  marketFairProbabilities: Record<string, number> | null;
  marketObservedAt: string | null;
  xiState: string;
  contextState: string;
  forecastUnavailableReason: string | null;
}

export interface PredictionView {
  id: string;
  predictionTimestamp: string;
  stage: string;
  role: string;
  calibrationState: string;
  probabilitySource: "CALIBRATED" | "RAW";
  probabilities: Record<string, Record<string, number>>;
  lambdas: Record<string, number>;
  dataClass: string;
  feq: Record<string, unknown>;
  modelVersion: string;
  artifactId: string;
  fitSampleCount: number | null;
  evidenceClassification: string | null;
  selectionBasis: string | null;
  routeLabel: string;
  featureSnapshotId: string;
  artifactVariant: string;
  fittedParameters: Record<string, unknown>;
  fittingConfiguration: Record<string, unknown>;
  modelDiagnostics: Record<string, unknown>;
  xiAdjustments: Record<string, number> | null;
  contextAdjustments: Record<string, number> | null;
}

export type WhyRole = "MODEL_DRIVER" | "CONTEXT_ONLY" | "UNAVAILABLE" | "NOT_APPLICABLE";

export interface WhySignalView {
  label: string;
  state: string;
  direction: "UP" | "DOWN" | "NEUTRAL" | "UNKNOWN";
  role: WhyRole;
  detail: string | null;
}

export interface WhyModelView {
  version: "why-presentation-v1.0.0";
  parityPassed: boolean;
  baselineHeavy: boolean;
  lambdaDeltaHome: number | null;
  lambdaDeltaAway: number | null;
  diagnostic: string | null;
  signals: WhySignalView[];
}

export interface MarketView {
  id: string;
  fixtureId: string;
  fixtureLabel: string;
  kickoffAt: string;
  competition: string;
  market: string;
  completionState: string;
  evidenceState: string;
  freshnessState: string;
  qualityState: string;
  sourceProvider: string;
  overround: number | null;
  fairProbabilities: Record<string, number> | null;
  rawImpliedProbabilities: Record<string, number> | null;
  odds: Record<string, number>;
  observedAt: string;
}

export interface IntelligenceView {
  id: string;
  market: string;
  outcome: string;
  scope: string;
  state: string;
  probabilitySource: string;
  modelProbability: number | null;
  marketProbability: number | null;
  offeredOdds: number | null;
  modelFairOdds: number | null;
  edgePp: number | null;
  expectedValue: number | null;
  freshnessState: string;
}

export interface MarketComparisonView extends IntelligenceView {
  fixtureId: string;
}

export interface ProductCoverage {
  horizonStart: string;
  horizonEnd: string;
  horizonLabel: string;
  dimensions: {
    fixtures: CoverageDimension;
    forecasts: CoverageDimension;
    markets: CoverageDimension;
    decisions: CoverageDimension;
    richAnalysis: CoverageDimension;
  };
  freshness: {
    latestRefreshAt: string | null;
    latestForecastAt: string | null;
    latestMarketObservedAt: string | null;
    latestDecisionAt: string | null;
  };
  scheduler: {
    clock: "QSTASH_FREE_SIGNED_SCHEDULE";
    cadence: "23 * * * * UTC";
    lastRunAt: string | null;
    lastState: string | null;
    nextOpportunityAt: string;
  };
  upcomingFixtures: number;
  shadowForecasts: number;
  shadowComparisons: number;
  williamHillPriced: number;
  unavailable: { reason: string; count: number }[];
}

export interface CoverageDimension {
  covered: number | null;
  denominator: number | null;
  percentage: number | null;
  supported: boolean;
  label: string;
}

export interface DecisionView {
  id: string;
  fixtureId: string;
  fixtureLabel: string;
  kickoffAt: string;
  competition: string;
  market: string;
  outcome: string;
  mode: string;
  state: string;
  reasonCodes: string[];
  robustnessTier: string;
  feq: number | null;
  baq: number;
  baqEvidence: {
    status: "COMPONENT_AWARE" | "LEGACY_COMPONENTS_UNAVAILABLE" | "COMPONENTS_UNAVAILABLE_FOR_CANONICAL_REASON";
    policyVersion: string | null;
    componentSchemaVersion: string | null;
    components: Record<string, number> | null;
    weightedScore: number | null;
    reasonCodes: string[];
    capReasonCodes: string[];
    unavailableReason: string | null;
  };
  primary: boolean;
  rank: number | null;
  policyVersion: string;
  decidedAt: string;
  previousDecisionId: string | null;
  modelProbability: number | null;
  marketProbability: number | null;
  offeredOdds: number | null;
  edge: number | null;
  expectedValue: number | null;
  correlationGroup: string;
  rankTier: string | null;
  nearTie: boolean;
}

export interface HistoryFixture {
  id: string;
  kickoffAt: string;
  competition: string;
  opponent: string;
  venue: "HOME" | "AWAY";
  goalsFor: number | null;
  goalsAgainst: number | null;
}

export interface H2HFixture {
  id: string;
  kickoffAt: string;
  competition: string;
  homeTeam: string;
  awayTeam: string;
  homeScore: number;
  awayScore: number;
}

export interface ScheduleTeamView {
  restDays: number | null;
  nextMatchDays: number | null;
  fixtureCount14d: number | null;
  restAsymmetry: number | null;
}

export interface ScheduleView {
  featureSnapshotId: string;
  observedAt: string;
  featureSchemaVersion: string;
  home: ScheduleTeamView;
  away: ScheduleTeamView;
}

export interface XiPlayerView {
  id: string;
  name: string;
  role: string;
  availabilityState: string;
  probabilityStart: number | null;
  expectedMinutes: number | null;
  sourceStage: string;
}

export interface XiTeamView {
  id: string;
  teamId: string;
  teamName: string;
  predictionTimestamp: string;
  stage: string;
  confirmationState: string;
  qualityState: string;
  deltaAttack: number | null;
  deltaDefence: number | null;
  deltaGoalkeeper: number | null;
  expectedStarterChanges: number | null;
  continuity: number | null;
  lineupEntropy: number | null;
  players: XiPlayerView[];
}

export interface ContextView {
  id: string;
  predictionTimestamp: string;
  stage: string;
  schemaVersion: string;
  policyVersion: string;
  competitionState: string;
  legNumber: number | null;
  aggregateState: string;
  aggregateHomeGoals: number | null;
  aggregateAwayGoals: number | null;
  aggregateHomeDifference: number | null;
  aggregateAwayDifference: number | null;
  awayGoalsRule: boolean | null;
  qualificationState: string;
  neutralVenueState: string;
  rest: Record<string, unknown>;
  adjacentPressure: { home?: Record<string, unknown>; away?: Record<string, unknown> };
  homeManager: Record<string, unknown>;
  awayManager: Record<string, unknown>;
  weather: Record<string, unknown>;
  quality: Record<string, unknown>;
  missingness: Record<string, unknown>;
}

export interface FixtureDetail {
  fixture: DailyFixture & {
    homeTeamId: string;
    awayTeamId: string;
    competitionId: string;
    competitionType: string;
  };
  prediction: PredictionView | null;
  markets: MarketView[];
  intelligence: IntelligenceView[];
  decisions: DecisionView[];
  homeHistory: HistoryFixture[];
  awayHistory: HistoryFixture[];
  homeNext: HistoryFixture[];
  awayNext: HistoryFixture[];
  h2h: H2HFixture[];
  schedule: ScheduleView | null;
  xi: { home: XiTeamView | null; away: XiTeamView | null };
  context: ContextView | null;
}

export interface CostSummary {
  provider: string;
  usedToday: number;
  estimatedPlanned: number;
  knownRemaining: number | null;
  reserve: number;
  cacheHits: number;
  realRequests: number;
  blockedRequests: number;
  monetaryCostGbp: number;
  status: string;
}

export interface ChampionStatus {
  availability: "CHAMPION_AVAILABLE" | "NO_CHAMPION";
  reason: string;
}

export interface DecisionRunSummary {
  reportDate: string;
  asOf: string;
  mode: string;
  productionStatus: string;
  universeCount: number;
  candidateCount: number;
  actionableCount: number;
  primaryCount: number;
}

export interface SystemStatus {
  databaseState: DatabaseState;
  latestMigration: string | null;
  storage: { bytes: number | null; usedPercent: number | null; measuredAt: string | null };
}

export interface ProspectiveStageCoverage {
  stage: string;
  observations: number;
  valid: number;
  evaluated: number;
  skipped: number;
  missingEvidence: number;
  quotaBlocked: number;
}

export interface ProspectivePerformance {
  status: "NO_EVIDENCE" | "AWAITING_OUTCOMES" | "INSUFFICIENT_EVIDENCE" | "DESCRIPTIVE_EVIDENCE_AVAILABLE";
  champion: "NONE" | "AVAILABLE";
  evidenceSource: "PROSPECTIVE_SHADOW";
  evidenceWindow: { earliest: string | null; latest: string | null };
  counts: { captured: number; outcomeAvailable: number; evaluable: number; metricEligible: number; pending: number; excluded: number };
  limitations: string[];
  sampleState: string;
  observations: number;
  validObservations: number;
  completedFixtures: number;
  evaluatedObservations: number;
  headlineEvaluations: number;
  calibrationMinimum: number;
  calibration: {
    state: string;
    oneXTwoEce: number | null;
    bttsEce: number | null;
    overEce: number | null;
  };
  properScoring: {
    oneXTwoLogLoss: number | null;
    oneXTwoBrier: number | null;
    oneXTwoRps: number | null;
    bttsLogLoss: number | null;
    bttsBrier: number | null;
    overLogLoss: number | null;
    overBrier: number | null;
    scorelineNll: number | null;
  };
  modelEvidence: {
    teamSpecific: number;
    pooled: number;
    matched: number;
  };
  stages: ProspectiveStageCoverage[];
  skipReasons: {
    funnelStep: string;
    reason: string;
    count: number;
  }[];
  models: {
    artifact: string;
    role: string;
    stage: string;
    matchedSamples: number;
    logLoss: number | null;
    brier: number | null;
    rps: number | null;
    bttsLogLoss: number | null;
    bttsBrier: number | null;
    overLogLoss: number | null;
    overBrier: number | null;
    scorelineNll: number | null;
    dataClass: string;
    route: string;
    status: string;
  }[];
  market: {
    evaluatedObservations: number;
    comparisons: number;
    realizedWins: number;
  };
  edgeBins: {
    bin: string;
    sampleCount: number;
    realizedWins: number;
  }[];
  slices: {
    dimension: string;
    value: string;
    sampleCount: number;
    logLoss: number | null;
    brier: number | null;
    rps: number | null;
  }[];
  recent: {
    fixtureId: string;
    fixtureLabel: string;
    stage: string;
    artifact: string;
    evaluatedAt: string;
    valid: boolean;
  }[];
  cost: {
    provider: string;
    stage: string | null;
    requests: number;
    units: number;
    cacheHits: number;
    blocked: number;
    monetaryCostGbp: number;
  }[];
}
