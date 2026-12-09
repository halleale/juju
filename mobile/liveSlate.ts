export type LiveMarket='spreads'|'totals';
export type LiveLeague='nfl'|'nba'|'ncaab';
export type QuoteStatus='current'|'book_timestamp_only'|'stale'|'expired'|'unavailable';
export type ProviderQuote={
  eventId:string; home:string; away:string; kickoff:string; selection:string;
  line:number; odds:number; bookKey:string; book:string; status:QuoteStatus;
  gameUrl?:string|null;providerUpdatedAt:string|null;timestampScope:'market'|'book'|'unknown';
};
export type Move={kind:'spread'|'price';eventId:string;selection:string;bookKey:string;fromLine:number;toLine:number;
  fromOdds:number;toOdds:number;fromUpdatedAt:string;toUpdatedAt:string;keyNumber:boolean};
export type Injuries={checkedAt:string;entries:{player:string;team:string;position:string;status:string}[]};
export type Finding={eventId:string;state:'change'|'pass'|'insufficient';moves:Move[];injuries:Injuries|null};
export type Holdout={eventId:string;bookKey:string;selection:string;line:number;odds:number;at:string;
  peers:{book:string;line:number;odds:number;at:string}[]};
export type ContextPreview={eventId:string;kinds?:string[];title:string;detail:string;url:string;observedAt:string;validThrough:string};
export type ProviderSlate={status:'available'|'empty'|'unavailable';ingestedAt:string|null;quotes:ProviderQuote[];findings:Finding[];holdouts:Holdout[];contextPreviews:ContextPreview[]};
const statuses=['current','book_timestamp_only','stale','expired','unavailable'];
const scopes=['market','book','unknown'];
const markets=['draftkings','fanduel','betmgm'];
export function decodeSlate(payload:unknown,league:LiveLeague='nfl',market:LiveMarket='spreads'):ProviderSlate{
  if(!payload||typeof payload!=='object') throw new Error('Invalid response');
  const root=payload as Record<string,unknown>;
  const status=root.status;
  if(root.league!==league||root.recommendationsEnabled!==false||!Array.isArray(root.quotes)||
    (status!=='available'&&status!=='empty'&&status!=='unavailable')||(status==='available'&&root.marketScope!==market)){
    throw new Error('Invalid research response');
  }
  const quotes:ProviderQuote[]=[];
  for(const value of status==='available'?root.quotes:[]){
    if(!value||typeof value!=='object')continue;
    const q=value as Record<string,unknown>;
    if(q.market!==(market==='spreads'?'Spread':'Total')||q.league!==league||q.period!=='full_game'||q.provider!=='The Odds API'||q.recommendationEnabled!==false||
       typeof q.eventId!=='string'||!q.eventId||typeof q.home!=='string'||!q.home||typeof q.away!=='string'||!q.away||q.home===q.away||
       typeof q.selection!=='string'||!(market==='spreads'?[q.home,q.away]:['Over','Under']).includes(q.selection)||typeof q.kickoff!=='string'||!Number.isFinite(Date.parse(q.kickoff))||
       typeof q.line!=='number'||!Number.isFinite(q.line)||typeof q.odds!=='number'||!Number.isInteger(q.odds)||Math.abs(q.odds)<100||
       typeof q.bookKey!=='string'||!markets.includes(q.bookKey)||typeof q.book!=='string'||!q.book||
       typeof q.status!=='string'||!statuses.includes(q.status)||typeof q.timestampScope!=='string'||!scopes.includes(q.timestampScope))continue;
    quotes.push({eventId:q.eventId,home:q.home,away:q.away,kickoff:q.kickoff,selection:q.selection,line:q.line,odds:q.odds,
      bookKey:q.bookKey,book:q.book,gameUrl:typeof q.gameUrl==='string'?q.gameUrl:null,status:q.status as QuoteStatus,timestampScope:q.timestampScope as ProviderQuote['timestampScope'],
      providerUpdatedAt:typeof q.providerUpdatedAt==='string'?q.providerUpdatedAt:null});
  }
  const holdouts:Holdout[]=Array.isArray(root.holdouts)?root.holdouts.filter((o:unknown):o is Holdout=>
    isObject(o)&&typeof o.eventId==='string'&&typeof o.bookKey==='string'&&markets.includes(o.bookKey)&&typeof o.selection==='string'&&
    isLine(o.line)&&isOdds(o.odds)&&isTime(o.at)&&Array.isArray(o.peers)&&o.peers.length>=2&&o.peers.every((p:unknown)=>
      isObject(p)&&typeof p.book==='string'&&isLine(p.line)&&isOdds(p.odds)&&isTime(p.at))):[];
  const contextPreviews:ContextPreview[]=Array.isArray(root.contextPreviews)?root.contextPreviews.filter((row:unknown):row is ContextPreview=>
    isObject(row)&&typeof row.eventId==='string'&&typeof row.title==='string'&&typeof row.detail==='string'&&typeof row.url==='string'&&
    (row.kinds===undefined||Array.isArray(row.kinds)&&row.kinds.every(x=>typeof x==='string'))&&
    isTime(row.observedAt)&&isTime(row.validThrough)):[];
  return {status,holdouts,contextPreviews,findings:decodeFindings(root.findings),ingestedAt:typeof root.ingestedAt==='string'&&Number.isFinite(Date.parse(root.ingestedAt))?root.ingestedAt:null,quotes};
}
function isObject(v:unknown):v is Record<string,unknown>{return !!v&&typeof v==='object';}
function isTime(v:unknown):v is string{return typeof v==='string'&&Number.isFinite(Date.parse(v));}
function isLine(v:unknown):v is number{return typeof v==='number'&&Number.isFinite(v);}
function isOdds(v:unknown):v is number{return isLine(v)&&Number.isInteger(v)&&Math.abs(v)>=100;}
function decodeFindings(raw:unknown):Finding[]{
  if(!Array.isArray(raw))return [];
  const result:Finding[]=[];
  for(const f of raw){
    if(!isObject(f)||typeof f.eventId!=='string'||(f.state!=='change'&&f.state!=='pass'&&f.state!=='insufficient')||!Array.isArray(f.moves))continue;
    const moves:Move[]=f.moves.filter((m:unknown):m is Move=>isObject(m)&&m.eventId===f.eventId&&
      (m.kind==='spread'||m.kind==='price')&&typeof m.selection==='string'&&typeof m.bookKey==='string'&&markets.includes(m.bookKey)&&
      isLine(m.fromLine)&&isLine(m.toLine)&&isOdds(m.fromOdds)&&isOdds(m.toOdds)&&isTime(m.fromUpdatedAt)&&isTime(m.toUpdatedAt)&&
      Date.parse(m.fromUpdatedAt)<Date.parse(m.toUpdatedAt)&&typeof m.keyNumber==='boolean'&&
      (m.kind==='price'?m.fromLine===m.toLine&&m.fromOdds!==m.toOdds:m.fromLine!==m.toLine));
    let injuries:Injuries|null=null;
    const check=f.injuries;
    if(isObject(check)&&isTime(check.checkedAt)&&Array.isArray(check.entries)){
      const entries=check.entries.filter((row:unknown):row is Injuries['entries'][number]=>isObject(row)&&
        typeof row.player==='string'&&!!row.player&&typeof row.team==='string'&&typeof row.position==='string'&&
        typeof row.status==='string'&&['Out','Doubtful','Questionable'].includes(row.status));
      if(entries.length===check.entries.length)injuries={checkedAt:check.checkedAt,entries:entries.slice(0,3)};
    }
    result.push({eventId:f.eventId,state:f.state,moves,injuries});
  }
  return result;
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
export function groupMatchups(slate:ProviderSlate,selected:string[],now:number,includeOlder:boolean){
  const matches=new Map<string,ReturnType<typeof groupExact>>();
  for(const g of groupExact(slate.quotes,selected,now)){
    const rows=includeOlder?g.rows:g.rows.filter(q=>freshness(q,now)==='current');
    if(!rows.length)continue;
    const id=rows[0].eventId;
    const list=matches.get(id)??[];
    list.push({...g,rows});matches.set(id,list);
  }
  return [...matches].map(([id,groups])=>{
    const signal=slate.findings.find(f=>f.eventId===id);
    const offers=groups.flatMap(g=>g.rows);
    const move=signal?.state==='change'?signal.moves.find(m=>offers.some(q=>
      q.selection===m.selection&&q.bookKey===m.bookKey&&q.line===m.toLine&&q.odds===m.toOdds&&
      q.providerUpdatedAt===m.toUpdatedAt&&freshness(q,now)==='current')):undefined;
    const kick=Date.parse(groups[0].rows[0].kickoff);
    const fresh=(at:string)=>now-Date.parse(at)<=(kick-now<=3600_000?120_000:300_000)&&Date.parse(at)<=now;
    const holdout=slate.holdouts.find(h=>h.eventId===id&&h.peers.every(p=>fresh(p.at))&&offers.some(q=>
      q.bookKey===h.bookKey&&q.selection===h.selection&&q.line===h.line&&q.odds===h.odds&&q.providerUpdatedAt===h.at&&freshness(q,now)==='current'));
    const offer=holdout?offers.find(q=>q.bookKey===holdout.bookKey&&q.selection===holdout.selection&&q.line===holdout.line):
      move?offers.find(q=>q.selection===move.selection&&q.bookKey===move.bookKey&&q.line===move.toLine):
      offers.find(q=>freshness(q,now)==='current');
    const check=move?signal?.injuries:null;
    const checked=check?Date.parse(check.checkedAt):NaN;
    const injury=check&&checked<=now&&now-checked<=900_000?check:null;
    const pass=Boolean(offer&&signal?.state==='pass'&&selected.length===markets.length);
    const context=slate.contextPreviews.find(r=>r.eventId===id&&Date.parse(r.observedAt)<=now&&now<Date.parse(r.validThrough));
    return {id,groups,move,holdout,offer,injury,pass,context,kickoff:groups[0].rows[0].kickoff};
  }).sort((a,b)=>Number(!!b.holdout)-Number(!!a.holdout)||Number(!!b.move)-Number(!!a.move)||Number(!!b.offer)-Number(!!a.offer)||
    Date.parse(a.kickoff)-Date.parse(b.kickoff));
}
export function endpoint(base:string,league:LiveLeague='nfl',market:LiveMarket='spreads'){
  const url=new URL(base);
  if(!['http:','https:'].includes(url.protocol)||url.username||url.password||url.search||url.hash||
     (url.pathname!=='/'&&url.pathname!=='')) throw new Error('Invalid backend origin');
  return new URL(`/v1/slate?league=${league}&market=${market}`,url.origin).toString();
}
