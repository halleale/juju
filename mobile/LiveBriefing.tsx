import React,{useCallback,useEffect,useRef,useState} from 'react';
import {AppState,Pressable,StyleSheet,Text,View} from 'react-native';
import type {Book} from './briefing';
import {decodeSlate,endpoint,freshness,groupExact} from './liveSlate';
import type {ProviderSlate,QuoteStatus} from './liveSlate';
import {oddsLabel} from './odds';

export const researchOrigin=process.env.EXPO_PUBLIC_RESEARCH_API_URL?.trim()??'';
const keys:Record<Book,string>={DraftKings:'draftkings',FanDuel:'fanduel',BetMGM:'betmgm'};
const labels:Record<QuoteStatus,string>={current:'Current',book_timestamp_only:'Book timestamp only',stale:'Stale',unavailable:'Unverified',expired:'Expired'};
const date=(s:string|null)=>s?new Date(s).toLocaleTimeString([], {hour:'numeric',minute:'2-digit',timeZoneName:'short'}):'Not known';
const kickoff=(s:string)=>new Date(s).toLocaleString([], {weekday:'short',hour:'numeric',minute:'2-digit',timeZoneName:'short'});
const line=(n:number)=>n>0?'+'+n:String(n);
type LoadState={kind:'loading'|'idle'|'error';data:null}|{kind:'ready';data:ProviderSlate};

