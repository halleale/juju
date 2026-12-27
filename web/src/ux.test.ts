import { describe, expect, it } from 'vitest';
import { gameSignal, parseWatchlist, relativeAge, relevantGames, watchId } from './ux';
import type { Game } from './types';
const base: Game = { decisionKey: 'a', eventId: 'x', league: 'nfl', home: 'Home', away: 'Away', kickoff: '2026-12-26T18:00:00Z', savedAt: '2026-12-26T10:00:00Z', researchStatus: 'sourced', verdictLabel: 'Research only', offers: [] };
describe('research UI', () => {
  it('does not promote samples or past games into daily research', () => {
    const changed = {...base, latestReeval: {diff: {flipped: true}}};
    expect(relevantGames([changed, {...changed, sample: true}, {...changed, kickoff: '2026-12-25T18:00:00Z'}], '2026-12-26T12:00:00Z')).toEqual([changed]);
    expect(gameSignal({...changed, sample: true}).label).toBe('Sample');
  });
  it('shows missing timestamps and neutral coverage, never a pick', () => {
    expect(relativeAge('bad')).toBe('Time unavailable');
    expect(relativeAge('2026-12-26T10:00:00Z', Date.parse('2026-12-26T10:23:00Z'))).toBe('23m ago');
    expect(gameSignal(base).label).toBe('Research available');
    expect(gameSignal({...base,scheduleOnly:true}).label).toBe('Research pending');
    expect(gameSignal({...base,researchStatus:'market_only'}).label).toBe('Market data only');
  });
  it('tolerates corrupt local storage and deduplicates watch IDs', () => {
    expect(parseWatchlist('{')).toEqual([]);
    expect(parseWatchlist('["nfl:x",null,"nfl:x"]')).toEqual([watchId('nfl','x')]);
  });
});
