import {test} from 'node:test';
import {strict as assert} from 'node:assert';
import {todayBrief} from './today.ts';

const game=(id, extra={})=>({id,offer:{},...extra});
const move=(kind,keyNumber=false)=>({kind,keyNumber});

test('Today features at most three current changes; line changes lead price-only changes',()=>{
  const games=[game('price',{move:move('price')}),game('quiet'),game('spread',{move:move('spread')}),
    game('stale',{offer:null,move:move('spread',true)}),game('line-through-key',{move:move('spread',true)}),
    game('verified comparison',{holdout:{}})];
  const brief=todayBrief(games,3,true);
  assert.deepEqual(brief.featured.map(g=>g.id),['line-through-key','spread','verified comparison']);
  assert.equal(brief.title,'Moves to review');
  assert.match(brief.description,/not a verified betting edge/i);
  assert.equal(games[0].id,'price');
});
test('Today distinguishes no picks, missing scans, stale quotes, and no selected books',()=>{
  assert.equal(todayBrief([game('x')],3,true).title,'No material moves');
  assert.match(todayBrief([game('x')],3,true).description,/No pick/);
  assert.equal(todayBrief([],3,false).title,'No saved scan yet');
  assert.equal(todayBrief([game('x',{offer:null})],3,true).title,'No verified current prices');
  assert.equal(todayBrief([],0,true).title,'Choose your sportsbooks');
});
