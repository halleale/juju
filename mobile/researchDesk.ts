import type {LiveLeague,LiveMarket} from './liveSlate.ts';
export type AngleKind='availability'|'rest'|'weather'|'splits'|'venue'|'history';

export function researchCoverage(league:LiveLeague,market:LiveMarket,notes:ReadonlySet<string>){
  const definitions=[
    {id:'availability',title:'Player availability',missing:'No verified game-specific player status in this briefing. Do not assume the roster is healthy.'},
    {id:'rest',title:'Rest and schedule',missing:'No verified turnaround or travel context for this matchup.'},
    {id:'venue',title:'Venue',missing:'No verified venue note in this briefing.'},
    {id:'weather',title:'Kickoff weather',missing:'No fresh kickoff wind and venue-exposure evidence. Weather has not been used to judge the total.'},
    {id:'splits',title:'Tickets vs. dollars',missing:'No verified sportsbook-specific splits. No inference about professional money.'},
    {id:'history',title:'Comparable games',missing:'No validated historical comparison for this spot. A small past record is not an edge.'},
  ] as const;
  return definitions.map(d=>({...d,state:d.id==='weather'&&(league!=='nfl'||market!=='totals')?'not-applicable':notes.has(d.id)?'sourced':'unverified'}));
}

export function compareBenchmark(probability:number|null,breakEven:number){
  if(probability===null)return {label:'No exact-line benchmark',summary:'Books posting a different number can’t tell us the fair probability at this exact offer. No edge estimate.'};
  const delta=100*(probability-breakEven);
  if(delta<-.25)return {label:'Market estimate below break-even',
    summary:`The exact-number market estimate is ${(-delta).toFixed(1)} percentage points below the break-even rate. That weakens the case for this price.`};
  if(delta>.25)return {label:'Market estimate above break-even',
    summary:`The exact-number market estimate is ${delta.toFixed(1)} percentage points above break-even. That’s a comparison with other books, not a validated betting edge.`};
  return {label:'Close to break-even',summary:'The exact-number market estimate is too close to break-even to support a call on its own.'};
}

export function contextQuality(league:LiveLeague,market:LiveMarket,notes:ReadonlySet<string>){
  const weather=league==='nfl'&&market==='totals';
  const availability=notes.has('availability')?(weather?10:14):0;
  const situation=notes.has('rest')||notes.has('venue')?(weather?7:11):0;
  return availability+situation+(weather&&notes.has('weather')?8:0);
}
