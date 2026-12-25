import type { AskResponse, Game, League, PerformanceResponse, SlateResponse } from './types';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export function loadSlate(league?: League): Promise<SlateResponse> {
  const query = league ? `?league=${league}` : '';
  return request<SlateResponse>(`/api/slate${query}`);
}

export function loadGame(league: League, eventId: string): Promise<Game> {
  return request<Game>(`/api/games/${league}/${encodeURIComponent(eventId)}`);
}

export function askJuju(question: string, league?: League, eventId?: string): Promise<AskResponse> {
  return request<AskResponse>('/api/ask', {
    method: 'POST',
    body: JSON.stringify({ question, league, eventId }),
  });
}

export function loadPerformance(): Promise<PerformanceResponse> {
  return request<PerformanceResponse>('/api/performance');
}

export function login(username: string, password: string): Promise<{ username: string }> {
  return request('/api/auth/login', { method: 'POST', body: JSON.stringify({ username, password }) });
}

export function authStatus(): Promise<{ loginEnabled: boolean; loopbackDev: boolean }> {
  return request('/api/auth/status');
}
