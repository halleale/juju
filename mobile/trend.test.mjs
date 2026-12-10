import {test} from 'node:test';
import assert from 'node:assert/strict';
import {savedTrend} from './trend.ts';
const t=n=>new Date(Date.UTC(2026,11,9,21,n)).toISOString();
const q=(n,line,odds=-110)=>({at:t(n),line,odds});
test('uses real chronological intervals and never plots a future observation',()=>{
 const result=savedTrend([q(4,3.5),q(0,2.5),q(1,3),q(9,4)],Date.parse(t(4)));
 assert.deepEqual(result.rows.map(r=>[r.line,r.x,r.y]),[[2.5,0,1],[3,.25,.5],[3.5,1,0]]);
});
test('excludes contradictory ticks, refuses a fake trend and keeps flat points flat',()=>{
 assert.equal(savedTrend([q(0,3),q(0,4),q(1,4)],Date.parse(t(6))),null);
 assert.deepEqual(savedTrend([q(1,3),q(3,3,-120)],Date.parse(t(6))).rows.map(r=>r.y),[.5,.5]);
});
