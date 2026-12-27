import { describe, expect, it } from 'vitest';
import { gameSignal, parseWatchlist, pickSummary, relativeAge, relevantGames, watchId } from './ux';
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

describe('pick presentation', () => {
  const now = Date.parse('2026-12-26T12:00:00Z');
  const published: Game = {...base, publishPicks:true, recommendationsEnabled:true,
    pick:{tier:'PLAY',label:'PLAY',market:'Spread',modelValidated:true,recommendationsEnabled:true,
      selection:'Away',line:3.5,odds:-110,bookKey:'fanduel'}};
  it('never infers picks from saved odds, research labels, or shadow output', () => {
    expect(pickSummary({...base,featuredOffer:{selection:'Home',line:-3.5,odds:-110},verdictLabel:'PLAY',shadowLeanStatus:'test_lean'},true,now).title).toBe('No published pick');
    expect(pickSummary({...published,recommendationsEnabled:false},true,now).title).toBe('No published pick');
    expect(pickSummary({...published,publishPicks:false},true,now).title).toBe('No published pick');
    expect(pickSummary(published,false,now).title).toBe('No published pick');
    expect(pickSummary({...published,pick:{...published.pick!,modelValidated:false}},true,now).title).toBe('No published pick');
    expect(pickSummary({...published,pick:{...published.pick!,recommendationsEnabled:false}},true,now).title).toBe('No published pick');
    expect(pickSummary({...published,kickoff:'2026-12-25T18:00:00Z'},true,now).title).toBe('No published pick');
  });
  it('requires an exact matchup side, market, line, price and book', () => {
    for (const invalid of [{selection:'Other team'},{line:null},{odds:null},{odds:0},{bookKey:''},{market:'Total'}]) {
      expect(pickSummary({...published,pick:{...published.pick!,...invalid}},true,now).title).toBe('No published pick');
    }
    expect(pickSummary(published,true,now)).toMatchObject({title:'Away +3.5',price:'Pick · Spread · -110 · FanDuel',status:'play'});
    expect(pickSummary({...published,pick:{...published.pick!,tier:'LEAN'}},true,now).status).toBe('lean');
    expect(pickSummary({...published,pick:{...published.pick!,tier:'PASS'}},true,now).title).toBe('Pass · no bet');
    expect(pickSummary({...published,scheduleOnly:true},true,now).status).toBe('pending');
    expect(pickSummary({...published,sample:true},true,now).title).toBe('Sample only');
  });
});
