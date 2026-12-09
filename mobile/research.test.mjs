import {test} from 'node:test';
import {strict as assert} from 'node:assert';
import {researchCase,splitGap,cohortSummary} from './research.ts';
test('five research categories are present, with source and effect disclosed',()=>{
  const x=researchCase('buf',0);
  assert.equal(new Set(x.observations.map(o=>o.category)).size,5);
  assert.equal(x.observations[0].category,'Line movement');
  assert.ok(x.observations.every(o=>o.source&&o.observed&&o.reading&&o.role));
  assert.match(x.observations.find(o=>o.category==='Betting splits').reading,/not proof/);
  assert.equal(splitGap(38,61),23);
});
test('new injury evidence supersedes improved price; unknown is not neutral strength',()=>{
  const x=researchCase('det',2);
  assert.equal(x.observations[0].category,'Injuries');
  assert.match(x.takeaway,/withholds the score/);
  assert.equal(researchCase('sea',0).observations.filter(o=>o.role==='Unavailable').length,5);
});
test('historical comparison excludes pushes and shows uncertainty',()=>{
  const c=cohortSummary(34,28,2);
  assert.equal(c.n,62);
  assert.equal(c.pushes,2);
  assert.ok(c.low<.50&&c.high>.60);
  assert.equal(cohortSummary(0,0,2),null);
});
