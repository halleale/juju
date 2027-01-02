import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { historyPoints, MarketPanel } from './MarketPanel';
import type { MarketAnalysis } from './types';

const start={line:-3,odds:-110,observedAt:'2026-12-26T14:00:00Z'};
const end={line:-3,odds:-105,observedAt:'2026-12-26T15:00:00Z'};
const render=(books:MarketAnalysis['books'])=>renderToStaticMarkup(
  <MarketPanel team="Home" market={{state:'observed',books}} setSelected={()=>{}}/>
);

describe('saved sportsbook history',()=>{
  it('orders snapshots by time and keeps price changes on the same spread',()=>{
    const points=historyPoints({firstSaved:start,latestSaved:end,transitions:[
      {toLine:-3,toOdds:-105,at:'2026-12-26T10:00:00-05:00'},
      {toLine:-3,toOdds:-115,at:'2026-12-26T14:30:00Z'},
    ]});
    expect(points.map(p=>p.odds)).toEqual([-110,-115,-105]);
  });
  it('excludes invalid observations and keeps valid spreads with missing prices',()=>{
    const points=historyPoints({firstSaved:{...start,observedAt:'invalid'},latestSaved:{...end,odds:0},
      transitions:[{toLine:NaN,toOdds:-105,at:start.observedAt}]});
    expect(points).toEqual([{line:-3,odds:undefined,time:Date.parse(end.observedAt)}]);
  });
  it('does not invent movement or a comparison from a single partial quote',()=>{
    const html=render({fanduel:{latestSaved:{...end,odds:undefined}}});
    expect(html).toContain('One saved time');
    expect(html).toContain('No complete saved sportsbook quotes');
    expect(html).not.toContain('<svg');
  });
  it('keeps line and price paired and orders equal spreads by price',()=>{
    const html=render({fanduel:{firstSaved:start,latestSaved:start},draftkings:{latestSaved:end}});
    expect(html.indexOf('-3 · -105</strong>')).toBeGreaterThan(0);
    const table=html.split('role="table"')[1];
    expect(table.indexOf('DraftKings')).toBeLessThan(table.indexOf('FanDuel'));
  });
});
