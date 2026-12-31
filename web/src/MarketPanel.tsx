import { useRef, useState } from 'react';
import type { MarketAnalysis, MarketQuote } from './types';
import { formatKickoff, formatLine, formatOdds } from './format';
import { bookLabel, relativeAge } from './ux';

type Book = NonNullable<MarketAnalysis['books']>[string];
type Point = { time:number; line:number; odds?:number };
type Metric = 'line'|'odds';

function point(quote?:MarketQuote):Point | undefined {
  const time=Date.parse(quote?.observedAt || '');
  if(!Number.isFinite(time) || !Number.isFinite(quote?.line)) return;
  const odds=quote?.odds;
  return {time,line:quote!.line!,odds:typeof odds==='number' && Number.isInteger(odds) && Math.abs(odds)>=100 ? odds : undefined};
}

// Keep price-only changes. A transition often duplicates the final snapshot.
export function historyPoints(info:Book):Point[] {
  const seen=new Set<string>();
  const rows=[point(info.firstSaved), ...(info.transitions || []).map(t=>
    point({observedAt:t.at,line:t.toLine,odds:t.toOdds})),point(info.latestSaved)];
  return rows.filter((p):p is Point=>{
    if(!p) return false;
    const key=[p.time,p.line,p.odds].join('/');
    if(seen.has(key)) return false;
    seen.add(key);
    return true;
  }).sort((a,b)=>a.time-b.time);
}

function quoteText(p:Point) {
  return formatLine(p.line)+' · '+formatOdds(p.odds);
}
const timestamp=(p:Point)=>formatKickoff(new Date(p.time).toISOString());
const shortTime=new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',hour:'numeric',minute:'2-digit',month:'short',day:'numeric'});

function HistoryPlot({points,metric,team,book}:{points:Point[];metric:Metric;team:string;book:string}) {
  const [index,setIndex]=useState<number>();
  const rows=points.filter(p=>p[metric]!==undefined);
  const last=rows.length-1;
  const active=Math.min(index??last,last);
  if(!rows.length) return <p className="meta">No timestamped {metric==='line'?'spreads':'prices'} for this book.</p>;
  const selected=rows[active];
  const duration=rows[last].time-rows[0].time;
  const values=rows.map(p=>p[metric]!);
  const lo=Math.min(...values),hi=Math.max(...values);
  // +100 and -100 both represent even money. Skip the unused range between them.
  const scale=(v:number)=>metric==='odds'?v-Math.sign(v)*100:v;
  const flat=scale(lo)===scale(hi);
  const fmt=metric==='line'?formatLine:formatOdds;
  const label=metric==='line'?'Spread':'Price';
  const coords=rows.map((p,i)=>({
    x:52+238*(p.time-rows[0].time)/(duration||1),
    y:flat?59:15+88*(scale(hi)-scale(values[i]))/(scale(hi)-scale(lo))
  }));
  const summary=flat ? fmt(values[0])+' · Unchanged' :
    fmt(values[0])+' → '+fmt(values[last]);
  return <div className="quote-plot">
    {duration>0 ? <>
      <div className="plot-caption"><strong>{summary}</strong><span>{rows.length} saved points</span></div>
      {metric==='odds' && rows.some(p=>p.line!==rows[0].line) &&
        <p className="meta">The spread changed during this period. Each price applies to the spread shown below.</p>}
      <svg viewBox="0 0 306 118" role="img" aria-label={book+' · '+team+' '+label+' · '+summary}
        onClick={event=>{
          const box=event.currentTarget.getBoundingClientRect();
          const x=(event.clientX-box.left)*306/box.width;
          setIndex(coords.reduce((best,p,i)=>Math.abs(p.x-x)<Math.abs(coords[best].x-x)?i:best,0));
        }}>
        {(flat?[59]:[15,103]).map((y,i)=><g key={y}>
          <line x1="52" x2="290" y1={y} y2={y} stroke="var(--line-strong)"/>
          <text x="44" y={y+4} textAnchor="end" fill="var(--body)" fontSize="13">{fmt(i?lo:hi)}</text>
        </g>)}
        <polyline points={coords.map(p=>p.x+','+p.y).join(' ')} fill="none" stroke="var(--accent)" strokeWidth="1.5" strokeDasharray="4 4"/>
        <line x1={coords[active].x} x2={coords[active].x} y1="6" y2="112" stroke="var(--dim)" strokeDasharray="2 3"/>
        {coords.map((p,i)=><circle key={i} cx={p.x} cy={p.y} r="3" fill="var(--accent)"/>)}
        <circle cx={coords[active].x} cy={coords[active].y} r="6" fill="var(--bg)" stroke="var(--accent)" strokeWidth="3"/>
      </svg>
      <div className="plot-times"><span>{shortTime.format(rows[0].time)}</span><span>{shortTime.format(rows[last].time)}</span></div>
    </> : <p className="meta">One saved time. A second timestamp is needed to chart movement.</p>}
    <div className="point-reader">
      <button aria-label="Previous observation" disabled={active===0} onClick={()=>setIndex(active-1)}>‹</button>
      <div aria-live="polite"><strong>{quoteText(selected)}</strong><small>{timestamp(selected)}</small></div>
      <button aria-label="Next observation" disabled={active===last} onClick={()=>setIndex(active+1)}>›</button>
    </div>
    {duration>0 && <p className="meta">Tap the chart or use the arrows. Only dots are saved observations.</p>}
  </div>;
}