export default function LiveBriefing({selected,onPreferences}:{selected:Book[];onPreferences:()=>void}){
  const [state,setState]=useState<LoadState>({kind:researchOrigin?'loading':'idle',data:null});
  const [now,setNow]=useState(Date.now);
  const [includeOther,setIncludeOther]=useState(false);
  const [showAll,setShowAll]=useState(false);
  const controller=useRef<AbortController|null>(null);
  const refresh=useCallback(async()=>{
    if(!researchOrigin)return;
    controller.current?.abort();
    const request=new AbortController();
    controller.current=request;
    setState({kind:'loading',data:null});
    const timeout=setTimeout(()=>{request.abort();if(controller.current===request)setState({kind:'error',data:null});},8000);
    try{
      const response=await fetch(endpoint(researchOrigin),{signal:request.signal,headers:{Accept:'application/json'}});
      if(!response.ok)throw new Error('Backend unavailable');
      const data=decodeSlate(await response.json());
      if(controller.current===request&&!request.signal.aborted){
        setNow(Date.now());
        setState({kind:'ready',data});
      }
    }catch{
      if(controller.current===request&&!request.signal.aborted)setState({kind:'error',data:null});
    }finally{clearTimeout(timeout);}
  },[]);
  useEffect(()=>{
    void refresh();
    const timer=setInterval(()=>setNow(Date.now()),15000);
    const listener=AppState.addEventListener('change',s=>{if(s==='active'){setNow(Date.now());void refresh();}});
    return ()=>{controller.current?.abort();controller.current=null;clearInterval(timer);listener.remove();};
  },[refresh]);
  const quotes=state.data?.quotes??[];
  const groups=groupExact(quotes,selected.map(b=>keys[b]),now);
  const currentCount=groups.filter(g=>g.rows.some(q=>freshness(q,now)==='current')).length;
  const olderCount=groups.reduce((n,g)=>n+g.rows.filter(q=>freshness(q,now)!=='current').length,0);
  const visible=groups.map(g=>({...g,rows:includeOther?g.rows:g.rows.filter(q=>freshness(q,now)==='current')})).filter(g=>g.rows.length>0);
  const display=showAll?visible:visible.slice(0,6);
  return <View style={styles.wrap}>
    <View style={styles.headingRow}><View style={styles.fill}>
      <Text style={styles.kicker}>NFL  /  PREGAME SPREADS</Text>
      <Text accessibilityRole="header" style={styles.title}>Market research</Text>
    </View>{researchOrigin&&<Pressable accessibilityRole="button" style={styles.button} onPress={()=>void refresh()}><Text style={styles.buttonText}>Refresh</Text></Pressable>}</View>
    <Text style={styles.body}>Exact-line sportsbook comparisons. Research only; recommendations are off.</Text>
    <View style={styles.info}><Text style={styles.infoLabel}>Quote source: The Odds API</Text><Text style={styles.body}>Snapshot received {date(state.data?.ingestedAt??null)} · {selected.length} of 3 books selected</Text></View>
    {state.kind==='idle'&&<View style={styles.card}><Text accessibilityRole="header" style={styles.subtitle}>Live data isn’t configured</Text><Text style={styles.body}>Connect the private research server to see real quotes. Demo remains a separate fictional replay.</Text></View>}
    {state.kind==='loading'&&<Text accessibilityLiveRegion="polite" style={styles.body}>Checking the latest saved snapshot…</Text>}
    {state.kind==='error'&&<View style={styles.card}><Text accessibilityRole="header" style={styles.subtitle}>Couldn’t reach the research server</Text><Text style={styles.body}>No quotes shown. Retry when the server is reachable.</Text></View>}
    {state.kind==='ready'&&<View style={styles.wrap}>
      <View style={styles.headingRow}><Text accessibilityRole="header" style={styles.subtitle}>{currentCount} current exact {currentCount===1?'line':'lines'}</Text><Pressable accessibilityRole="button" style={styles.button} onPress={onPreferences}><Text style={styles.buttonText}>Your books</Text></Pressable></View>
      {selected.length===0?<Text style={styles.body}>Select at least one book to see prices.</Text>:!currentCount?<Text style={styles.body}>{state.data.status==='unavailable'?'No spread snapshot collected yet.':olderCount?'No quote meets the freshness standard. Book-level timestamps don’t verify individual prices.':'No eligible pregame spread quotes from your selected books.'}</Text>:null}
      {!!olderCount&&<Pressable accessibilityRole="button" accessibilityState={{expanded:includeOther}} style={styles.button} onPress={()=>{setIncludeOther(v=>!v);setShowAll(false);}}><Text style={styles.buttonText}>{includeOther?'Hide older or unverified quotes':`Show ${olderCount} older or unverified quotes`}</Text></Pressable>}
      {display.map(({key,rows})=><View key={key} style={styles.card}>
        <Text style={styles.kicker}>{rows[0].away} at {rows[0].home} · {kickoff(rows[0].kickoff)}</Text>
        <Text accessibilityRole="header" style={styles.subtitle}>{rows[0].selection} {line(rows[0].line)}</Text>
        {rows.map(q=>{const status=freshness(q,now);return <View key={q.bookKey} style={styles.offer}>
          <View style={styles.fill}><Text style={styles.book}>{q.book}</Text><Text style={styles.body}>{labels[status]} · {date(q.providerUpdatedAt)}</Text></View>
          <Text style={[styles.price,status!=='current'&&styles.old]}>{oddsLabel(q.odds)}</Text>
        </View>;})}
      </View>)}
      {visible.length>6&&<Pressable accessibilityRole="button" style={styles.button} onPress={()=>setShowAll(v=>!v)}><Text style={styles.buttonText}>{showAll?'Show fewer lines':`Show all ${visible.length} lines`}</Text></Pressable>}
    </View>}
    <Text style={styles.body}>Only market-level timestamps count as current. Refresh reads the shared cache and doesn’t call the odds provider.</Text>
  </View>;
}
const styles=StyleSheet.create({
 wrap:{gap:10},fill:{flex:1,minWidth:0},headingRow:{flexDirection:'row',alignItems:'center',justifyContent:'space-between',gap:8},
 kicker:{color:'#355787',fontSize:11,fontWeight:'800'},title:{color:'#102340',fontSize:30,fontWeight:'900',letterSpacing:-.9},
 subtitle:{color:'#102340',fontSize:17,fontWeight:'800'},body:{fontSize:13,lineHeight:19,color:'#415675'},
 info:{borderRadius:8,padding:11,backgroundColor:'#E7F0FF',gap:3},infoLabel:{color:'#123F7F',fontWeight:'800',fontSize:13},
 card:{backgroundColor:'#FFFFFF',borderColor:'#D9E3F1',borderWidth:1,borderRadius:9,padding:11,gap:6},
 offer:{flexDirection:'row',justifyContent:'space-between',alignItems:'center',borderTopWidth:1,borderColor:'#E1E9F3',paddingVertical:7,gap:8},
 book:{color:'#102340',fontSize:14,fontWeight:'700'},price:{color:'#0B55BB',fontSize:20,fontWeight:'900',fontVariant:['tabular-nums']},old:{color:'#526787'},
 button:{borderWidth:1,borderColor:'#B9D1F6',borderRadius:6,minHeight:44,paddingHorizontal:10,alignSelf:'flex-start',justifyContent:'center',backgroundColor:'#F8FBFF'},
 buttonText:{color:'#0B55BB',fontSize:13,fontWeight:'800'},
});
