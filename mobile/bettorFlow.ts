import {freshness} from './liveSlate.ts';
import type {LiveLeague,LiveMarket,ProviderQuote} from './liveSlate.ts';
export type Watch={id:string;eventId:string;league:LiveLeague;market:LiveMarket;home:string;away:string;kickoff:string;
  selection:string;bookKey:string;book:string;line:number;minimumOdds:number};
export const bookNames={draftkings:'DraftKings',fanduel:'FanDuel',betmgm:'BetMGM'} as const;
export const leagueOptions=['nfl','nba','ncaab'] as const;
export const marketOptions=['spreads','totals'] as const;
export const DEFAULT_BOOKS=['DraftKings','FanDuel','BetMGM'] as const;
export type PrefBook=typeof DEFAULT_BOOKS[number];
export type Profile={league:LiveLeague;market:LiveMarket;books:PrefBook[];watches:Watch[]};
export const defaultProfile:Profile={league:'nfl',market:'spreads',books:[...DEFAULT_BOOKS],watches:[]};

export function watchFrom(q:ProviderQuote,league:LiveLeague,market:LiveMarket):Watch{
  return {id:JSON.stringify([league,market,q.eventId,q.bookKey,q.selection,q.line,q.kickoff]),
    eventId:q.eventId,league,market,home:q.home,away:q.away,kickoff:q.kickoff,selection:q.selection,
    bookKey:q.bookKey,book:q.book,line:q.line,minimumOdds:q.odds};
}
export function watchState(w:Watch, quotes:ProviderQuote[], now:number, seen:boolean){
  if(now>=Date.parse(w.kickoff))return 'Closed';
  if(!seen)return 'Not verified';
  const current=quotes.filter(q=>q.eventId===w.eventId&&q.kickoff===w.kickoff&&q.home===w.home&&q.away===w.away&&q.bookKey===w.bookKey&&
    q.selection===w.selection&&freshness(q,now)==='current');
  return current.some(q=>q.line===w.line&&q.odds>=w.minimumOdds)?'Target available':current.length?'Target not met':'Not verified';
}
export function storedProfile(value:string|null):Profile{
  try{
    const p=JSON.parse(value??'null') as Profile|null;
    if(!p||!leagueOptions.includes(p.league)||!marketOptions.includes(p.market)||!Array.isArray(p.books)||!Array.isArray(p.watches))return defaultProfile;
    const watches=p.watches.filter(w=>w&&typeof w.id==='string'&&typeof w.eventId==='string'&&
      leagueOptions.includes(w.league)&&marketOptions.includes(w.market)&&Object.hasOwn(bookNames,w.bookKey)&&
      typeof w.home==='string'&&typeof w.away==='string'&&typeof w.selection==='string'&&typeof w.book==='string'&&
      Number.isFinite(Date.parse(w.kickoff))&&Number.isFinite(w.line)&&Number.isInteger(w.minimumOdds)&&Math.abs(w.minimumOdds)>=100);
    return {league:p.league,market:p.market,books:[...new Set(p.books.filter(b=>DEFAULT_BOOKS.includes(b)))],watches:watches.slice(0,30)};
  }catch{return defaultProfile;}
}
export function scoreEvidence(q:ProviderQuote,now:number,peerCount:number,hasMove:boolean,hasContext:boolean|number){
  if(freshness(q,now)!=='current'||(!hasMove&&peerCount<2))return null;
  const age=now-Date.parse(q.providerUpdatedAt??'');
  const fresh=age<=60_000?35:20;
  const confirmation=peerCount>=2?40:20;
  const context=typeof hasContext==='number'?Math.max(0,Math.min(25,hasContext)):hasContext?25:0;
  return {score:fresh+confirmation+context,fresh,confirmation,context};
}
const home:Record<string,string>={
  draftkings:'https://sportsbook.draftkings.com/',fanduel:'https://sportsbook.fanduel.com/',betmgm:'https://sports.betmgm.com/',
};
export function gameDestination(book:string,raw:string|null|undefined){
  if(!Object.hasOwn(home,book))return null;
  try{
    if(raw&&!/[\s\\?#%]/.test(raw)&&raw.length<=300){
      const u=new URL(raw);
      const allowed=book==='draftkings'?[new URL(home[book]).hostname]:[new URL(home[book]).hostname,
        ...(book==='fanduel'?['sportsbook.ny.fanduel.com','sportsbook.nj.fanduel.com']:['sports.ny.betmgm.com','sports.nj.betmgm.com'])];
      const route=book==='draftkings'?/^\/(?:event|game)\/(?:[\w-]+\/)?[\w-]+\/?$/:
        book==='fanduel'?/^\/(?:basketball|football)\/[\w-]+\/[\w-]*[0-9][\w-]*\/?$/:
        /^\/en\/sports\/(?:events?|event-details)\/[\w-]+\/?$/;
      if(u.protocol==='https:'&&allowed.includes(u.host)&&!u.username&&!u.password&&route.test(u.pathname))return {url:u.href,game:true};
    }
  }catch{/* use known homepage */}
  return {url:home[book],game:false};
}