export function MarketPanel({market,team,selected,setSelected}:{
  market?:MarketAnalysis;team:string;selected?:string;setSelected:(key:string)=>void;
}) {
  const [metric,setMetric]=useState<Metric>('line');
  const selector=useRef<HTMLSelectElement>(null);
  const books=Object.entries(market?.books||{});
  const chosen=books.find(([key])=>key===selected)||books[0];
  if(market?.state!=='observed'||!chosen) return <section className="panel"><h3>Saved line movement</h3>
    <p className="empty">No verified saved market history.</p></section>;
  const [key,info]=chosen;
  const points=historyPoints(info);
  const rows=books.flatMap(([name,book])=>{
    const latest=point(book.latestSaved);
    return latest?.odds===undefined?[]:[{name,latest}];
  }).sort((a,b)=>b.latest.line-a.latest.line || b.latest.odds!-a.latest.odds!);
  return <div className="market-layout">
    <section className="panel market-chart">
      <h3>Saved line movement</h3>
      <p className="market-team">{team} spread</p>
      <label>Sportsbook<select ref={selector} value={key} onChange={e=>setSelected(e.target.value)}>
        {books.map(([name])=><option key={name} value={name}>{bookLabel(name)}</option>)}
      </select></label>
      <div className="market-switch" role="group" aria-label="Chart metric">
        {(['line','odds'] as const).map(value=><button key={value} aria-pressed={metric===value}
          onClick={()=>setMetric(value)}>{value==='line'?'Spread':'Price'}</button>)}
      </div>
      <HistoryPlot key={key+':'+metric} points={points} metric={metric} team={team} book={bookLabel(key)}/>
      {points.length>0&&<details className="quote-log"><summary>Saved observations ({points.length})</summary>
        <ol>{points.map((p,i)=><li key={i}><span>{timestamp(p)}</span><strong>{quoteText(p)}</strong></li>)}</ol>
      </details>}
    </section>
    <section className="panel book-panel">
      <h3>Saved sportsbook comparison</h3>
      <p className="meta">{team} · Latest saved quotes. Compare prices at the same spread. Times vary by book.</p>
      {!rows.length?<p className="empty">No complete saved sportsbook quotes.</p>:
        <div className="saved-books" role="table" aria-label="Saved sportsbook quotes">
          <div className="saved-book-row" role="row"><span role="columnheader">Book</span><span role="columnheader">Spread · Price</span><span role="columnheader">Saved</span></div>
          {rows.map(({name,latest})=><div role="row" className={'saved-book-row'+(name===key?' selected-book':'')} key={name}>
            <span role="cell"><button aria-pressed={name===key} onClick={()=>{
              setSelected(name);
              selector.current?.focus({preventScroll:true});
              selector.current?.scrollIntoView({block:'center'});
            }}>{bookLabel(name)}</button></span>
            <strong role="cell">{quoteText(latest)}</strong>
            <span role="cell" title={timestamp(latest)}>{relativeAge(new Date(latest.time).toISOString())}</span>
          </div>)}
        </div>}
      <p className="meta">Select a book to see its history. The first saved quote may differ from the opening line.</p>
    </section>
  </div>;
}
