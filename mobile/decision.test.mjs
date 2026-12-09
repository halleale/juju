import assert from 'node:assert/strict';
import {test} from 'node:test';
import {briefingDecision,matchupVerdict} from './decision.ts';
const now=Date.parse('2026-12-09T00:01:00Z');
const at='2026-12-09T00:00:45Z';
const q={eventId:'x',bookKey:'draftkings',book:'DraftKings',selection:'Under',line:223.5,odds:-110,
  providerUpdatedAt:at,kickoff:'2026-12-09T00:40:00Z',status:'current',timestampScope:'market'};
const h={eventId:'x',bookKey:'draftkings',selection:'Under',line:223.5,odds:-110,at,peers:[
  {book:'FanDuel',line:222.5,odds:-110,at},{book:'BetMGM',line:221.5,odds:-110,at}]};
test('two better-number comparisons support a price comparison, with exact offer and limits',()=>{
 const x=briefingDecision(q,h,undefined,true,'totals',now);
 assert.equal(x.label,'Better number');assert.equal(x.offer,'Under 223.5');assert.equal(x.price,'-110');
 assert.match(x.reason,/FanDuel moved to 222.5 and BetMGM to 221.5/);
 assert.match(x.limit,/worse than -110/);
});
test('no candidate if offer stale, comparison is worse, or reference books duplicated',()=>{
 assert.equal(briefingDecision(q,h,undefined,true,'totals',now+180000).status,'unknown');
 assert.equal(briefingDecision(q,{...h,peers:[h.peers[0],h.peers[0]]},undefined,true,'totals',now).status,'pass');
 assert.equal(briefingDecision(q,{...h,peers:[h.peers[0],{...h.peers[1],odds:-105}]},undefined,true,'totals',now).status,'pass');
 assert.equal(briefingDecision(q,{...h,peers:[h.peers[0],{...h.peers[1],at:'2026-12-08T23:50:00Z'}]},undefined,true,'totals',now).status,'pass');
});
test('movement alone is watch only; unavailable or pass never shows a suggested offer',()=>{
 const m={kind:'spread',fromLine:223.5,toLine:222.5};
 const w=briefingDecision(q,undefined,m,true,'totals',now);
 assert.equal(w.status,'watch');assert.equal(w.limit,null);assert.match(w.reason,/haven’t verified/);
 assert.equal(briefingDecision(q,undefined,undefined,true,'totals',now).offer,null);
});
test('totals compare over downward, spreads compare higher with signed numbers',()=>{
 const oq={...q,selection:'Over',line:219.5};
 const oh={...h,selection:'Over',line:219.5};
 assert.equal(briefingDecision(oq,oh,undefined,true,'totals',now).status,'look');
 const sq={...q,selection:'Bills',line:3.5}; const sh={...h,selection:'Bills',line:3.5,
  peers:[{...h.peers[0],line:2.5},{...h.peers[1],line:3}]};
 assert.equal(briefingDecision(sq,sh,undefined,true,'spreads',now).offer,'Bills +3.5');
});

test('all live markets abstain from a matchup pick, independently of price findings',()=>{
 for(const league of ['nfl','nba','ncaab']) for(const market of ['spreads','totals']) {
  assert.equal(matchupVerdict(league,market).label,'No pick');
 }
 assert.equal(briefingDecision(q,h,undefined,true,'totals',now).label,'Better number');
 assert.match(matchupVerdict('nfl','spreads').reason,/testing/);
});
