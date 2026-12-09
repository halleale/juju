import {test} from 'node:test';
import assert from 'node:assert/strict';
import {compareBenchmark,researchCoverage} from './researchDesk.ts';
test('missing and not applicable never imply evidence was verified',()=>{
 const a=researchCoverage('nba','totals',new Set(['availability','rest']));
 assert.equal(a.find(x=>x.id==='availability').state,'sourced');
 assert.equal(a.find(x=>x.id==='weather').state,'not-applicable');
 assert.equal(a.find(x=>x.id==='splits').state,'unverified');
 assert.equal(researchCoverage('nfl','totals',new Set()).find(x=>x.id==='weather').state,'unverified');
});
test('market estimate comparison is not a betting-model claim',()=>{
 assert.match(compareBenchmark(null,.524).summary,/No edge estimate/);
 assert.match(compareBenchmark(.49,.524).summary,/below the break-even/);
 assert.match(compareBenchmark(.55,.524).summary,/not a validated betting edge/);
});
test('context scoring gives partial credit for verified categories only',async()=>{
 const {contextQuality}=await import('./researchDesk.ts');
 assert.equal(contextQuality('nba','totals',new Set(['rest'])),11);
 assert.equal(contextQuality('nba','spreads',new Set(['rest','availability','weather'])),25);
 assert.equal(contextQuality('nfl','totals',new Set(['weather'])),8);
 assert.equal(contextQuality('nfl','totals',new Set(['splits','history'])),0);
});
