import type { Game, FeedEvent } from './types';
import { formatLine, formatOdds } from './format';

export const WATCH_KEY = 'juju.watchlist.v1';
export const watchId = (league: string, eventId: string) => `${league}:${eventId}`;
export function parseWatchlist(raw: string | null): string[] {
  try { const value: unknown = JSON.parse(raw || '[]'); return Array.isArray(value) ? [...new Set(value.filter((x): x is string => typeof x === 'string'))] : []; } catch { return []; }
}
export function relativeAge(timestamp?: string | null, now = Date.now()): string {
  const at = Date.parse(timestamp || '');
  if (!Number.isFinite(at) || at > now) return 'Time unavailable';
  const minutes = Math.floor((now - at) / 60000);
  if (minutes < 1) return 'Just now';
  if (minutes < 60) return `${minutes}m ago`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)}h ago`;
  return `${Math.floor(minutes / 1440)}d ago`;
}
export function gameSignal(game: Game): { label: string; tone: 'neutral' | 'info' | 'warning'; priority: number } {
  if (game.scheduleOnly && !game.sample) return {label:'Research pending',tone:'neutral',priority:0};
  if (game.sample) return { label: 'Sample', tone: 'neutral', priority: 0 };
  if (game.nextCheck && game.nextCheck.status !== 'resolved' && game.nextCheck.status !== 'closed') return { label: 'Follow-up pending', tone: 'warning', priority: 3 };
  if (game.latestReeval?.diff?.flipped) return { label: 'Research changed', tone: 'info', priority: 4 };
  const market = game.currentMarket?.state === 'observed' ? game.currentMarket : game.marketAnalysis;
  if (market?.state === 'observed' && Math.abs(market.consensus?.lineMove ?? 0) > 0) return { label: 'Saved line movement', tone: 'info', priority: 2 };
  return { label: game.researchStatus === 'sourced' ? 'Research available' : game.researchStatus === 'partial' ? 'Partial research' : 'Market data only', tone: 'neutral', priority: 0 };
}
export function relevantGames(games: Game[], now: string): Game[] {
  const at = Date.parse(now);
  return games.filter(g => !g.sample && Date.parse(g.kickoff) > at && gameSignal(g).priority > 0)
    .sort((a,b) => gameSignal(b).priority - gameSignal(a).priority || Date.parse(a.kickoff) - Date.parse(b.kickoff));
}
export function feedLabel(event: FeedEvent): string {
  const value = event.kind.replaceAll('_', ' ');
  return value.charAt(0).toUpperCase() + value.slice(1);
}
export function bookLabel(book?: string): string {
  const names: Record<string,string> = { draftkings: 'DraftKings', fanduel: 'FanDuel', betmgm: 'BetMGM', caesars: 'Caesars', pinnacle: 'Pinnacle', betonlineag: 'BetOnline', espnbet: 'ESPN BET', fanatics: 'Fanatics', pointsbetus: 'PointsBet' };
  return book ? names[book] || book.replaceAll('_', ' ') : 'No saved book';
}


/** Presentation only. Neither saved offers nor unpublished/shadow model output is a pick. */
export type PickSummary = { title: string; detail: string; price?: string; status: 'pending' | 'unpublished' | 'pass' | 'play' | 'lean' };
export function pickSummary(game: Game, enabled = true, now = Date.now()): PickSummary {
  if (game.sample) return {title:'Sample only',detail:'Illustrative data, not a published pick.',status:'unpublished'};
  if (game.scheduleOnly) return {title:'Research pending',detail:'No evaluated pick or verified quote yet.',status:'pending'};
  const pick = game.pick;
  const unpublished: PickSummary = {title:'No published pick',detail:'A validated recommendation is not available. Saved odds are market information, not a pick.',status:'unpublished'};
  if (!enabled || game.publishPicks !== true || game.recommendationsEnabled !== true || pick?.modelValidated !== true ||
      pick.recommendationsEnabled !== true || !Number.isFinite(Date.parse(game.kickoff)) || Date.parse(game.kickoff) <= now) return unpublished;
  if (pick.tier === 'PASS') return {title:'Pass · no bet',detail:pick.why || 'The evaluated matchup did not qualify.',status:'pass'};
  // The current contract is spread-only. Fail closed for an unknown market or incomplete quote.
  if ((pick.tier !== 'PLAY' && pick.tier !== 'LEAN') || pick.market !== 'Spread' ||
      (pick.selection !== game.home && pick.selection !== game.away) || typeof pick.line !== 'number' || !Number.isFinite(pick.line) ||
      typeof pick.odds !== 'number' || !Number.isFinite(pick.odds) || Math.abs(pick.odds) < 100 ||
      typeof pick.bookKey !== 'string' || !pick.bookKey.trim()) return unpublished;
  return {
    title: `${pick.selection} ${formatLine(pick.line)}`,
    price: `${pick.tier === 'PLAY' ? 'Pick' : 'Lean'} · Spread · ${formatOdds(pick.odds)} · ${bookLabel(pick.bookKey)}`,
    detail: pick.why || 'Saved recommendation. Verify the current line and price before relying on it.',
    status: pick.tier === 'PLAY' ? 'play' : 'lean',
  };
}
