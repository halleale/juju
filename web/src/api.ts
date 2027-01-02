import type {
  AskResponse, BankrollResponse, FeedResponse, Game, League, LearningResponse, PerformanceResponse, SlateResponse,
} from './types';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 25_000);
  try {
    const response = await fetch(path, {
      signal: controller.signal,
      credentials: 'include',
      headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
      ...init,
    });
    const detail = await response.text();
    if (!response.ok) throw Object.assign(new Error(readableError(detail, response.status)), {status:response.status});
    try {
      return JSON.parse(detail) as T;
    } catch {
      throw new Error('The research API returned a page instead of data.');
    }
  } catch (error) {
    if (controller.signal.aborted) throw new Error('Loading is taking too long. Try refreshing the view.');
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

export function loadSlate(league?: League): Promise<SlateResponse> {
  const query = league ? `?league=${league}` : '';
  return request<SlateResponse>(`/api/slate${query}`);
}

export function loadSlateSummary(): Promise<SlateResponse> {
  return request<SlateResponse>('/api/slate?summary=1');
}

export function loadGame(league: League, eventId: string): Promise<Game> {
  return request<Game>(`/api/games/${league}/${encodeURIComponent(eventId)}`);
}

export function askJuju(question: string, league?: League, eventId?: string): Promise<AskResponse & Partial<ChatHistory>> {
  return request<AskResponse & Partial<ChatHistory>>('/api/ask', {
    method: 'POST',
    body: JSON.stringify({ question, league, eventId, remember: true }),
  });
}

export function loadPerformance(): Promise<PerformanceResponse> {
  return request<PerformanceResponse>('/api/performance');
}

export function loadFeed(): Promise<FeedResponse> {
  return request<FeedResponse>('/api/feed');
}

export function loadLearning(): Promise<LearningResponse> {
  return request<LearningResponse>('/api/learning');
}

export function loadBankroll(): Promise<BankrollResponse> {
  return request<BankrollResponse>('/api/bankroll');
}

export function saveBankroll(settings: Partial<BankrollResponse['settings']>): Promise<BankrollResponse> {
  return request<BankrollResponse>('/api/bankroll', { method: 'POST', body: JSON.stringify(settings) });
}

export function promoteChallenger(challengerVersion: string): Promise<{ ok: boolean; reason?: string }> {
  return request('/api/learning/promote', {
    method: 'POST',
    body: JSON.stringify({ challengerVersion, confirm: true }),
  });
}

export function rollbackChampion(): Promise<{ ok: boolean; reason?: string }> {
  return request('/api/learning/rollback', {
    method: 'POST',
    body: JSON.stringify({ confirm: true }),
  });
}

export function login(username: string, password: string): Promise<{ username: string }> {
  return request('/api/auth/login', { method: 'POST', body: JSON.stringify({ username, password }) });
}

export function requestEmailCode(email: string): Promise<{ ok: boolean }> {
  return request('/api/auth/email/request', { method: 'POST', body: JSON.stringify({ email }) });
}

export function exchangeEmailLink(accessToken: string): Promise<{ username: string }> {
  return request('/api/auth/email/link', { method: 'POST', body: JSON.stringify({ accessToken }) });
}

export function passwordLogin(email: string, password: string): Promise<{username:string}> {
  return request('/api/auth/password/login',{method:'POST',body:JSON.stringify({email,password})});
}

export function requestPasswordReset(email: string): Promise<{ok:boolean}> {
  return request('/api/auth/password/request',{method:'POST',body:JSON.stringify({email})});
}

export function setAccountPassword(password:string, inviteAccessToken?:string):Promise<{ok:boolean}> {
  return request('/api/auth/password/complete',{method:'POST',body:JSON.stringify({password,inviteAccessToken})});
}

export function logout(): Promise<{ ok: boolean }> {
  return request('/api/auth/logout', { method: 'POST' });
}

export function authStatus(): Promise<{
  loginEnabled: boolean;
  emailLoginEnabled?: boolean;
  googleLoginEnabled?: boolean;
  passwordLoginEnabled?: boolean;
  passwordRecoveryPending?: boolean;
  emailLoginRequired?: boolean;
  loopbackDev: boolean;
  hostedSignIn?: boolean;
  viewerName?: string | null;
  viewerSimulated?: boolean;
}> {
  return request('/api/auth/status');
}

export function readableError(detail: string, status: number): string {
  try {
    const parsed = JSON.parse(detail) as { reason?: string; detail?: string };
    if (parsed.reason === 'sample_or_metric_guard') {
      return 'Promotion blocked: the challenger does not yet beat the champion on enough graded samples.';
    }
    if (parsed.reason === 'confirmation_required') return 'Confirmation is required before this change is applied.';
    if (parsed.reason === 'no_prior_champion') return 'No earlier champion is stored, so rollback is unavailable.';
    if (parsed.reason) return parsed.reason.replaceAll('_', ' ');
    if (parsed.detail) return parsed.detail;
  } catch {
    // Fall through to the raw body when the API did not return JSON.
  }
  return detail || `Request failed (${status})`;
}

export type ChatHistory = { memoryEnabled: boolean; turns: {question:string; reply:AskResponse}[] };
export function loadChat(league?: League, eventId?: string): Promise<ChatHistory> {
  const params = new URLSearchParams();
  if (league) params.set('league',league);
  if (eventId) params.set('eventId',eventId);
  return request('/api/ask/history?'+params);
}
export function clearChat(league?: League,eventId?: string): Promise<ChatHistory> {
  return request('/api/ask/clear',{method:'POST',body:JSON.stringify({league,eventId})});
}
export function loadPushConfig(): Promise<{enabled:boolean;publicKey:string|null}> {
  return request('/api/push/config');
}
export function subscribePush(subscription: PushSubscriptionJSON, watched: string[], topics:string[]): Promise<{ok:boolean}> {
  return request('/api/push/subscribe',{method:'POST',body:JSON.stringify({subscription,watched,topics})});
}
export function syncPush(endpoint:string, watched:string[], topics:string[]): Promise<{ok:boolean}> {
  return request('/api/push/watches',{method:'POST',body:JSON.stringify({endpoint,watched,topics})});
}
export function unsubscribePush(endpoint:string): Promise<{ok:boolean}> {
  return request('/api/push/unsubscribe',{method:'POST',body:JSON.stringify({endpoint})});
}

