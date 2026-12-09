import {test} from 'node:test';
import {strict as assert} from 'node:assert';
import {decodeSlate,endpoint,freshness,groupExact,groupMatchups} from './liveSlate.ts';
const now=Date.parse('2026-12-08T16:00:00Z');
const q={eventId:'test',home:'Home',away:'Away',league:'nfl',period:'full_game',market:'Spread',
  provider:'The Odds API',recommendationEnabled:false,selection:'Home',line:-2.5,odds:-110,
  bookKey:'draftkings',book:'DraftKings',status:'current',timestampScope:'market',
  providerUpdatedAt:'2026-12-08T15:59:00Z',kickoff:'2026-12-08T16:45:00Z'};
const response={league:'nfl',status:'available',marketScope:'spreads',recommendationsEnabled:false,quotes:[q]};
test('accept provider research only; no demo, invalid or recommendation rows',()=>{
  assert.equal(decodeSlate(response).quotes.length,1);
  assert.throws(()=>decodeSlate({...response,recommendationsEnabled:true}));
  assert.throws(()=>decodeSlate({...response,marketScope:'all'}));
  assert.equal(decodeSlate({...response,quotes:[{...q,price:110,odds:NaN},{...q,provider:'demo'},{...q,recommendationEnabled:true}]}).quotes.length,0);
  assert.equal(decodeSlate({...response,status:'unavailable'}).quotes.length,0);
});
test('client can downgrade but cannot promote a stale, book-only or kicked-off quote',()=>{
  assert.equal(freshness(q,now),'current');
  assert.equal(freshness(q,now+121000),'stale');
  assert.equal(freshness({...q,status:'stale'},now),'stale');
  assert.equal(freshness({...q,timestampScope:'book'},now),'book_timestamp_only');
  assert.equal(freshness({...q,status:'book_timestamp_only'},now),'book_timestamp_only');
  assert.equal(freshness(q,Date.parse(q.kickoff)),'expired');
  assert.equal(freshness({...q,providerUpdatedAt:'2026-12-08T16:15:00Z'},now),'unavailable');
});
test('groups by exact side, point, game, and user books before comparing',()=>{
  const rows=[q,{...q,line:-3},{...q,selection:'Away',line:2.5},{...q,eventId:'another'},
    {...q,odds:-105,bookKey:'fanduel'},{...q,bookKey:'betmgm',odds:101,status:'stale'}];
  const groups=groupExact(rows,['draftkings','fanduel','betmgm'],now);
  assert.equal(groups.length,4);
  assert.deepEqual(groups.find(g=>g.rows.length===3).rows.map(x=>x.odds),[-105,-110,101]);
  assert.equal(groupExact(rows,['fanduel'],now).length,1);
  assert.equal(groupExact(rows,['fanduel'],Date.parse(q.kickoff)).length,0);
});
test('URL is a fixed read-only endpoint, never a credential-bearing URL',()=>{
  assert.equal(endpoint('https://beta.example.org'), 'https://beta.example.org/v1/slate?league=nfl&market=spreads');
  assert.throws(()=>endpoint('https://user:pass@beta.example.org'));
  assert.throws(()=>endpoint('file:///tmp/test'));
});
const move={
  eventId:'test',selection:'Home',bookKey:'draftkings',kind:'spread',fromLine:-3.5,toLine:-2.5,
  fromOdds:-110,toOdds:-110,fromUpdatedAt:'2026-12-08T15:57:00Z',toUpdatedAt:q.providerUpdatedAt,keyNumber:true,
};
const f={eventId:'test',state:'change',moves:[move],injuries:{
  checkedAt:'2026-12-08T15:55:00Z',entries:[{player:'Example QB',team:'Home',position:'QB',status:'Questionable'}],
}};
test('one matchup leads with a proved move and keeps nearby exact lines separate',()=>{
  const nearby={...q,line:-3.5,bookKey:'fanduel',book:'FanDuel'};
  const slate=decodeSlate({...response,quotes:[q,nearby],findings:[f]});
  const [game,...other]=groupMatchups(slate,['draftkings','fanduel'],now,false);
  assert.equal(other.length,0);
  assert.equal(game.groups.length,2);
  assert.equal(game.move.kind,'spread');
  assert.equal(game.offer.bookKey,'draftkings');
  assert.equal(game.injury.entries[0].status,'Questionable');
  assert.equal(groupMatchups(slate,['fanduel'],now,false)[0].move,undefined);
  const stale=groupMatchups(slate,['draftkings','fanduel'],now+121000,true)[0];
  assert.equal(stale.move,undefined);
  assert.equal(stale.offer,undefined);
  assert.equal(stale.injury,null);
});
test('invalid, future or nonmatching evidence is not promoted',()=>{
  const bad=decodeSlate({...response,findings:[{...f,moves:[{...move,toOdds:-105},{...move,fromUpdatedAt:move.toUpdatedAt}]}]});
  assert.equal(groupMatchups(bad,['draftkings'],now,false)[0].move,undefined);
  const future=decodeSlate({...response,findings:[{...f,injuries:{...f.injuries,checkedAt:'2026-12-08T16:30:00Z'}}]});
  assert.equal(groupMatchups(future,['draftkings'],now,false)[0].injury,null);
});
test('basketball uses dedicated read-only slates and rejects other leagues',()=>{
  for(const league of ['nba','ncaab']){
    const payload={...response,league,quotes:[{...q,league},q]};
    assert.equal(decodeSlate(payload,league).quotes.length,1);
    assert.throws(()=>decodeSlate(payload,'nfl'));
    assert.equal(endpoint('https://beta.example.org',league),`https://beta.example.org/v1/slate?league=${league}&market=spreads`);
  }
});
test('totals validate as their own market and preserve the threshold',()=>{
  const t={...q,market:'Total',selection:'Under',line:43.5};
  const payload={...response,marketScope:'totals',quotes:[t,q]};
  assert.equal(decodeSlate(payload,'nfl','totals').quotes[0].line,43.5);
  assert.equal(decodeSlate(payload,'nfl','totals').quotes.length,1);
  assert.throws(()=>decodeSlate(payload,'nfl','spreads'));
  assert.equal(endpoint('https://beta.example.org','ncaab','totals'),'https://beta.example.org/v1/slate?league=ncaab&market=totals');
});
