import {estimateValue,minimumDemoEdge} from './value.ts';
import type {Reference} from './value.ts';
export const books = ['DraftKings','FanDuel','BetMGM'] as const;
export type Book = typeof books[number];
type Price = {book:Book; line:number; odds:number};
export type Signal = {
  id:string; match:string; selection:string; line:number; target:number;
  code:string; color:string; context:string; risk:string; quotes:Price[];
  references:Reference[]; valid:boolean; phase:'pregame'|'closed';
};
type Snap = {time:string; next:string; games:Signal[]};
const buffalo = {
  id:'buf',match:'Kansas City at Buffalo',selection:'Buffalo',line:3.5,target:-110,
  code:'BUF',color:'#8EA7FF',context:'DraftKings and BetMGM are carrying the same +3.5 spread at different prices in this sample.',
  risk:'The reference prices may share the same market inputs. Their agreement is not independent proof of an edge.',
  references:[{name:'Sample reference A',line:3.5,forOdds:-125,againstOdds:105},{name:'Sample reference B',line:3.5,forOdds:-120,againstOdds:100}],valid:true,phase:'pregame' as const,
};
const detroit = {
  id:'det',match:'Green Bay at Detroit',selection:'Detroit',line:-2.5,target:-110,
  code:'DET',color:'#8DDBF4',context:'The watch is for Detroit -2.5 only. A different spread cannot trigger it.',
  risk:'The benchmark predates the fictional injury update. A better price after that news is not necessarily better value.',
  references:[{name:'Sample reference A',line:-2.5,forOdds:-125,againstOdds:105},{name:'Sample reference B',line:-2.5,forOdds:-130,againstOdds:110}],valid:true,phase:'pregame' as const,
};
const seattle = {
  id:'sea',match:'Seattle at Los Angeles',selection:'Seattle',line:3,target:-110,
  code:'SEA',color:'#B3E886',context:'There is no current sample price on the exact spread at the selected books.',
  risk:'The displayed alternative is a different line, so it is excluded.',references:[],valid:true,phase:'pregame' as const,
};
export const snapshots:Snap[] = [
  {time:'11:42 AM',next:'11:57 AM',games:[
    {...buffalo,quotes:[{book:'DraftKings',line:3.5,odds:-105},{book:'FanDuel',line:2.5,odds:105},{book:'BetMGM',line:3.5,odds:-120}]},
    {...detroit,quotes:[{book:'DraftKings',line:-2.5,odds:-120},{book:'FanDuel',line:-3,odds:100},{book:'BetMGM',line:-2.5,odds:-125}]},
    {...seattle,quotes:[{book:'FanDuel',line:2.5,odds:-105}]},
  ]},
  {time:'11:57 AM',next:'12:12 PM',games:[
    {...buffalo,quotes:[{book:'DraftKings',line:3.5,odds:-115},{book:'BetMGM',line:3.5,odds:-120}]},
    {...detroit,quotes:[{book:'DraftKings',line:-2.5,odds:-110},{book:'FanDuel',line:-3,odds:105},{book:'BetMGM',line:-2.5,odds:-125}]},
    {...seattle,quotes:[{book:'FanDuel',line:2.5,odds:-105}]},
  ]},
  {time:'12:12 PM',next:'End of replay',games:[
    {...buffalo,quotes:[{book:'DraftKings',line:3.5,odds:-115},{book:'BetMGM',line:3.5,odds:-120}]},
    {...detroit,valid:false,quotes:[{book:'DraftKings',line:-2.5,odds:-105},{book:'FanDuel',line:-3,odds:105}],context:'New sample injury news invalidated the original watch. Reassess before relying on the price.'},
    {...seattle,phase:'closed',quotes:[{book:'FanDuel',line:3,odds:100}]},
  ]},
];
export function evaluate(game:Signal, selected:Book[]) {
  const quotes=game.quotes.filter(q=>q.line===game.line && selected.includes(q.book)).sort((a,b)=>b.odds-a.odds);
  const best=quotes[0];
  const edge=game.valid && game.phase==='pregame' && best ? estimateValue(game.line,best.odds,game.references) : null;
  const status = game.phase==='closed' ? 'Closed' : !game.valid ? 'Paused' : !best||!edge ? 'Pass'
    : best.odds>=game.target && edge.ev>=minimumDemoEdge && edge.low>0 ? 'Worth a look' : 'Wait';
  return {status, best, quotes, edge};
}
export function watchTransitions(previous:Snap, upcoming:Snap, ids:string[], books:Book[]) {
  return upcoming.games.flatMap(g=>{
    if(!ids.includes(g.id)) return [];
    const before=previous.games.find(p=>g.id===p.id);
    const now=evaluate(g,books).status;
    const old=before && evaluate(before,books).status;
    return now!==old && (now==='Worth a look'||now==='Paused') ? [{id:g.id, status:now}] : [];
  });
}
