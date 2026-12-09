import {test} from 'node:test';
import {strict as assert} from 'node:assert';
import {books, snapshots, evaluate, watchTransitions} from './briefing.ts';
test('same-line and selected-books only',()=>{
  const g=snapshots[0].games[0];
  assert.equal(evaluate(g,[...books]).best.odds,-105);
  assert.equal(evaluate(g,['FanDuel']).status,'Pass');
  assert.equal(evaluate(g,['BetMGM']).status,'Wait');
});
test('approved watch triggers on a price threshold then pauses when evidence changes',()=>{
  const enabled=[...books];
  assert.deepEqual(watchTransitions(snapshots[0],snapshots[1],['det'],enabled),[{id:'det',status:'Worth a look'}]);
  assert.deepEqual(watchTransitions(snapshots[1],snapshots[2],['det'],enabled),[{id:'det',status:'Paused'}]);
  assert.deepEqual(watchTransitions(snapshots[0],snapshots[1],[],enabled),[]);
  assert.deepEqual(watchTransitions(snapshots[0],snapshots[1],['det'],['BetMGM']),[]);
  assert.equal(evaluate(snapshots[2].games[2],enabled).status,'Closed');
});
