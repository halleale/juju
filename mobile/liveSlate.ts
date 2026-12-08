export type QuoteStatus='current'|'book_timestamp_only'|'stale'|'expired'|'unavailable';
export type ProviderQuote={
  eventId:string; home:string; away:string; kickoff:string; selection:string;
  line:number; odds:number; bookKey:string; book:string; status:QuoteStatus;
  providerUpdatedAt:string|null;timestampScope:'market'|'book'|'unknown';
};
export type ProviderSlate={status:'available'|'empty'|'unavailable';ingestedAt:string|null;quotes:ProviderQuote[]};
const statuses=['current','book_timestamp_only','stale','expired','unavailable'];
const scopes=['market','book','unknown'];
const markets=['draftkings','fanduel','betmgm'];
export function decodeSlate(payload:unknown):ProviderSlate{
  if(!payload||typeof payload!=='object') throw new Error('Invalid response');
  const root=payload as Record<string,unknown>;
  const status=root.status;
  if(root.league!=='nfl'||root.recommendationsEnabled!==false||!Array.isArray(root.quotes)||
    (status!=='available'&&status!=='empty'&&status!=='unavailable')||(status==='available'&&root.marketScope!=='spreads')){
    throw new Error('Invalid research response');
  }
  const quotes:ProviderQuote[]=[];
  for(const value of status==='available'?root.quotes:[]){
    if(!value||typeof value!=='object')continue;
    const q=value as Record<string,unknown>;
    if(q.market!=='Spread'||q.league!=='nfl'||q.period!=='full_game'||q.provider!=='The Odds API'||q.recommendationEnabled!==false||
       typeof q.eventId!=='string'||!q.eventId||typeof q.home!=='string'||!q.home||typeof q.away!=='string'||!q.away||q.home===q.away||
       typeof q.selection!=='string'||![q.home,q.away].includes(q.selection)||typeof q.kickoff!=='string'||!Number.isFinite(Date.parse(q.kickoff))||
       typeof q.line!=='number'||!Number.isFinite(q.line)||typeof q.odds!=='number'||!Number.isInteger(q.odds)||Math.abs(q.odds)<100||
       typeof q.bookKey!=='string'||!markets.includes(q.bookKey)||typeof q.book!=='string'||!q.book||
       typeof q.status!=='string'||!statuses.includes(q.status)||typeof q.timestampScope!=='string'||!scopes.includes(q.timestampScope))continue;
    quotes.push({eventId:q.eventId,home:q.home,away:q.away,kickoff:q.kickoff,selection:q.selection,line:q.line,odds:q.odds,
      bookKey:q.bookKey,book:q.book,status:q.status as QuoteStatus,timestampScope:q.timestampScope as ProviderQuote['timestampScope'],
      providerUpdatedAt:typeof q.providerUpdatedAt==='string'?q.providerUpdatedAt:null});
  }
  return {status,ingestedAt:typeof root.ingestedAt==='string'&&Number.isFinite(Date.parse(root.ingestedAt))?root.ingestedAt:null,quotes};
}
export function freshness(q:ProviderQuote,now:number):QuoteStatus{
  const kickoff=Date.parse(q.kickoff);
  if(!Number.isFinite(kickoff)||now>=kickoff||q.status==='expired')return 'expired';
  const updated=q.providerUpdatedAt?Date.parse(q.providerUpdatedAt):NaN;
  if(!Number.isFinite(updated)||updated>now||q.status==='unavailable'||q.timestampScope==='unknown')return 'unavailable';
  const limit=kickoff-now<=3600_000?120_000:300_000;
  if(q.status==='stale'||now-updated>limit)return 'stale';
  return q.timestampScope==='market'&&q.status==='current'?'current':'book_timestamp_only';
}
export function groupExact(quotes:ProviderQuote[],selected:string[],now:number){
  const byKey=new Map<string,ProviderQuote[]>();
  for (const q of quotes) {
    if(!selected.includes(q.bookKey)||freshness(q,now)==='expired')continue;
    const key=JSON.stringify([q.eventId,q.selection,q.line]);
    const group=byKey.get(key)??[];
    group.push(q);
    byKey.set(key,group);
  }
  const order:Record<QuoteStatus,number>={current:0,book_timestamp_only:1,stale:2,unavailable:3,expired:4};
  return [...byKey.entries()].map(([key,all])=>{
    const seen=new Set<string>();
    const rows=all.sort((a,b)=>order[freshness(a,now)]-order[freshness(b,now)]||b.odds-a.odds)
      .filter(q=>!seen.has(q.bookKey)&&Boolean(seen.add(q.bookKey)));
    return {key,rows};
  }).sort((a,b)=>order[freshness(a.rows[0],now)]-order[freshness(b.rows[0],now)]||
    Date.parse(a.rows[0].kickoff)-Date.parse(b.rows[0].kickoff));
}
export function endpoint(base:string){
  const url=new URL(base);
  if(!['http:','https:'].includes(url.protocol)||url.username||url.password||url.search||url.hash||
     (url.pathname!=='/'&&url.pathname!=='')) throw new Error('Invalid backend origin');
  return new URL('/v1/slate?league=nfl&market=spreads',url.origin).toString();
}
