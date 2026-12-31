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
const pick: Game = {...report, publishPicks:true, recommendationsEnabled:true,
  pick:{tier:'PLAY', label:'Play', selection:'Boston', market:'Spread', odds:-110, line:-3,
    modelValidated:true, recommendationsEnabled:true, bookKey:'draftkings', why:'Example reasoning.'}};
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
  it('prioritizes a validated decision only when publication is enabled',()=>{
    expect(slate([pick])).not.toContain('pick-play');
    expect(slate([pick],'',false,true)).toContain('pick-play');
    expect(detail(pick)).toContain('Example reasoning.');
  });
});
