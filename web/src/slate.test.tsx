import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { MatchupDetails, SlateCache, SlatePage } from './App';
import type { Game, SlateResponse } from './types';

const game: Game = {
  decisionKey:'a', eventId:'a', league:'nba', home:'Boston', away:'New York',
  kickoff:'2099-12-26T18:00:00Z', savedAt:'2026-12-26T10:00:00Z',
  researchStatus:'market_only', verdictLabel:'Research only', offers:[],
};
const report: Game = {...game, brief:{move:null, web:{
  kind:'web', detail:'A cited observation.', sourceUrl:'https://example.org', observedAt:game.savedAt,
}}};
const pick: Game = {...report, marketUpdates:'scheduled', publishPicks:true,
  offers:[{selection:'Boston',bookKey:'draftkings',line:-3,odds:-110,capturedAt:new Date().toISOString()}], recommendationsEnabled:true,
  pick:{tier:'PLAY', label:'Play', selection:'Boston', market:'Spread', odds:-110, line:-3,
    modelValidated:true, recommendationsEnabled:true, bookKey:'draftkings', coverProbability:.55,countercase:'Risk',why:'Example reasoning.'}};
function slate(games:Game[],query='',watched=false,enabled=false) {
  const market = {marketSnapshotStatus:'stale',marketSnapshotAt:game.savedAt};
  const coverage = {...market, upcomingBriefs:0,withVerifiedContext:0,marketOnly:0};
  const data:SlateResponse = {generatedAt:game.savedAt,recommendationsEnabled:enabled,demoFixtures:false,message:'',
    leagues:{
      nfl:{league:'nfl',title:'Empty league',games:[],coverage,...market},
      nba:{league:'nba',title:'Basketball',games,coverage,...market},
    }};
  return renderToStaticMarkup(<MemoryRouter initialEntries={['/?when=upcoming'+query]}>
    <SlateCache.Provider value={{data,setData:()=>{}}}><SlatePage watched={watched}/></SlateCache.Provider>
  </MemoryRouter>);
}
function detail(value:Game) {
  return renderToStaticMarkup(<MemoryRouter><MatchupDetails game={value} backTo="/watchlist" backLabel="Watchlist"/></MemoryRouter>);
}
describe('mobile games and matchup states',()=>{
  it('puts games before routine coverage details and keeps stale warnings visible',()=>{
    const list=slate([game]).split('<details')[0];
    expect(list).toContain('Boston');
    expect(list).toContain('Saved scan is stale');
    expect(list).not.toContain('Empty league');
    expect(list).toContain('No published pick');
  });
  it('filters to web reports, excluding generic context and stale or invalidated reports',()=>{
    for(const value of [{...game,researchStatus:'sourced'}, {...report,scheduleOnly:true},
      {...report,scheduleChanged:true}, {...report,webResearch:{state:'stale'}}]) {
      expect(slate([value],'&research=1')).toContain('Reset filters');
    }
    expect(slate([report],'&research=1')).toContain('A cited observation.');
  });
  it('distinguishes an empty watchlist from filtered results',()=>{
    const html=slate([game],'',true);
    expect(html).toContain('Tap the bookmark');
    expect(html).not.toContain('Reset filters');
    expect(slate([game],'&q=missing')).toContain('Reset filters');
  });
  it('hides empty sections and preserves the return destination',()=>{
    const html=detail(game);
    expect(html).toContain('← Watchlist');
    expect(html).toContain('No web report available');
    expect(html).not.toMatch(/Team comparison|What we know|Recent team results|No sourced thesis/);
  });
  it("keeps the official NBA report timestamp when availability exists",()=>{
    const html=detail({...game,evidence:[{kind:"availability",observedAt:game.savedAt,detail:"Player questionable"}]});
    expect(html).toContain("Official NBA report");
    expect(html).toContain("Player questionable");
  });
  it('shows a newer book quote without inventing a second price',()=>{
    const row:Game={...game,featuredOffer:{bookKey:'fanduel'},offers:[
      {bookKey:'fanduel',selection:'Boston',line:-3,odds:-110,capturedAt:game.savedAt},
      {bookKey:'fanduel',selection:'New York',line:3,odds:-110,capturedAt:game.savedAt}],
      currentMarket:{state:'observed',selection:'Boston',books:{fanduel:{latestSaved:{
        line:-4,odds:-115,observedAt:'2026-12-26T12:00:00Z'}}}}};
    const compact:Game={...row,currentMarket:undefined,brief:{web:null,move:{
      kind:'spread',observedAt:'2026-12-26T12:00:00Z',sourceUrl:'https://example.org',
      detail:'Boston moved',meaning:'',counterpoint:'',nextCheck:'',original:row.offers[0],
      observed:{...row.offers[0],line:-4,odds:-115,capturedAt:'2026-12-26T12:00:00Z'}}}};
    expect(slate([compact])).toContain('Latest saved');
    expect(slate([compact])).toContain('-115');
    for(const html of [slate([row]),detail(row)]) {
      expect(html).toContain('Latest saved');
      expect(html).toContain('Was -3 (-110)');
      expect(html).toContain('-4 (-115)');
      expect(html).not.toContain('+4');
    }
  });
  it('prioritizes a validated decision only when publication is enabled',()=>{
    expect(slate([pick])).not.toContain('pick-play');
    expect(slate([pick],'',false,true)).not.toContain('pick-play'); // cached, stale market
    expect(detail({...pick,marketUpdates:'paused'})).not.toContain('pick-play');
    expect(detail({...pick,offers:[]})).not.toContain('pick-play');
    expect(detail(pick)).toContain('55.0% to cover');
    expect(detail(pick)).toContain('Example reasoning.');
  });
});

