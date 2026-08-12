export type DatabaseState = "CONNECTED" | "NOT_CONFIGURED" | "UNAVAILABLE";

export interface DataEnvelope<T> {
  data: T;
  databaseState: DatabaseState;
  message: string | null;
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
  whState: string;
  marketFreshness: string | null;
  decisionState: string;
  decisionMode: string | null;
  reasonCodes: string[];
  feq: number | null;
  baq: number | null;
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
}

export interface MarketView {
  id: string;
  fixtureId: string;
  fixtureLabel: string;
  kickoffAt: string;
  market: string;
  completionState: string;
  evidenceState: string;
  freshnessState: string;
  qualityState: string;
  sourceProvider: string;
  overround: number | null;
  fairProbabilities: Record<string, number> | null;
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

export interface DecisionView {
  id: string;
  fixtureId: string;
  fixtureLabel: string;
  kickoffAt: string;
  market: string;
  outcome: string;
  mode: string;
  state: string;
  reasonCodes: string[];
  robustnessTier: string;
  feq: number | null;
  baq: number;
  primary: boolean;
  rank: number | null;
  policyVersion: string;
  decidedAt: string;
  previousDecisionId: string | null;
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

export interface FixtureDetail {
  fixture: DailyFixture & {
    homeTeamId: string;
    awayTeamId: string;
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
  xi: { home: XiTeamView | null; away: XiTeamView | null };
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

export interface SystemStatus {
  databaseState: DatabaseState;
  latestMigration: string | null;
  latestFixtureAt: string | null;
  latestHistoricalEvidenceAt: string | null;
  latestQuoteAt: string | null;
  storage: {
    bytes: number;
    budgetBytes: number;
    usedPercent: number;
    measuredAt: string | null;
    largestTables: { table: string; bytes: number }[];
  };
  champion: ChampionStatus;
  m10: {
    playerImpactSnapshots: number;
    expectedXiSnapshots: number;
    confirmedXiSnapshots: number;
    latestXiEvidenceAt: string | null;
  };
}
