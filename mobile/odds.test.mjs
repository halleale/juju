import {test} from 'node:test';
import {strict as assert} from 'node:assert';
import {compareAtLine, impliedProbability, oddsLabel} from './odds.ts';

test('break-even odds for both signs', () => {
  assert.equal(impliedProbability(100), 0.5);
  assert.equal(impliedProbability(-100), 0.5);
  assert.equal(impliedProbability(150), 0.4);
  assert.equal(impliedProbability(-150), 0.6);
  assert.throws(() => impliedProbability(0), RangeError);
  assert.throws(() => impliedProbability(Infinity), RangeError);
  assert.equal(oddsLabel(125), '+125');
});
test('different spreads and total points do not get ranked', () => {
  const quotes = [{book:'A',points:-2.5,american:-110},{book:'B',points:-3,american:120},{book:'C',points:-2.5,american:-105}];
  assert.deepEqual(compareAtLine(quotes,-2.5).map(q=>q.book), ['C','A']);
  assert.deepEqual(compareAtLine(quotes,48), []);
  assert.deepEqual(compareAtLine(quotes,47.5), []);
});
test('moneyline ranks the higher payout without changing the source array', () => {
  const quotes = [{book:'A',points:null,american:130},{book:'B',points:null,american:145}];
  assert.deepEqual(compareAtLine(quotes,null).map(q=>q.book), ['B','A']);
  assert.deepEqual(quotes.map(q=>q.book), ['A','B']);
});