describe('matchup research narrative',()=>{
  const reasoning={mode:'deterministic',thesis:'The spread moved.',countercase:'Lineup uncertain.',
    invalidators:['Check the starting lineup.'],citations:[]};
  it('keeps one takeaway, merges sources and separates the risk from the next check',()=>{
    const html=detail({...report,reasoning,webResearch:{state:'live',summary:'A cited observation.',
      matchup:[{detail:'A cited observation',sourceUrl:'https://other.example/report'}],
      situational:[{detail:'Short rest.',sourceUrl:'https://example.org/rest'}]}});
    expect(html.match(/A cited observation/g)).toHaveLength(1);
    expect(html).toContain('https://other.example/report');
    expect(html).toContain('Short rest.');
    expect(html).toContain('The spread moved.');
    expect(html).toContain('Lineup uncertain.');
    expect(html).toContain('Check the starting lineup.');
  });
  it('keeps stale findings out of the takeaway, game preview and web report filter',()=>{
    const stale={...report,reasoning,webResearch:{state:'stale'}};
    const html=detail(stale);
    expect(html.split('Earlier report · Out of date')[0]).not.toContain('A cited observation.');
    expect(html).toContain('Earlier report · Out of date');
    expect(html).toContain('A cited observation.');
    expect(slate([stale])).not.toContain('A cited observation.');
    expect(slate([stale],'&research=1')).toContain('Reset filters');
  });
  it('omits withheld reports and rejects claims with an unsafe source',()=>{
    for (const researchGap of ['sources','line_changed'] as const) {
      expect(detail({...report,researchGap})).not.toContain('A cited observation.');
    }
    expect(detail({...game,webResearch:{state:'live',injuries:[
      {detail:'Unsupported news.',sourceUrl:'https://name:secret@example.org'}]}})).not.toContain('Unsupported news.');
  });
  it('never presents closed follow-ups as pending or draft risk as published',()=>{
    const html=detail({...pick,publishPicks:false,pick:{...pick.pick!,countercase:'Private draft risk.'},
      reasoning,nextCheck:{kind:'injury',status:'resolved',detail:'Check the starting lineup.'}});
    expect(html).not.toContain('Private draft risk.');
    expect(html).not.toContain('What to watch');
    expect(html).toContain('Follow-up resolved');
    expect(html).toContain('Lineup uncertain.');
  });
  it('uses a published countercase before secondary commentary',()=>{
    const html=detail({...pick,reasoning,pick:{...pick.pick!,countercase:'A specific risk.'}});
    expect(html).toContain('A specific risk.');
    expect(html).not.toContain('Lineup uncertain.');
  });
});

describe('owner forecast review',()=>{
  const now=Date.now();
  const kickoff=new Date(now+65*60000).toISOString();
  const at=new Date(now-5*60000).toISOString();
  const review={verdict:'lean' as const,selection:'Boston',line:-3.5,odds:-110,bookKey:'draftkings',
    capturedAt:at,expiresAt:kickoff,changed:false,cover:.56,market:.5,push:0,breakEven:.52381,threshold:.02};
  const status={state:'recorded' as const,recordedAt:at,review};
  const preview={...game,kickoff,forecastStatus:status};
  it('shows the original test price only on detail and distinguishes passes and changes',()=>{
    const html=detail(preview);
    for(const text of ['Saved lean','DraftKings','56.0%','52.4%','50.0%','No live recommendation']) expect(html).toContain(text);
    expect(slate([preview])).not.toContain('56.0%');
    const pass=detail({...preview,forecastStatus:{...status,review:{...review,verdict:'pass',line:-3,changed:true,cover:.51,push:.04}}});
    for(const text of ['Pass','fell short','price changed','push chance 4.0%']) expect(pass).toContain(text);
    expect(pass).not.toContain('Saved lean');
  });
  it('hides review on expiry, identity mismatch and ineligible states',()=>{
    for (const change of [{sample:true},{scheduleChanged:true},{publishPicks:true},{recommendationsEnabled:true},
      {home:'Other'},{kickoff:at},{forecastStatus:{...status,review:{...review,expiresAt:at}}}]) {
      expect(detail({...preview,...change})).not.toContain('Private forecast review');
    }
  });
});
