import {test} from 'node:test';
import {strict as assert} from 'node:assert';
import {estimateValue} from './value.ts';
const refs = [
  {name:'a',line:3.5,forOdds:-125,againstOdds:105},
  {name:'b',line:3.5,forOdds:-120,againstOdds:100},
  {name:'c',line:2.5,forOdds:-150,againstOdds:130},
];
test('edge is based on exact-line, two-sided, margin-adjusted prices',()=>{
  const fair=((125/225)/(125/225+100/205)+(120/220)/(120/220+.5))/2;
  const x=estimateValue(3.5,-105,refs);
  assert.equal(x.sources.length,2);
  assert.ok(Math.abs(x.probability-fair)<1e-10);
  assert.ok(Math.abs(x.breakEven-105/205)<1e-10);
  assert.ok(Math.abs(x.ev-(fair*(1+100/105)-1))<1e-10);
  assert.ok(x.ev>0);
  assert.ok(estimateValue(3.5,-125,refs).ev<0);
});
test('reject one reference, duplicate references, invalid prices and push lines',()=>{
  assert.equal(estimateValue(3.5,-105,[refs[0],refs[0]]),null);
  assert.equal(estimateValue(3.5,-105,[refs[0],{...refs[1],againstOdds:-4}]),null);
  assert.equal(estimateValue(3,-105,refs.map(x=>({...x,line:3}))),null);
});
