export type League = 'nfl' | 'nba' | 'ncaab';

export type Offer = {
  bookKey?: string;
  selection?: string;
  line?: number;
  odds?: number;
  capturedAt?: string;
  providerUpdatedAt?: string;
};

type BriefItem = {detail:string; observedAt:string; sourceUrl:string};
export type GameBrief = {
  web: (BriefItem & {kind:'web'}) | null;
  move: (BriefItem & {
    kind:'price'|'spread'; original:Offer; observed:Offer;
    meaning:string; counterpoint:string; nextCheck:string;
  }) | null;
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

export type ResearchStep = {
  id: string;
  title: string;
  status: string;
};

export type InvalidationTrigger = {
  id: string;
  flips: string;
  condition: string;
  line?: number;
  player?: string;
};

export type Thesis = {
  stance: string;
  stanceReason?: string;
  bull: string;
  bear: string;
  devilsAdvocate: string;
  invalidationTriggers: InvalidationTrigger[];
};

export type MarketQuote = { line?: number; odds?: number; observedAt?: string; updatedAt?: string };
export type MarketAnalysis = {
  selection?: string;
  state: string;
  bookCount?: number;
  consensus?: { firstSavedLine?: number; currentLine?: number; lineMove?: number; completeThreeBook?: boolean };
  bestPrice?: { bookKey?: string; line?: number; odds?: number };
  steam?: { detected?: boolean; detail?: string };
  reverseLineMovement?: { detected?: boolean; detail?: string };
  keyNumbers?: { crossed?: number[]; sittingOn?: number[] };
  books?: Record<string, { latestSaved?: MarketQuote; firstSaved?: MarketQuote; transitions?: { toLine: number; toOdds: number; at: string }[] }>;
  detail?: string;
};

export type Sizing = {
  units: number;
  stake?: number;
  reason?: string;
  detail?: string;
  note?: string;
  correlatedWarning?: string | null;
};

export type TeamResult = {eventId:string;kickoff:string;opponent:string;points:number;allowed:number;historicalSpread?:number;historicalTotal?:number;ats?:'cover'|'loss'|'push';totalResult?:'over'|'under'|'push'};
export type TeamHistory = {
  state:'available'|'unavailable';season?:number;source?:string;sourceUrl?:string;
  observedAt?:string|null;coverageComplete:false;
  teams?: Record<'away'|'home',{name:string;totalSaved:number;games:TeamResult[]}>;
};

export type MarketUpdates = 'scheduled' | 'paused' | 'unavailable';
export type Game = {
  researchGap?: 'line_changed' | 'sources';
  researchWindowMinutes?: number | null;
  marketUpdates?: MarketUpdates;
  teamHistory?: TeamHistory;
  archiveHistory?: TeamHistory;
  forecastStatus?: {state:'waiting';opensAt:string;closesAt:string} |
    {state:'recorded';recordedAt:string;review?:{
      verdict:'lean'|'pass';selection:string;line:number;odds:number;bookKey:string;
      capturedAt:string;expiresAt:string;changed:boolean;cover:number;market:number;
      push:number;breakEven:number;threshold:number;
    }} | {state:'skipped';reason:string} | null;
  archiveForm?: Record<'home'|'away',{wins:number;through:string}>;
  decisionKey: string;
  sample?: boolean;
  eventId: string;
  league: League;
  home: string;
  away: string;
  kickoff: string;
  scheduleOnly?: boolean;
  seasonComparison?: Record<'away'|'home', {games:number; through:string; pace:number; adjustedNet:number}> &
    {observedAt:string; sourceUrl:string};
  scheduleContext?: {teams: {team:string;games:number;lastStart:string;netRating:number;pace:number}[];sourceUrl:string} | null;
  scheduleChanged?: boolean;
  scheduleSource?: string;
  savedAt: string;
  sourceUrl?: string;
  verdictLabel: string;
  recommendationsEnabled?: boolean;
  publishPicks?: boolean;
  researchStatus: string;
  brief?: GameBrief | null;
  featuredOffer?: Offer | null;
  offers: Offer[];
  moves?: Record<string, unknown>[];
  evidence?: Record<string, unknown>[];
  gaps?: string[];
  writeup?: { title: string; text: string; sources: string[] }[];
  reasoning?: Reasoning;
  nextCheck?: NextCheck;
  basketballResearch?: Record<string, { status?: string; detail?: string; sourceUrl?: string }>;
  shadowLeanStatus?: string;
  shadow?: { status?: string; reason?: string; publishPicks?: boolean } | null;
  collegeNote?: { title: string; text: string; sources: string[] }[];
  researchTrace?: { steps: ResearchStep[]; factorTags?: string[] };
  researchStance?: { label: string; reason?: string; note?: string };
  thesis?: Thesis;
  marketAnalysis?: MarketAnalysis;
  currentMarket?: MarketAnalysis;
  sharpFair?: {
    state: string;
    fairHomeProb?: number;
    fairAwayProb?: number;
    fairHomeLine?: number | null;
    bestUsOffer?: { bookKey?: string; selection?: string; line?: number; odds?: number } | null;
    edgeVsSharp?: number | null;
  };
  matchupDepth?: { coverage?: string; factors?: { id: string; status: string; detail: string; sourceUrl?: string; observedAt?: string; values?: Record<string, unknown> }[] };
  sizing?: Sizing;
  latestReeval?: { diff?: { previousStance?: string; currentStance?: string; flipped?: boolean }; trigger?: string; at?: string; availability?: {detail: string; sourceUrl?: string}[] };
  lessons?: { classification: string; subtype: string; lesson: string }[];
  sharpTotal?: Game['sharpFair'];
  webResearch?: {
    state: string;
    reason?: string;
    summary?: string;
    researchedAt?: string;
    verification?: string;
    injuries?: { detail: string; sourceUrl: string }[];
    situational?: { detail: string; sourceUrl: string }[];
    matchup?: { detail: string; sourceUrl: string }[];
    sources?: string[];
    marketCheck?: { pricedIn?: boolean | null; detail?: string };
  };
  pick?: {
    tier: 'PLAY' | 'LEAN' | 'PASS' | 'NOT_EVALUATED';
    market?: string;
    modelValidated?: boolean;
    recommendationsEnabled?: boolean;
    label: string;
    selection?: string;
    line?: number | null;
    odds?: number | null;
    bookKey?: string;
    edge?: number | null;
    coverProbability?: number | null;
    why?: string;
    countercase?: string;
    sources?: string[];
    researchState?: string;
  };
};

export type ScheduleCoverage = { state: string; observedAt: string | null; listedUpcoming: number | null; officialComplete: boolean; basis: string; source?: string; observedDays?: string[]; requestedDays?: string[]; observedUpcoming?: number; matchedExisting?: number; unmatchedScheduleOnly?: number; completeCoverageVerified?: boolean };

export type SlateResponse = {
  marketUpdates?: MarketUpdates;
  generatedAt: string;
  recommendationsEnabled: boolean;
  demoFixtures: boolean;
  message: string;
  exposure?: { dailyUnits: number; warnings: string[] };
  leagues: Record<string, {
    league: League;
    title: string;
    games: Game[];
    scheduleOnlyCount?: number;
    scheduleCoverage?: ScheduleCoverage;
    upcoming?: { eventId: string; home: string; away: string; kickoff: string; savedAt: string }[];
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
  oddsConfigured?: boolean;
  liveSnapshots?: boolean;
  webResearch?: { configured: boolean; state: string; reason?: string; detail?: string };
  oddsQuota?: {
    lastUpdatedAt: string | null;
    creditsRemaining: number | null;
    dailyReservedCredits: number;
    monthlyReservedCredits: number;
    dailyLimit: number;
    monthlyLimit: number;
  };
};

export type AskResponse = {
  answer: string;
  citations: Citation[];
  recommendationsEnabled: boolean;
  demoFixtures: boolean;
};

export type FeedEvent = {
  kind: string;
  trigger?: string;
  league?: string;
  eventId?: string;
  home?: string;
  away?: string;
  detail: string;
  generatedAt?: string;
  savedAt?: string;
  thesisDiff?: { previousStance?: string; currentStance?: string; flipped?: boolean };
};

export type FeedResponse = {
  generatedAt: string;
  events: FeedEvent[];
  ops: PerformanceResponse['ops'];
};

export type LearningResponse = {
  generatedAt: string;
  segments: Record<string, {
    league: string;
    gradedOffers: number;
    winRate: number | null;
    meanClv: number | null;
    roi: number | null;
    byMarket?: Record<string, { n: number }>;
    byEdgeBucket?: Record<string, number>;
    byResearchFactor?: Record<string, number>;
    prospective?: {
      protocol: string;
      registeredGames: number;
      forecastedGames: number;
      abstainedGames: number;
      pendingGrades: number;
      pushes: number;
      abstentionReasons: Record<string, number>;
      fixtureCoverage?: { observedGames: number; knownBeforeCutoffEnd: number; registeredBeforeStart: number;
        missingRegistration: number; lateDiscovery: number; ambiguousIdentity: number;
        registrationRate: number | null; historyLimitReached: boolean; officialComplete: boolean };
      models: { modelVersion: string; modelFingerprint?: string | null; samples: number; brier: number; marketBrier: number; logLoss: number; marketLogLoss: number;
        slateDays?: number; brierImprovement?: number; brierImprovement95?: [number, number] | null;
        logLossImprovement95?: [number, number] | null; uncertaintyStatus?: string;
        calibration?: { lower: number; upper: number; n: number; meanProbability: number | null; observedRate: number | null }[] }[];
      experimentFrozenGames?: number;
      featureDataset?: {frozenPackets:number; gradedPackets:number; gradedMarketOnlyPackets:number; factorCoverage:Record<string,Record<string,number>>; trainingReady:boolean};
      validationHistoryLimited?: boolean;
      ambiguousRegistrations?: number;
      invalidGrades?: number;
      duplicateGrades?: number;
      experiments?: { modelVersion: string; modelFingerprint: string; alternative: string; games: number;
        slateDays: number; alternativeBrier: number; primaryBrier: number; sportsbookBrier: number;
        alternativeLogLoss: number; primaryLogLoss: number; sportsbookLogLoss: number;
        alternativeImprovement: number; alternativeImprovement95: [number, number] | null;
        status: string }[];
      pushDiagnostics?: { modelVersion: string; modelFingerprint?: string | null; samples: number; expectedRate: number; observedRate: number; brier: number }[];
    };
    calibration?: { brier: number | null; marketBrier?: number | null; samples: number; validationStatus?: string; buckets?: {lo: number; hi: number; n: number; coverRate: number | null}[] };
  }>;
  headToHead: {
    champion: { version: string; samples: number; meanClv: number | null; brier: number | null; roi: number | null; winRate: number | null };
    challenger: { version: string; samples: number; meanClv: number | null; brier: number | null; roi: number | null; winRate: number | null; status?: string };
    minSamples: number;
    promotionEligible: boolean;
    promotionReason?: string;
  };
  lessons: { league: string; classification: string; subtype: string; lesson: string; home?: string; away?: string }[];
  promotions: { action?: string; at?: string }[];
};

export type BankrollResponse = {
  settings: {
    bankroll: number;
    unitSize: number;
    kellyFraction: number;
    maxDailyUnits: number;
    maxLeagueUnits: number;
    maxBetUnits: number;
  };
};

type ReviewCounts = Partial<Record<'cover'|'loss'|'push'|'pending'|'unverified',number>>;
export type ForecastHistory = Record<string,{
  counts:Record<'lean'|'pass',ReviewCounts>;
  total:number;
  excluded:number;
  signalCoverage?:{packets?:number; absences?:number; matchedAbsences?:number; rotationComparisons?:number;
    paceAndEfficiency?:number; quarterbackFlags?:number; quarterbackChanges?:number; quarterbacksOut?:number; windMatchups?:number};
  consensusTrial?:{games:number;slateDays:number;moved:number;reduced:number;version:string;promotionEligible:false;
    brier?:Record<'trial'|'current'|'market'|'quarter',number>};
  possessionReplay?:{games:number;retrospective:true;promotionEligible:false;
    trialBrier?:number;currentBrier?:number;marketBrier?:number};
  possessionTrial?:{games:number;version:string;promotionEligible:false;
    trialBrier?:number;currentBrier?:number;marketBrier?:number};
  comparison?:Partial<Record<'all'|'favorite'|'underdog'|'even',{
    games:number;covers:number;modelBrier:number;marketBrier:number;
  }>>;
  skipped:Record<string,number>;
  recent:{
    home:string;away:string;kickoff:string;selection:string;line:number;bookKey:string;odds:number;
    capturedAt:string;modelVersion:string;cover:number;market:number;push:number;
    verdict:'lean'|'pass';outcome:keyof ReviewCounts;homeScore?:number;awayScore?:number;
  }[];
}>;

export type PerformanceResponse = {
  forecastHistory?: ForecastHistory;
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
  proposal: { version?: string; status?: string; autoApplied?: boolean; changes?: { proposal: string; league: string }[] } | null;
  ops: {
    healthy: boolean;
    alerts: { kind: string; league?: string; detail: string }[];
    receipts: { league: string; marketSnapshotStatus: string; ungradedFinals: number; scheduleCoverage?: ScheduleCoverage }[];
    worker: { status?: string };
    workerHealth?: {state:string; healthy:boolean; ageSeconds:number|null; collectionHeld:boolean};
    budgetHealth?: {odds:{dailyReservedCredits:number;dailyLimit:number;monthlyReservedCredits:number;monthlyLimit:number;reconciledUsed:number|null;reconciledLimit:number|null;pendingClaims:number};
      ai:{accountedMicros:number|null;capMicros:number|null;pendingClaims:number}};
  };
  learning?: LearningResponse;
  feed?: FeedEvent[];
};
