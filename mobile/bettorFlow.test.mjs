import {test} from 'node:test';
import {strict as assert} from 'node:assert';
import {gameDestination,scoreEvidence,storedProfile,watchFrom,watchState} from './bettorFlow.ts';

const now=Date.parse('2026-12-08T16:00:00Z');
const q={eventId:'n',home:'Home',away:'Away',selection:'Under',line:221.5,odds:-110,book:'DraftKings',
  bookKey:'draftkings',status:'current',timestampScope:'market',providerUpdatedAt:'2026-12-08T15:59:30Z',
  kickoff:'2026-12-08T16:40:00Z'};
test('exact-line watch survives persisted settings but never promotes stale or worse quotes',()=>{
  const w=watchFrom(q,'nba','totals');
  assert.equal(storedProfile(JSON.stringify({league:'nba',market:'totals',books:['DraftKings'],watches:[w]})).watches[0].id,w.id);
  assert.equal(watchState(w,[q],now,true),'Target available');
  assert.equal(watchState(w,[q],now,false),'Not verified');
  assert.equal(watchState(w,[{...q,odds:-105}],now,true),'Target available');
  assert.equal(watchState(w,[{...q,odds:-125}],now,true),'Target not met');
  assert.equal(watchState(w,[{...q,line:222.5}],now,true),'Target not met');
  assert.equal(watchState(w,[q],now+180_000,true),'Not verified');
  assert.equal(watchState(w,[q],Date.parse(q.kickoff),true),'Closed');
});
test('evidence confidence is unavailable without proof and drops as quotes age',()=>{
  assert.equal(scoreEvidence(q,now,0,false,true),null);
  assert.deepEqual(scoreEvidence(q,now,2,false,false),{score:75,fresh:35,confirmation:40,context:0});
  assert.equal(scoreEvidence(q,now+45000,2,false,true).score,85);
  assert.equal(scoreEvidence(q,now+150000,2,false,true),null);
});
test('sportsbook handoff falls back explicitly and rejects bet slip and impostor hosts',()=>{
  const game='https://sportsbook.draftkings.com/event/celtics-knicks/1823456';
  assert.deepEqual(gameDestination('draftkings',game),{url:game,game:true});
  assert.deepEqual(gameDestination('draftkings',game+'?promo=1'),{url:'https://sportsbook.draftkings.com/',game:false});
  assert.equal(gameDestination('draftkings','https://sportsbook.draftkings.com.evil.invalid/event/n').game,false);
  assert.equal(gameDestination('draftkings','https://sportsbook.draftkings.com/betslip/122').game,false);
});
