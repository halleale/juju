export type League = 'nfl' | 'nba' | 'ncaab';

export type Offer = {
  bookKey?: string;
  selection?: string;
  line?: number;
  odds?: number;
  capturedAt?: string;
  providerUpdatedAt?: string;
};

export type Citation = {
  claim: string;
  sourceUrl: string;
  observedAt?: string;
};

export type Reasoning = {
  mode: string;
  thesis: string;
  countercase: string;
  invalidators: string[];
  citations: Citation[];
};

export type NextCheck = {
  kind: string;
  detail: string;
  status?: string;
  player?: string;
  teams?: string[];
  sourceUrl?: string;
};

export type Game = {
  decisionKey: string;
  eventId: string;
  league: League;
  home: string;
  away: string;
  kickoff: string;
  savedAt: string;
  sourceUrl?: string;
  verdictLabel: string;
  researchStatus: string;
  featuredOffer?: Offer | null;
  offers: Offer[];
  moves?: Array<Record<string, unknown>>;
  evidence?: Array<Record<string, unknown>>;
  gaps?: string[];
  writeup?: Array<{ title: string; text: string; sources: string[] }>;
  reasoning?: Reasoning;
  nextCheck?: NextCheck;
  basketballResearch?: Record<string, { status?: string; detail?: string; sourceUrl?: string }>;
  shadowLeanStatus?: string;
  shadow?: { status?: string; reason?: string; publishPicks?: boolean } | null;
  collegeNote?: Array<{ title: string; text: string; sources: string[] }>;
};

export type SlateResponse = {
  generatedAt: string;
  recommendationsEnabled: boolean;
  demoFixtures: boolean;
  message: string;
  leagues: Record<string, {
    league: League;
    title: string;
    games: Game[];
    coverage: {
      marketSnapshotStatus: string;
      marketSnapshotAt: string | null;
      upcomingBriefs: number;
      withVerifiedContext: number;
      marketOnly: number;
    };
    marketSnapshotStatus: string;
    marketSnapshotAt: string | null;
  }>;
};

export type AskResponse = {
  answer: string;
  citations: Citation[];
  recommendationsEnabled: boolean;
  demoFixtures: boolean;
};

export type PerformanceResponse = {
  generatedAt: string;
  leagues: Record<string, {
    league: string;
    gradedDecisions: number;
    gradedOffers: number;
    covers: number;
    losses: number;
    pushes: number;
    coverRateExcludingPush: number | null;
    meanClv: number | null;
    clvSamples: number;
    shadowEvaluated: number;
    note: string;
    byBetType: Record<string, { covers: number; losses: number; pushes: number }>;
  }>;
  postmortem: { patterns?: Record<string, number>; misses?: unknown[]; note?: string } | null;
  proposal: { version?: string; status?: string; autoApplied?: boolean; changes?: Array<{ proposal: string; league: string }> } | null;
  ops: {
    healthy: boolean;
    alerts: Array<{ kind: string; league?: string; detail: string }>;
    receipts: Array<{ league: string; marketSnapshotStatus: string; ungradedFinals: number }>;
    worker: { status?: string };
  };
};
