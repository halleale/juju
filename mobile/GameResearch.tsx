import React,{useEffect,useState} from 'react';
import {Linking,Pressable,StyleSheet,Text,View} from 'react-native';
import {oddsLabel} from './odds';
import {endpoint,freshness} from './liveSlate';
import type {LiveLeague,LiveMarket,ProviderQuote} from './liveSlate';
import {type,ui} from './visual';
import {compareBenchmark,researchCoverage} from './researchDesk';
import type {AngleKind} from './researchDesk';
import {friendlyContext} from './matchup';
import SavedTrend from './SavedTrend';
import {savedTrend} from './trend';


type Tick={line:number;odds:number;at:string};
type Offer=Tick&{book:string;bookKey:string;selection:string;history:Tick[];lag:(Tick&{book:string})[];
  marketProbability:number|null;breakEven:number;references:{book:string;forOdds:number;againstOdds:number;fair:number;at:string}[]};
type Context={kind?:AngleKind;title:string;detail:string;url:string;secondaryUrl:string|null;observedAt:string;validThrough:string};
type Result={offers:Offer[];contexts:Context[]};
const percent=(n:number)=>(n*100).toFixed(1)+'%';
const time=(s:string)=>new Date(s).toLocaleString([], {month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
const finite=(v:unknown):v is number=>typeof v==='number'&&Number.isFinite(v);
const ts=(v:unknown):v is string=>typeof v==='string'&&Number.isFinite(Date.parse(v));
const tick=(x?:Tick)=>!!x&&finite(x.line)&&finite(x.odds)&&Number.isInteger(x.odds)&&Math.abs(x.odds)>=100&&ts(x.at);
const prob=(v:unknown):v is number=>finite(v)&&v>0&&v<1;
const safe=(s:string)=>{try{const u=new URL(s);return u.protocol==='https:'&&!u.username&&!u.password;}catch{return false;}};

function parse(s:unknown,league:LiveLeague,market:LiveMarket,event:string):Result{
  const r=s as Result&{league:string;market:string;eventId:string;recommendationsEnabled:boolean};
  if(!r||r.league!==league||r.market!==market||r.eventId!==event||r.recommendationsEnabled!==false||!Array.isArray(r.offers)||!Array.isArray(r.contexts))throw Error('Bad evidence');
  return {
    offers:r.offers.filter(a=>tick(a)&&typeof a.book==='string'&&typeof a.bookKey==='string'&&typeof a.selection==='string'&&prob(a.breakEven)&&
      Array.isArray(a.history)&&a.history.every(tick)&&Array.isArray(a.lag)&&a.lag.every(x=>tick(x)&&typeof x.book==='string')&&
      Array.isArray(a.references)&&a.references.every(x=>x&&typeof x.book==='string'&&finite(x.forOdds)&&finite(x.againstOdds)&&prob(x.fair)&&ts(x.at))&&
      (a.marketProbability===null||prob(a.marketProbability))),
    contexts:r.contexts.filter(c=>c&&typeof c.title==='string'&&typeof c.detail==='string'&&safe(c.url)&&ts(c.observedAt)&&ts(c.validThrough)),
  };
}
export default function GameResearch({origin,event,league,market,quotes,now,scan,focus,confidence}:{
  origin:string;event:string;league:LiveLeague;market:LiveMarket;quotes:ProviderQuote[];now:number;scan?:string|null;focus?:ProviderQuote;confidence?:number;
}){
  const [data,setData]=useState<Result|null>(null);
  const [failed,setFailed]=useState(false);
  const [linkError,setLinkError]=useState(false);
  const [choice,setChoice]=useState('');
  const [tab,setTab]=useState<'Why'|'What could change it'|'Line history'>('Why');
  useEffect(()=>{
    const request=new AbortController();
    const url=new URL('/v1/game-analysis',endpoint(origin,league,market));
    url.searchParams.set('event',event);url.searchParams.set('league',league);url.searchParams.set('market',market);
    const limit=setTimeout(()=>{request.abort();setFailed(true);},8000);
    void fetch(url.toString(),{signal:request.signal,headers:{Accept:'application/json'}}).then(async response=>{
      if(!response.ok)throw Error('Evidence not available');
      const payload=parse(await response.json(),league,market,event);
      if(!request.signal.aborted)setData(payload);
    }).catch(()=>{if(!request.signal.aborted)setFailed(true);}).finally(()=>clearTimeout(limit));
    return ()=>{clearTimeout(limit);request.abort();};
  },[origin,event,league,market,scan]);
  if(!data)return <Text style={s.text}>{failed?'Couldn’t load the game analysis.':'Loading saved game analysis…'}</Text>;
  const current=data.offers.filter(o=>quotes.some(q=>q.bookKey===o.bookKey&&q.selection===o.selection&&q.line===o.line&&q.odds===o.odds&&q.providerUpdatedAt===o.at&&freshness(q,now)==='current'));
  const id=(o:Offer)=>JSON.stringify([o.bookKey,o.selection,o.line,o.odds]);
  const preferred=focus?current.find(o=>o.bookKey===focus.bookKey&&o.selection===focus.selection&&o.line===focus.line&&o.odds===focus.odds):null;
  const offer=current.find(o=>id(o)===choice)??preferred??current.find(o=>o.lag.length>=2)??current[0];
  const history=offer?savedTrend(offer.history,now)?.rows??[]:[];
  const kickoff=Date.parse(quotes[0]?.kickoff);
  const fresh=(at:string)=>now<kickoff&&now>=Date.parse(at)&&now-Date.parse(at)<=(kickoff-now<=3600_000?120_000:300_000);
  const lag=offer?.lag.filter(x=>fresh(x.at))??[];
  const refs=offer?.references.filter(x=>fresh(x.at))??[];
  const estimate=refs.length===offer?.references.length?offer.marketProbability:null;
  const fmt=(n:number)=>market==='spreads'&&n>0?'+'+n:String(n);
  const of=(v:Tick)=>`${fmt(v.line)} (${oddsLabel(v.odds)})`;
  const notes=data.contexts.filter(c=>Date.parse(c.observedAt)<=now&&now<Date.parse(c.validThrough));
  const coverage=researchCoverage(league,market,new Set(notes.map(r=>r.kind??(r.title==='Rest and schedule'?'rest':'unknown'))));
  const other=offer?current.find(o=>o.selection!==offer.selection&&o.bookKey===offer.bookKey&&
    (market==='totals'?o.line===offer.line:o.line===-offer.line)):undefined;
  const benchmark=offer?compareBenchmark(estimate,offer.breakEven):null;
  const lineupGap=notes.find(n=>n.kind==='availability'&&/\b(?:Questionable|Doubtful|Game Time Decision)\b/i.test(n.detail));
  const open=(url:string)=>{if(safe(url))void Linking.openURL(url).catch(()=>setLinkError(true));};
  return <View style={s.box}>
    <View style={s.tabs} accessibilityLabel="Research sections">
      {(['Why','What could change it','Line history'] as const).map(name=>
        <Pressable accessibilityRole="button" key={name} accessibilityState={{selected:tab===name}}
          onPress={()=>setTab(name)} style={[s.tab,tab===name&&s.tabOn]}>
          <Text style={[s.tabText,tab===name&&s.tabTextOn]}>{name}</Text>
        </Pressable>)}
    </View>
    {tab==='Why'&&<>
    {!offer?<Text style={s.text}>No exact offer is current enough to assess.</Text>:<>
      <View style={s.signal}>
        <Text style={s.strong}>{offer.selection} {of(offer)} · {offer.book}</Text>
        <Text style={s.text}>{lag.length>=2?'Better number than the books tracked. Not a side recommendation.':'No verified price advantage at this number.'}</Text>
        {offer===preferred&&confidence!==undefined&&<Text style={s.text}>Evidence confidence {confidence}/100. Measures the quality of this case, not the chance of winning.</Text>}
      </View>
      <View style={s.section}>
        <Text style={s.strong}>What the market did</Text>
        {lag.length>=2?<Text style={s.text}>{lag.map(p=>`${p.book} moved to ${of(p)} at ${time(p.at)}`).join('; ')}. {offer.book} kept the better number without a worse payout.</Text>:
          <Text style={s.text}>No verified advantage versus two moving books. A move alone isn’t a reason to take the side.</Text>}
        <Text style={s.text}>Quote last verified {time(offer.at)} · The Odds API.</Text>
      </View>
      <View style={s.section}>
        <Text style={s.strong}>What the price tells us</Text>
        <Text style={s.text}>{benchmark?.summary}</Text>
        {lag.length>=2&&<Text style={s.text}>This comparison expires if the book worsens the number or price.</Text>}
      </View>
      <View style={s.section}>
        <Text style={s.strong}>What about the other side?</Text>
        <Text style={s.text}>{other?`${offer.book} lists ${other.selection} ${of(other)} on the same line. That’s the opposing offer, not a recommendation.`:
          'No fresh opposite-side quote at this exact number in the selected book. Juju won’t compare different lines as if they were the same.'}</Text>
      </View>
    </>}
    </>}
    {tab==='What could change it'&&<View style={s.section}>
      <Text accessibilityRole="header" style={s.strong}>What Juju will recheck</Text>
      <Text style={s.text}>A confirmed lineup update or a materially different price can change the research. Neither is enough on its own to make a pick.</Text>
      {!!lineupGap&&<Text style={s.text}>Lineup uncertainty: {lineupGap.detail} Juju hasn’t measured the player’s impact on this line.</Text>}
      <Text style={s.strong}>Sources and gaps</Text>
      {coverage.map(a=>{
        const rows=notes.filter(n=>n.kind===a.id||(!n.kind&&n.title==='Rest and schedule'&&a.id==='rest'));
        return <View key={a.id} style={s.note}>
          <View style={s.angleHead}><Text style={s.strong}>{a.title}</Text><Text style={[s.badge,a.state==='sourced'&&s.good]}>{a.state==='sourced'?'Sourced':a.state==='not-applicable'?'Not used':'Not verified'}</Text></View>
          {a.state==='not-applicable'?<Text style={s.text}>Not part of this market’s evaluation.</Text>:rows.length?rows.map((row,i)=>
            <View style={s.source} key={row.url+row.detail+i}>
              <Text style={s.text}>{friendlyContext(row.title,row.detail)}</Text>
              {row.title==='Rest and schedule'&&<Text style={s.text}>{row.detail}</Text>}
              <Text style={s.caption}>{row.title} · {time(row.observedAt)}. Context alone does not show what caused the move.</Text>
              <View style={s.options}>
                <Pressable accessibilityRole="link" onPress={()=>open(row.url)} style={s.chip}><Text style={s.link}>View source</Text></Pressable>
                {!!row.secondaryUrl&&safe(row.secondaryUrl)&&<Pressable accessibilityRole="link" onPress={()=>open(row.secondaryUrl!)} style={s.chip}><Text style={s.link}>Venue source</Text></Pressable>}
              </View>
            </View>):<Text style={s.text}>{a.missing}</Text>}
        </View>;
      })}
    </View>}
    {tab==='Line history'&&!offer&&<Text style={s.text}>No exact offer is current enough to show a verified history.</Text>}
    {tab==='Line history'&&offer&&<View style={s.section}>
      <Text accessibilityRole="header" style={s.strong}>Compare offers and line history</Text>
      <View style={s.options}>
        {current.map(o=><Pressable key={id(o)} accessibilityRole="button" accessibilityState={{selected:o===offer}}
          onPress={()=>setChoice(id(o))} style={[s.chip,o===offer&&s.on]}><Text style={s.text}>{o.selection} {fmt(o.line)} · {o.book}</Text></Pressable>)}
      </View>
      <Text style={s.strong}>Saved line history · {offer.book}</Text>
      {history.length>1?<View>
        <SavedTrend history={history} cutoff={now} format={fmt}/>
        <View style={s.historyRow}><Text style={s.historyAt}>Saved quote</Text><Text style={s.historyValue}>Line</Text><Text style={s.historyValue}>Price</Text></View>
        {history.map((x,i)=><View key={x.at} style={s.historyRow}>
          <Text style={s.historyAt}>{i===0?'First observed · ':i===history.length-1?'Latest · ':''}{time(x.at)}</Text>
          <Text style={s.historyValue}>{fmt(x.line)}</Text><Text style={s.historyValue}>{oddsLabel(x.odds)}</Text>
        </View>)}
        <Text style={s.caption}>First observed is not necessarily the opening line.</Text>
      </View>:<Text style={s.text}>Not enough verified observations to show movement.</Text>}
      <Text style={s.strong}>At this exact price</Text>
      <Text style={s.text}>{percent(offer.breakEven)} break-even{Number.isInteger(offer.line)?' on decisions, excluding pushes':''}. {estimate===null?'No independent exact-number benchmark yet.':
        `Other books imply ${percent(estimate)} after removing their margin. This is a market comparison, not Juju’s forecast.`}</Text>
      {(estimate===null?[]:refs).map(ref=><Text key={ref.book} style={s.text}>{ref.book}: {oddsLabel(ref.forOdds)} / {oddsLabel(ref.againstOdds)} → {percent(ref.fair)}</Text>)}
    </View>}
    {linkError&&<Text style={s.text}>Couldn’t open the evidence source.</Text>}
  </View>;
}

const s=StyleSheet.create({
 tabs:{flexDirection:'row',flexWrap:'wrap',gap:4,borderBottomWidth:1,borderColor:ui.stroke},
 tab:{paddingHorizontal:8,minHeight:44,justifyContent:'center',borderBottomWidth:2,borderBottomColor:'transparent'},
 tabOn:{borderBottomColor:ui.green},tabText:{fontFamily:type.family,color:ui.muted,fontWeight:'600',fontSize:13},
 tabTextOn:{color:ui.ink},historyRow:{flexDirection:'row',gap:8,alignItems:'center',minHeight:38,borderBottomWidth:1,borderColor:ui.stroke},
 historyAt:{flex:1,fontFamily:type.family,color:ui.muted,fontSize:12},historyValue:{minWidth:50,textAlign:'right',fontFamily:type.family,color:ui.ink,fontSize:13,fontVariant:['tabular-nums']},

 box:{gap:13},
 text:{fontFamily:type.family,color:ui.muted,fontSize:14,lineHeight:22},strong:{fontFamily:type.family,color:ui.ink,fontWeight:'600',fontSize:14},
 options:{flexDirection:'row',flexWrap:'wrap',gap:5},chip:{minHeight:44,justifyContent:'center',paddingHorizontal:8,borderRadius:6,borderWidth:1,borderColor:ui.stroke,backgroundColor:ui.paper},
 on:{backgroundColor:ui.soft,borderColor:ui.weak},signal:{padding:9,gap:4,borderRadius:10,backgroundColor:ui.blueLight},note:{gap:4,borderTopWidth:1,borderColor:ui.stroke,paddingTop:8},
 section:{gap:6,borderTopWidth:1,borderColor:ui.stroke,paddingTop:10},angleHead:{flexDirection:'row',justifyContent:'space-between',alignItems:'center',gap:6},
 badge:{fontFamily:type.family,fontSize:10,fontWeight:'700',color:ui.muted,backgroundColor:ui.paper,paddingHorizontal:6,paddingVertical:3,borderRadius:4},good:{color:ui.green,backgroundColor:ui.greenBg},
 source:{gap:4,paddingVertical:3},caption:{fontFamily:type.family,fontSize:11,lineHeight:16,color:ui.muted},
 link:{color:ui.ink,fontWeight:'700'},
});
