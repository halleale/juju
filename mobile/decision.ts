import {freshness} from './liveSlate.ts';
import type {Holdout,LiveMarket,Move,ProviderQuote} from './liveSlate.ts';
import {oddsLabel} from './odds.ts';

type PriceFinding={status:'look'|'watch'|'pass'|'unknown';label:string;reason:string;limit:string|null;
  offer:string|null;book:string|null;price:string|null};
export const numberLabel=(n:number,market:LiveMarket)=>market==='spreads'&&n>0?'+'+n:String(n);
const direction=(n:number,selection:string)=>selection==='Over'?-n:n;

export function briefingDecision(offer:ProviderQuote|undefined, holdout:Holdout|undefined, move:Move|undefined,
  comparable:boolean,market:LiveMarket,now:number):PriceFinding{
  const blank={offer:null,book:null,price:null,limit:null};
  if(!offer||freshness(offer,now)!=='current'){
    return {...blank,status:'unknown',label:'No verified quote',reason:'No verified current price from your selected books.'};
  }
  const label=`${offer.selection} ${numberLabel(offer.line,market)}`;
  const price=oddsLabel(offer.odds);
  const valid=holdout&&holdout.eventId===offer.eventId&&holdout.bookKey===offer.bookKey&&holdout.selection===offer.selection&&
    holdout.line===offer.line&&holdout.odds===offer.odds&&holdout.at===offer.providerUpdatedAt;
  const kickoff=Date.parse(offer.kickoff);
  const fresh=(at:string)=>Date.parse(at)<=now&&now-Date.parse(at)<=(kickoff-now<=3600_000?120_000:300_000);
  const peers=valid?holdout.peers.filter(p=>p.book!==offer.book&&fresh(p.at)&&
      direction(offer.line,offer.selection)>=direction(p.line,offer.selection)+.5&&offer.odds>=p.odds):[];
  if (new Set(peers.map(p=>p.book)).size>=2){
    const [a,b]=[peers[0],peers.find(p=>p.book!==peers[0].book)!];
    const same=a.odds===offer.odds&&b.odds===offer.odds;
    return {status:'look',label:'Better number',offer:label,book:offer.book,price,
      reason:`${a.book} moved to ${numberLabel(a.line,market)} and ${b.book} to ${numberLabel(b.line,market)}. ${offer.book} still gives you a better number ${same?'at the same price':'at no worse a price'}.`,
      limit:`${offer.book} moves to a worse number, the price is worse than ${price}, or the quote is stale.`};
  }
  if(move){
    return {status:'watch',label:'Line moved',offer:label,book:offer.book,price,
      reason:move.kind==='price'?
        `The payout changed from ${oddsLabel(move.fromOdds)} to ${oddsLabel(move.toOdds)}. We haven’t verified a better offer versus two other books.`:
        `The line moved from ${numberLabel(move.fromLine,market)} to ${numberLabel(move.toLine,market)}. We haven’t verified a better offer versus two other books.`,
      limit:null};
  }
  return {...blank,status:comparable?'pass':'unknown',label:comparable?'No price advantage':'Not enough quotes',
    reason:comparable?'No better offer stood out in this scan.':'There aren’t enough comparable quotes yet.'};
}

// Separate matchup qualification from any sportsbook observation. There is no
// approved forecast in this release; price-only inputs must never produce picks.
export function matchupVerdict(league:'nfl'|'nba'|'ncaab',market:LiveMarket){
  return {label:'No pick',reason:league==='nfl'&&market==='spreads'?
    'Juju is testing its NFL spread model. We don’t have a validated reason to take either side yet.':
    'Juju can show the market and matchup news here, but has no validated forecast for this market.'};
}
