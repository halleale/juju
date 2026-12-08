import {test} from 'node:test';
import {strict as assert} from 'node:assert';
import {decodeSlate,endpoint,freshness,groupExact} from './liveSlate.ts';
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
