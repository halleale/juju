export type Category='Line movement'|'Injuries'|'Betting splits'|'Weather'|'Comparable games';
export type Observation={
  category:Category; finding:string; reading:string; source:string; observed:string;
  role:'Decisive'|'Supports'|'Caution'|'Context'|'Unavailable';
};
type ResearchBrief={headline:string; takeaway:string; observations:Observation[]};
const order:Observation['role'][]=['Decisive','Supports','Caution','Context','Unavailable'];
export const splitGap=(tickets:number,handle:number)=>handle-tickets;
export function cohortSummary(covers:number,losses:number,pushes:number){
  const n=covers+losses;
  if(![covers,losses,pushes].every(v=>Number.isInteger(v)&&v>=0)||!n)return null;
  const p=covers/n,z=1.96,d=1+z*z/n;
  const m=(p+z*z/(2*n))/d,u=z*Math.sqrt((p*(1-p)+z*z/(4*n))/n)/d;
  return {n,p,pushes,low:m-u,high:m+u};
}
function obs(category:Category,finding:string,reading:string,source:string,observed:string,role:Observation['role']):Observation{
  return {category,finding,reading,source,observed,role};
}
const pct=(n:number)=>(100*n).toFixed(0)+'%';
const sampleCohort=cohortSummary(34,28,2)!;
export function researchCase(id:string,step:number):ResearchBrief{
  const ordered=(data:Observation[])=>data.sort((a,b)=>order.indexOf(a.role)-order.indexOf(b.role));
  if(id==='buf'){
    const initial=step===0;
    return {headline:initial?'The market moved toward Buffalo. One book still offers +3.5.':'The +3.5 is still there, but the price got worse.',
      takeaway:initial?'The number matters more than the splits: if Buffalo loses by exactly 3, +3.5 covers and +2.5 loses. The report and split put the move in context; they don’t prove why it happened.':'The same spread costs -115 instead of -105 in this replay. With no stronger case for Buffalo, the price no longer passes the value screen.',
      observations:ordered([
        obs('Line movement',initial?'Consensus moved from Buffalo +4.5 to +2.5':'DraftKings repriced +3.5 from -105 to -115',
          initial?'DraftKings still shows +3.5 at -105. Do not treat the shorter +2.5 as the same wager.':'Price moved against the bettor without an improvement in the spread.', 'Demo multi-book odds',initial?'11:42 AM ET':'11:57 AM ET','Decisive'),
        obs('Injuries','Kansas City starting left tackle downgraded to questionable','This could hurt Kansas City’s protection if he sits. The timing is consistent with the move, but doesn’t establish its cause.','Demo injury bulletin','10:55 AM ET','Supports'),
        obs('Betting splits',`Buffalo: 38% of tickets, 61% of money (+${splitGap(38,61)} points)`,'The average Buffalo wager is larger at this sample book. That is consistent with larger wagers on Buffalo, not proof of professional action or the reason the line moved. Split covers the spread market, not just +3.5.','Demo single-book spread splits','11:35 AM ET','Caution'),
        obs('Weather','Outdoor kickoff: winds 13 mph, gusts to 19 mph','Neither a weather-related spread adjustment nor a forecast of which team benefits is supported by this fixture. Recheck near kickoff.','Demo stadium-hour forecast','11:20 AM ET','Context'),
        obs('Comparable games',`34 covers in ${sampleCohort.n} graded matches; ${sampleCohort.pushes} pushes`,`Demo cohort: home underdogs +2.5 to +4.5, with a move at least 1 point toward the underdog. Cover rate ${pct(sampleCohort.p)}, with a wide ${pct(sampleCohort.low)}–${pct(sampleCohort.high)} sampling interval. Not matched on injury or weather; not used to raise the score.`,'Demo historical cohort','Precomputed replay data','Context'),
      ]),
    };
  }
  if(id==='det'){
    const paused=step>=2;
    return {headline:paused?'A new QB designation invalidated the case.':step===1?'Detroit hit the target with no new conflict in the replay.':'Detroit is a watch, not a value candidate yet.',
      takeaway:paused?'The price improved to -105, but the original benchmark did not include the new QB uncertainty. Juju withholds the score until it has a fresh reference.':step===1?'DraftKings moved to -110 on Detroit -2.5. The same-line market benchmark still supports reviewing it.':'DraftKings is at -120. FanDuel’s -3 is a different bet, even with a more attractive payout.',
      observations:ordered([
        obs('Injuries',paused?'Detroit starting QB downgraded to questionable':'No change to the sample Detroit QB report',paused?'Benchmark is from before the update. Do not reuse it.':'Keep watching for a status change before relying on the benchmark.','Demo injury bulletin',paused?'12:05 PM ET':'11:30 AM ET',paused?'Decisive':'Context'),
        obs('Line movement',paused?'Detroit -2.5 improved from -110 to -105':step===1?'Detroit -2.5 improved from -120 to -110':'Exact-line price is -120; a different book has -3', 'A Detroit win by 3 covers at -2.5 but only pushes at -3.','Demo multi-book odds',['11:42 AM ET','11:57 AM ET','12:12 PM ET'][Math.min(step,2)],paused?'Caution':'Decisive'),
        obs('Betting splits','No usable split for this sample','No claim about large or professional wagers.','Demo feed unavailable','—','Unavailable'),
        obs('Weather','Indoor venue in this replay','Outdoor kickoff forecasts are not used to adjust this line.','Demo venue record','Pregame metadata','Context'),
        obs('Comparable games','No comparable cohort cleared the filter','Juju shows the gap instead of using a generic against-the-spread trend.','Demo historical cohort unavailable','—','Unavailable'),
      ]),
    };
  }
  return {headline:'No eligible case to make on Seattle.',takeaway:'The demo lacks a comparable exact spread or current benchmark. Juju passes rather than borrowing evidence from another line.',
    observations:(['Line movement','Injuries','Betting splits','Weather','Comparable games'] as Category[]).map(c=>obs(c,'No verified input in this snapshot','Not used in the decision.','Demo feed unavailable','—','Unavailable'))};
}
