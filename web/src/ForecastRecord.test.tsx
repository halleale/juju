import { describe,expect,it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { ForecastRecord } from './ForecastRecord';
import type { ForecastHistory } from './types';

describe('private forecast history',()=>{
  it('distinguishes graded passes, pending leans and missed windows',()=>{
    const data:ForecastHistory={nba:{counts:{lean:{pending:1},pass:{cover:1}},total:2,excluded:0,
      skipped:{'Missing venue':2},recent:[{
        home:'Boston',away:'New York',kickoff:'2026-12-31T20:00:00Z',selection:'Boston',
        line:-3,odds:-110,bookKey:'draftkings',capturedAt:'2026-12-31T18:55:00Z',modelVersion:'test-v1',
        cover:.51,market:.5,push:.04,verdict:'pass',outcome:'cover',homeScore:100,awayScore:90
      }]}};
    const html=renderToStaticMarkup(<ForecastRecord history={data}/>);
    for (const label of ['Owner only','Test side · Covered','DraftKings','Missing venue','4.0%','test-v1','1 pass excluded']) {
      expect(html).toContain(label);
    }
    expect(html).not.toContain('ROI');
  });
  it('shows matched scores only for populated groups',()=>{
    const score={games:3,covers:1,modelBrier:.28,marketBrier:.25};
    const html=renderToStaticMarkup(<ForecastRecord history={{nba:{counts:{lean:{cover:1,loss:2},pass:{}},
      total:3,excluded:0,skipped:{},recent:[],comparison:{all:score,underdog:score}}}}/>);
    expect(html).toContain('1 of 3 covered');
    expect(html).toContain('Juju 0.2800 · Market 0.2500');
    expect(html).toContain('Underdogs');
    expect(html).not.toContain('Favorites');
  });
  it('compares the pregame consensus against matched controls',()=>{
    const group={counts:{lean:{},pass:{}},total:3,excluded:0,skipped:{},recent:[]};
    const trial={version:'test',games:3,slateDays:2,moved:2,reduced:1,promotionEligible:false as const,
      brier:{trial:.24,market:.25,current:.26,quarter:.255}};
    const html=renderToStaticMarkup(<ForecastRecord history={{nba:{...group,consensusTrial:trial}}}/>);
    expect(html).toContain('Test 0.2400 · Market 0.2500 · Current 0.2600 · 25% blend 0.2550');
    expect(html).toContain('2 of 3 games');
    expect(renderToStaticMarkup(<ForecastRecord history={{nba:group}}/>)).not.toContain('Market consensus test');
  });
  it('shows the private trial only for comparable grades',()=>{
    const group={counts:{lean:{},pass:{}},total:0,excluded:0,skipped:{},recent:[]};
    const trial={games:1,version:'test',promotionEligible:false as const,trialBrier:.24,currentBrier:.25,marketBrier:.26};
    const html=renderToStaticMarkup(<ForecastRecord history={{nba:{...group,possessionTrial:trial}}}/>);
    expect(html).toContain('Test 0.2400 · Current 0.2500 · Market 0.2600');
    expect(renderToStaticMarkup(<ForecastRecord history={{nba:{...group,possessionTrial:{...trial,games:0}}}}/>)).not.toContain('Possession-based');
  });
  it('does not fabricate selections for an empty report',()=>{
    const html=renderToStaticMarkup(<ForecastRecord history={{nfl:{counts:{lean:{},pass:{}},total:0,
      excluded:0,skipped:{},recent:[]}}}/>);
    expect(html).toContain('No verified spreads');
    expect(html).not.toContain('Model cover');
  });
});

it('keeps historical scores and pregame data coverage separate from saved trials',()=>{
  const group={counts:{lean:{},pass:{}},total:0,excluded:0,skipped:{},recent:[]};
  const replay={games:22,retrospective:true as const,promotionEligible:false as const,
    trialBrier:.267,currentBrier:.2658,marketBrier:.2497};
  const html=renderToStaticMarkup(<ForecastRecord history={{ncaab:{...group,possessionReplay:replay,
    signalCoverage:{packets:27,paceAndEfficiency:22}}}}/>);
  expect(html).toContain('Historical replay');
  expect(html).toContain('Replay 0.2670');
  expect(html).toContain('Pregame data coverage');
  expect(html).not.toContain('Possession-based forecast test');
  const nfl=renderToStaticMarkup(<ForecastRecord history={{nfl:{...group,signalCoverage:{
    packets:1,quarterbackFlags:1,quarterbacksOut:0,windMatchups:0}}}}/>);
  expect(nfl).toContain('Quarterback flags');
  expect(nfl).not.toContain('undefined');
});
