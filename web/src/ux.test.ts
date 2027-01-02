import { describe, expect, it } from 'vitest';
import { seasonSummary, hasWebReport, todaySections, rankedPicks, forecastExplanation, formRecord, hasResearch, researchTiming, discoverResearch, matchupComparisons, gameSignal, parseWatchlist, pickSummary, relativeAge, relevantGames, watchId } from './ux';
import type { Game } from './types';
const base: Game = { decisionKey: 'a', eventId: 'x', league: 'nfl', home: 'Home', away: 'Away', kickoff: '2026-12-26T18:00:00Z', savedAt: '2026-12-26T10:00:00Z', researchStatus: 'sourced', verdictLabel: 'Research only', offers: [] };
describe('research UI', () => {
  it('explains the private check without exposing a recommendation', () => {
    const game:Game={...base,marketUpdates:'scheduled',forecastStatus:{state:'waiting',
      opensAt:'2026-12-26T16:45:00Z',closesAt:'2026-12-26T17:00:00Z'}};
    const at=Date.parse('2026-12-26T16:45:00Z');
    expect(forecastExplanation(game,at-1)).toContain('window opens');
    expect(forecastExplanation(game,at)).toContain('open until');
    expect(forecastExplanation(game,at+901000)).toContain('window closed');
    expect(forecastExplanation({...game,marketUpdates:'paused'},at)).toContain('unconfirmed');
    expect(forecastExplanation({...game,sample:true},at)).toBeNull();
    expect(forecastExplanation({...game,forecastStatus:{state:'skipped',reason:'Missing spread.'}},at)).toContain('Missing spread');
    const recorded:Game={...game,forecastStatus:{state:'recorded',recordedAt:new Date(at).toISOString()}};
    expect(forecastExplanation(recorded,at)).toContain('Private forecast saved');
    expect(pickSummary(recorded,true,at).status).toBe('unpublished');
  });
  it('shows team form as historical context without suggesting a pick', () => {
    const through='2026-12-19T18:00:00Z';
    const g={...base,archiveForm:{away:{wins:3,through},home:{wins:0,through}}};
    expect(formRecord(g,'away')).toBe('3–2');
    expect(formRecord(g,'home')).toBe('0–5');
    expect(hasResearch(g)).toBe(true);
    expect(gameSignal(g).label).toBe('Team results');
    expect(pickSummary(g).status).toBe('unpublished');
    expect(formRecord({...g,scheduleOnly:true},'away')).toBeNull();
    expect(formRecord({...g,kickoff:through},'away')).toBeNull();
  });
  it('shows worker-reported timing only for eligible upcoming games missing research', () => {
    const game = {...base, researchWindowMinutes:165};
    const tip = Date.parse(game.kickoff);
    const before = tip - 166*60000;
    expect(researchTiming(game,before)).toContain('window opens');
    expect(researchTiming(game,tip-165*60000)).toContain('window open ·');
    expect(researchTiming(game,tip-9*60000)).toContain('window closed');
    expect(researchTiming(game,tip)).toBeNull();
    expect(researchTiming({...game,researchGap:'line_changed'},tip-60000)).toContain('spread moved');
    expect(researchTiming({...game,researchGap:'sources'},tip-60000)).toContain('usable sources');
    expect(researchTiming({...game,researchGap:'sources',scheduleChanged:true},tip-60000)).toBeNull();
    for(const change of [{sample:true},{scheduleOnly:true},{marketUpdates:'paused' as const},
        {researchWindowMinutes:null},{webResearch:{state:'stale'}},{webResearch:{state:'live'}}]) {
      expect(researchTiming({...game,...change},before)).toBeNull();
    }
  });
  it('does not promote samples or past games into daily research', () => {
    const changed = {...base, latestReeval: {diff: {flipped: true}}};
    expect(relevantGames([changed, {...changed, sample: true}, {...changed, kickoff: '2026-12-25T18:00:00Z'}], '2026-12-26T12:00:00Z')).toEqual([changed]);
    expect(gameSignal({...changed, sample: true}).label).toBe('Sample');
  });
  it('shows missing timestamps and neutral coverage, never a pick', () => {
    expect(relativeAge('bad')).toBe('Time unavailable');
    expect(relativeAge('2026-12-26T10:00:00Z', Date.parse('2026-12-26T10:23:00Z'))).toBe('23m ago');
    expect(gameSignal(base).label).toBe('Research available');
    expect(gameSignal({...base,scheduleOnly:true}).label).toBe('Schedule only');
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
    offers:[{selection:'Away',line:3.5,odds:-110,bookKey:'fanduel',capturedAt:new Date(now).toISOString()}],
    pick:{tier:'PLAY',label:'PLAY',market:'Spread',modelValidated:true,recommendationsEnabled:true,
      selection:'Away',line:3.5,odds:-110,bookKey:'fanduel',coverProbability:.55,why:'Reason',countercase:'Risk'}};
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

describe('discovery and sourced comparisons',()=>{
  const now=Date.parse('2026-12-26T12:00:00Z');
  it('ranks followed games then sourced context, excludes past, pending, future-date and samples',()=>{
    const partial={...base,eventId:'partial',researchStatus:'partial'};
    const items=[base,partial,{...base,eventId:'sample',sample:true},{...base,eventId:'pending',scheduleOnly:true},
      {...base,eventId:'past',kickoff:'2026-12-26T11:00:00Z'},{...base,eventId:'tomorrow',kickoff:'2026-12-27T06:00:00Z'},
      {...base,eventId:'market',researchStatus:'market_only'},base];
    expect(discoverResearch(items,['nfl:partial'],now,'2026-12-26').map(g=>g.eventId)).toEqual(['partial','x']);
    expect(discoverResearch(items,[],now,'2026-12-26',1)).toEqual([base]);
  });
  it('only shows verified numeric pairs with pregame source timestamps',()=>{
    const factor={id:'nfl_matchup_efficiency',status:'verified',detail:'Saved',sourceUrl:'https://example.invalid',observedAt:'2026-12-26T10:00:00Z',
      values:{away:{passOff:0.1,passAllowed:-0.2,sackTakenRate:0.05},home:{passOff:0.2,passAllowed:0.3,sackTakenRate:0.1}}};
    const game={...base,matchupDepth:{factors:[factor]}};
    expect(matchupComparisons(game,now)).toMatchObject([{label:'Adjusted passing EPA / dropback',away:0.1,home:0.2},{label:'Adjusted passing EPA allowed',away:-0.2,home:0.3},{label:'Sack rate taken',away:5,home:10}]);
    for(const bad of [{status:'partial'},{sourceUrl:''},{observedAt:'2026-12-26T13:00:00Z'},{values:{away:{passOff:0.1},home:{}}}]){
      expect(matchupComparisons({...game,matchupDepth:{factors:[{...factor,...bad}]}},now)).toEqual([]);
    }
    expect(matchupComparisons({...game,sample:true},now)).toEqual([]);
  });
  it('handles sourced basketball metrics without inventing missing values',()=>{
    const shared={status:'verified',detail:'Saved',sourceUrl:'https://example.invalid',observedAt:'2026-12-26T10:00:00Z'};
    expect(matchupComparisons({...base,league:'nba',matchupDepth:{factors:[{...shared,id:'nba_pace_net',values:{away:{pace:99,netRating:-3},home:{pace:101,netRating:5}}}]}},now)).toMatchObject([{label:'Pace',away:99,home:101},{label:'Net rating',away:-3,home:5}]);
    expect(matchupComparisons({...base,league:'ncaab',matchupDepth:{factors:[{...shared,id:'ncaab_efficiency',values:{away:3,home:9}}]}},now)).toMatchObject([{label:'Adjusted efficiency margin',away:3,home:9}]);
  });
});

describe('saved research highlights', () => {
  it('includes a cited report on a market-only game while preserving watchlist priority', () => {
    const now = Date.parse('2026-12-26T12:00:00Z');
    const linked: Game = {...base, eventId:'linked', researchStatus:'market_only',
      brief:{web:{kind:'web',sourceUrl:'https://example.org',detail:'A cited note.',observedAt:base.savedAt},move:null}};
    expect(discoverResearch([base, linked],[],now,'2026-12-26')).toEqual([linked,base]);
    expect(discoverResearch([base, linked],['nfl:x'],now,'2026-12-26')).toEqual([base,linked]);
    expect(gameSignal(linked).label).toBe('AI research');
    expect(pickSummary(linked,true,now).status).toBe('unpublished');
  });
});

describe('picks board',()=>{
  const capturedAt='2026-12-26T17:00:00Z';
  const now=Date.parse(capturedAt);
  const offer={selection:'Away',bookKey:'fanduel',line:3.5,odds:-110,capturedAt};
  const pick={...offer,tier:'PLAY',label:'Play',market:'Spread',modelValidated:true,
    recommendationsEnabled:true,coverProbability:.55,why:'Reason',countercase:'Risk'} as const;
  const game:Game={...base,publishPicks:true,recommendationsEnabled:true,offers:[offer],pick};
  it('expires cards and details at the same boundary as the board',()=>{
    expect(pickSummary(game,true,now+300000).status).toBe('play');
    for(const at of [now-1,now+300001,NaN]) expect(pickSummary(game,true,at).status).toBe('unpublished');
    for(const row of [{...game,offers:[offer,offer]}, {...game,marketUpdates:'paused' as const},
      {...game,currentMarket:{state:'observed',selection:'Away',books:{fanduel:{latestSaved:{
        observedAt:new Date(now+50).toISOString(),line:3.5,odds:-120}}}}}]) {
      expect(pickSummary(row,true,now+100).status).toBe('unpublished');
      expect(rankedPicks([row],true,now+100)).toEqual([]);
    }
  });
  it('never relabels overflow picks as research on Today',()=>{
    const slate=Array.from({length:4},(_,i)=>({...game,eventId:String(i)}));
    expect(rankedPicks(slate,true,now)).toHaveLength(4);
    const groups=todaySections(slate,['nfl:3'],now,'2026-12-26',true);
    expect(groups).toHaveLength(1);
    expect(groups[0].published).toBe(true);
    expect(groups[0].games).toHaveLength(3);
  });
  it('orders by tier then probability',()=>{
    const games:Game[]=[game,{...game,eventId:'y',pick:{...pick,tier:'LEAN',coverProbability:.6}},
      {...game,eventId:'z',pick:{...pick,coverProbability:.57}}];
    expect(rankedPicks(games,true,now).map(row=>row.game.eventId)).toEqual(['z','x','y']);
  });
  it('rejects drafts, duplicates, changed games, incomplete reasoning and mismatched quotes',()=>{
    expect(rankedPicks([game],false,now)).toEqual([]);
    expect(rankedPicks([game,game],true,now)).toEqual([]);
    const invalid:Game[]=[{...game,publishPicks:false},{...game,scheduleChanged:true},
      {...game,pick:{...pick,coverProbability:undefined}},{...game,pick:{...pick,countercase:''}},
      {...game,offers:[{...offer,bookKey:'other'}]},{...game,offers:[{...offer,odds:-115}]}];
    for(const row of invalid) expect(rankedPicks([row],true,now)).toEqual([]);
    for(const at of [now-1,now+300001]) expect(rankedPicks([game],true,at)).toEqual([]);
  });
});

describe('Today',()=>{
  const now=Date.parse('2026-12-26T16:00:00Z');
  const day='2026-12-26';
  const web={kind:'web' as const,observedAt:base.savedAt,detail:'Report',sourceUrl:'https://example.org'};
  const report={...base,brief:{web,move:null}};
  const pending={...base,eventId:'next',scheduleOnly:true};
  it('prioritizes followed games and avoids duplicate cards',()=>{
    const rows=todaySections([base,report,pending],['nfl:x'],now,day,false);
    expect(rows.map(r=>r.title)).toEqual(['Following']);
    expect(rows[0].games).toEqual([report]);
  });
  it('falls back to upcoming games without implying a recommendation',()=>{
    const rows=todaySections([pending,{...base,sample:true},{...base,scheduleChanged:true}],[],now,day,false);
    expect(rows).toEqual([{title:'Up next',games:[pending],published:false}]);
    expect(todaySections([pending],[],Date.parse(pending.kickoff),day,true)).toEqual([]);
  });
  it('orders current reports by source time and keeps stale coverage separate',()=>{
    const newer={...report,eventId:'new',brief:{web:{...web,observedAt:new Date(now).toISOString()},move:null}};
    const old={...report,eventId:'stale',webResearch:{state:'stale'}};
    const rows=todaySections([report,newer,old],[],now,day,false);
    expect(rows[0].games).toEqual([newer,report]);
    expect(rows[1].title).toBe('Matchup research');
  });
});

describe('season comparisons', () => {
  it('keeps team history separate from current research and picks', () => {
    const side={games:10,pace:70,adjustedNet:5,through:'2026-12-23T18:00:00Z'};
    const game:Game={...base,league:'nba',researchStatus:'market_only',seasonComparison:{
      away:side,home:{...side,adjustedNet:7.5},observedAt:base.savedAt,sourceUrl:'https://github.com/example'}};
    expect(seasonSummary(game)).toContain('Home lead by 2.5');
    expect(discoverResearch([game],[],Date.parse(base.savedAt),"2026-12-26")).toEqual([game]);
    expect(hasResearch(game)).toBe(true);
    expect(gameSignal(game).priority).toBe(0);
    expect(hasWebReport(game)).toBe(false);
    for(const change of [{scheduleChanged:true},{sample:true},{scheduleOnly:true},{kickoff:base.savedAt}])
      expect(seasonSummary({...game,...change})).toBeNull();
  });
});
