import React,{useCallback,useEffect,useRef,useState} from 'react';
import {AppState,Linking,Pressable,StyleSheet,Text,View} from 'react-native';
import type {Book} from './briefing';
import {decodeSlate,endpoint,freshness,groupMatchups} from './liveSlate';
import type {LiveLeague,LiveMarket,ProviderSlate,QuoteStatus} from './liveSlate';
import {oddsLabel} from './odds';
import GameResearch from './GameResearch';
import {gameDestination,scoreEvidence,watchFrom} from './bettorFlow';
import type {Watch} from './bettorFlow';

export const researchOrigin=process.env.EXPO_PUBLIC_RESEARCH_API_URL?.trim()??'';
const keys:Record<Book,string>={DraftKings:'draftkings',FanDuel:'fanduel',BetMGM:'betmgm'};
const labels:Record<QuoteStatus,string>={current:'Current',book_timestamp_only:'Book timestamp only',stale:'Stale',unavailable:'Unverified',expired:'Expired'};
const date=(s:string|null)=>s?new Date(s).toLocaleTimeString([], {hour:'numeric',minute:'2-digit',timeZoneName:'short'}):'Not known';
const kickoff=(s:string)=>new Date(s).toLocaleString([], {weekday:'short',hour:'numeric',minute:'2-digit',timeZoneName:'short'});
const line=(n:number)=>n>0?'+'+n:String(n);
const keyMargins=(a:number,b:number)=>[3,7].filter(n=>[n,-n].some(x=>Math.min(a,b)<=x&&x<=Math.max(a,b)));
type LoadState={kind:'loading'|'idle'|'error';data:null}|{kind:'ready';data:ProviderSlate};

const leagues:Record<LiveLeague,string>={nfl:'NFL',nba:'NBA',ncaab:'Men’s college'};
type Inputs={selected:Book[];onPreferences:()=>void;league:LiveLeague;market:LiveMarket;watches:Watch[];toggleWatch:(w:Watch)=>void};
export default function LiveBriefing({selected,onPreferences,league,market,watches,toggleWatch,setLeague,setMarket}:
  Inputs&{setLeague:(x:LiveLeague)=>void;setMarket:(x:LiveMarket)=>void}){
  return <>
    <View style={styles.headingRow}>{(Object.keys(leagues) as LiveLeague[]).map(id=>
      <Pressable accessibilityRole="button" accessibilityState={{selected:league===id}} key={id}
        style={[styles.button,styles.league,league===id&&styles.leagueSelected]} onPress={()=>setLeague(id)}>
        <Text style={[styles.buttonText,league===id&&styles.leagueSelectedText]}>{leagues[id]}</Text>
      </Pressable>)}</View>
    <View style={styles.headingRow}>{(['spreads','totals'] as const).map(id=>
      <Pressable accessibilityRole="button" accessibilityState={{selected:market===id}} key={id}
        style={[styles.button,styles.league,market===id&&styles.leagueSelected]} onPress={()=>setMarket(id)}>
        <Text style={[styles.buttonText,market===id&&styles.leagueSelectedText]}>{id==='spreads'?'Spreads':'Totals'}</Text>
      </Pressable>)}</View>
    <LeagueBriefing key={league+market} league={league} market={market} selected={selected} onPreferences={onPreferences} watches={watches} toggleWatch={toggleWatch}/>
  </>;
}
function LeagueBriefing({league,market,selected,onPreferences,watches,toggleWatch}:Inputs){
  const [state,setState]=useState<LoadState>({kind:researchOrigin?'loading':'idle',data:null});
  const [now,setNow]=useState(Date.now);
  const [includeOther,setIncludeOther]=useState(false);
  const [showAll,setShowAll]=useState(false);
  const [open,setOpen]=useState<string|null>(null);
  const [linkError,setLinkError]=useState(false);
  const [bookError,setBookError]=useState<string|null>(null);
  const controller=useRef<AbortController|null>(null);
  const refresh=useCallback(async()=>{
    if(!researchOrigin)return;
    controller.current?.abort();
    const request=new AbortController();
    controller.current=request;
    setState(prev=>prev.kind==='ready'?prev:{kind:'loading',data:null});
    const timeout=setTimeout(()=>{request.abort();if(controller.current===request)setState({kind:'error',data:null});},8000);
    try{
      const response=await fetch(endpoint(researchOrigin,league,market),{signal:request.signal,headers:{Accept:'application/json'}});
      if(!response.ok)throw new Error('Backend unavailable');
      const data=decodeSlate(await response.json(),league,market);
      if(controller.current===request&&!request.signal.aborted){
        setNow(Date.now());
        setState({kind:'ready',data});
      }
    }catch{
      if(controller.current===request&&!request.signal.aborted)setState({kind:'error',data:null});
    }finally{clearTimeout(timeout);if(controller.current===request)controller.current=null;}
  },[league,market]);
  useEffect(()=>{
    const first=setTimeout(()=>void refresh(),0);
    const timer=setInterval(()=>setNow(Date.now()),15000);
    const poll=setInterval(()=>{if(AppState.currentState==='active'&&!controller.current)void refresh();},30000);
    const listener=AppState.addEventListener('change',s=>{if(s==='active'){setNow(Date.now());void refresh();}});
    return ()=>{controller.current?.abort();controller.current=null;clearTimeout(first);clearInterval(timer);clearInterval(poll);listener.remove();};
  },[refresh]);
  const fmt=(n:number)=>market==='spreads'?line(n):String(n);
  const selectedKeys=selected.map(b=>keys[b]);
  const quotes=state.data?.quotes.filter(q=>selectedKeys.includes(q.bookKey))??[];
  const olderCount=quotes.filter(q=>!['current','expired'].includes(freshness(q,now))).length;
  const matches=state.data?groupMatchups(state.data,selectedKeys,now,includeOther):[];
  const findings=matches.filter(m=>m.move||m.holdout).length;
  const display=showAll?matches:matches.slice(0,5);
  return <View style={styles.wrap}>
    <View style={styles.headingRow}><View style={styles.fill}>
      <Text style={styles.kicker}>{leagues[league].toUpperCase()}  /  PREGAME {market.toUpperCase()}</Text>
      <Text accessibilityRole="header" style={styles.title}>Juju briefing</Text>
    </View>{researchOrigin&&<Pressable accessibilityRole="button" style={styles.button} onPress={()=>void refresh()}><Text style={styles.buttonText}>Refresh</Text></Pressable>}</View>
    <View style={styles.headingRow}>
      <Text style={[styles.body,styles.fill]}>{state.data?.ingestedAt?`Odds API · scan at ${date(state.data.ingestedAt)}`:'Odds API · no scan loaded'}</Text>
      <Pressable accessibilityRole="button" style={styles.button} onPress={onPreferences}><Text style={styles.buttonText}>Your books · {selected.length}</Text></Pressable>
    </View>
    {state.kind==='idle'&&<View style={styles.card}><Text accessibilityRole="header" style={styles.subtitle}>Live data isn’t configured</Text><Text style={styles.body}>Use the separate sample replay in Preferences.</Text></View>}
    {state.kind==='loading'&&<Text accessibilityLiveRegion="polite" style={styles.body}>Checking the latest saved scan…</Text>}
    {state.kind==='error'&&<View style={styles.card}><Text accessibilityRole="header" style={styles.subtitle}>Couldn’t reach Juju research</Text><Text style={styles.body}>No current prices shown. Try Refresh.</Text></View>}
    {state.kind==='ready'&&<View style={styles.wrap}>
      {!selected.length?<Text style={styles.body}>Select at least one sportsbook.</Text>:
       state.data.status==='unavailable'?<Text style={styles.body}>No scan for this market has been collected yet.</Text>:
       !matches.some(m=>m.offer)?<Text style={styles.body}>No verified current prices from your books.</Text>:
       !findings?<Text style={styles.body}>No verified material changes to highlight from your books.</Text>:null}
      {display.map(({id,groups,move,holdout,offer,injury,pass,context})=>{
        const q=groups[0].rows[0], expanded=open===id;
        const watch=offer?watchFrom(offer,league,market):null;
        const watching=!!watch&&watches.some(w=>w.id===watch.id);
        const destination=offer?gameDestination(offer.bookKey,offer.gameUrl):null;
        const score=offer?scoreEvidence(offer,now,holdout?.peers.length??0,!!move,!!context||!!injury?.entries.length):null;
        const proof=context?.detail??(injury?.entries.length?`Official NFL report: ${injury.entries[0].player} is listed ${injury.entries[0].status.toLowerCase()}.`:null);
        return <View key={id} style={[styles.card,(holdout||move)&&styles.findingCard]}>
          <Text style={styles.kicker}>{kickoff(q.kickoff)}</Text>
          <Text accessibilityRole="header" style={styles.subtitle}>{q.away} at {q.home}</Text>
          {holdout&&offer?<Text style={styles.finding}>{offer.book} still has {offer.selection} {fmt(offer.line)}. {holdout.peers.map(p=>`${p.book} moved to ${fmt(p.line)}`).join(' · ')}.</Text>:
            move&&offer?<Text style={styles.finding}>{move.selection} {move.kind==='spread'?
            `moved from ${fmt(move.fromLine)} to ${fmt(move.toLine)} at ${groups.flatMap(g=>g.rows).find(r=>r.bookKey===move.bookKey)?.book??move.bookKey}.`:
            `stayed at ${fmt(move.toLine)}; ${groups.flatMap(g=>g.rows).find(r=>r.bookKey===move.bookKey)?.book??move.bookKey} moved the price from ${oddsLabel(move.fromOdds)} to ${oddsLabel(move.toOdds)}.`}</Text>:
            <Text style={styles.body}>{pass?'Pass on this scan: no material change in comparable quotes.':offer?'No verified move to highlight.':'No verified current price.'}</Text>}
          {offer&&<View style={styles.lead}>
            <View style={styles.fill}><Text style={styles.book}>{offer.selection} {fmt(offer.line)}</Text><Text style={styles.body}>{offer.book} · {date(offer.providerUpdatedAt)}</Text></View>
            <Text style={styles.price}>{oddsLabel(offer.odds)}</Text>
          </View>}
          {(holdout||move)&&offer&&<View style={styles.wrap}>
            <Text style={styles.body}>{proof?`Context: ${proof} It does not establish the cause of the move.`:'Market movement only. No verified context explaining it yet.'}</Text>
            <Text style={styles.body}>{holdout?`Recheck if ${offer.book} loses this number, worsens the price or the quote goes stale.`:
              'Recheck if the number changes, the price worsens, or the quote goes stale.'}</Text>
            {!!score&&<Text style={styles.score}>Evidence confidence {score.score}/100 · not win probability</Text>}
          </View>}
          {offer&&watch&&<View style={styles.actions}>
            <Pressable accessibilityRole="button" accessibilityState={{selected:watching}} style={styles.button}
              onPress={()=>toggleWatch(watch)}><Text style={styles.buttonText}>{watching?'Watching · Remove':'Watch this exact line'}</Text></Pressable>
            {destination&&<Pressable accessibilityRole="link" style={styles.button}
              onPress={()=>{setBookError(null);void Linking.openURL(destination.url).catch(()=>setBookError(id));}}>
              <Text style={styles.buttonText}>{destination.game?`View game at ${offer.book}`:`Open ${offer.book} website`}</Text>
            </Pressable>}
          </View>}
          {bookError===id&&<Text style={styles.body}>Couldn’t open the sportsbook. Recheck the line in your book.</Text>}
          <Pressable accessibilityRole="button" accessibilityState={{expanded}} style={styles.button}
            onPress={()=>{setOpen(expanded?null:id);setLinkError(false);}}><Text style={styles.buttonText}>{expanded?'Hide details':'Evidence & exact prices'}</Text></Pressable>
          {expanded&&<View style={styles.wrap}>
            {!!score&&<Text style={styles.body}>Score breakdown: quote recency {score.fresh}/35 · market confirmation {score.confirmation}/40 · sourced context {score.context}/25. A transparent evidence rubric, not a calibrated model or an edge.</Text>}
            <GameResearch key={id+String(state.data.ingestedAt)} origin={researchOrigin}
              event={id} league={league} market={market} quotes={groups.flatMap(g=>g.rows)} now={now}/>
            {move&&<Text style={styles.body}>The Odds API · {fmt(move.fromLine)} ({oddsLabel(move.fromOdds)}) at {date(move.fromUpdatedAt)} → {fmt(move.toLine)} ({oddsLabel(move.toOdds)}) at {date(move.toUpdatedAt)}. A price change, loss of freshness, or a new exact number changes this comparison.</Text>}
            {league==='nfl'&&market==='spreads'&&move?.keyNumber&&<Text style={styles.body}>Why the exact number matters: a {keyMargins(move.fromLine,move.toLine).join(' or ')}-point margin can settle these spreads differently.</Text>}
            {league==='nfl'&&injury&&<View style={styles.wrap}>
              <Pressable accessibilityRole="link" style={styles.button} onPress={()=>{void Linking.openURL('https://www.nfl.com/injuries/').catch(()=>setLinkError(true));}}>
                <Text style={styles.buttonText}>Official NFL injury report</Text>
              </Pressable>
              <Text style={styles.body}>Checked at {date(injury.checkedAt)}. Not a publication time.</Text>
              {linkError&&<Text style={styles.body}>Couldn’t open nfl.com/injuries.</Text>}
              {injury.entries.map(row=><Text key={row.team+row.player} style={styles.body}>{row.player} · {row.team} {row.position} · {row.status}</Text>)}
            </View>}
            {groups.map(({key,rows})=><View key={key}>
              <Text style={styles.kicker}>{rows[0].selection} {fmt(rows[0].line)}</Text>
              {rows.map(r=>{const status=freshness(r,now);return <View key={r.bookKey} style={styles.offer}>
                <View style={styles.fill}><Text style={styles.book}>{r.book}</Text><Text style={styles.body}>{labels[status]} · {date(r.providerUpdatedAt)}</Text></View>
                <Text style={[styles.price,status!=='current'&&styles.old]}>{oddsLabel(r.odds)}</Text>
              </View>;})}
            </View>)}
          </View>}
        </View>;
      })}
      {matches.length>5&&<Pressable accessibilityRole="button" style={styles.button} onPress={()=>setShowAll(v=>!v)}><Text style={styles.buttonText}>{showAll?'Show fewer games':`Show all ${matches.length} games`}</Text></Pressable>}
      {!!olderCount&&<Pressable accessibilityRole="button" accessibilityState={{expanded:includeOther}} style={styles.button} onPress={()=>{setIncludeOther(v=>!v);setShowAll(false);}}><Text style={styles.buttonText}>{includeOther?'Hide older or unverified quotes':`Show ${olderCount} older or unverified quotes`}</Text></Pressable>}
    </View>}
    {league!=='nfl'&&<Text style={styles.body}>Basketball beta · manual scans only.</Text>}
    <Text style={styles.body}>Pregame research, not picks. Refresh checks the saved scan and doesn’t spend provider credits.</Text>
  </View>;
}
const styles=StyleSheet.create({
 league:{flex:1,alignItems:'center',paddingHorizontal:4},leagueSelected:{backgroundColor:'#10367E',borderColor:'#10367E'},leagueSelectedText:{color:'#FFFFFF'},
 score:{fontWeight:'800',fontSize:13,color:'#10367E'},actions:{flexDirection:'row',flexWrap:'wrap',gap:8},
 wrap:{gap:10},fill:{flex:1,minWidth:0},headingRow:{flexDirection:'row',alignItems:'center',justifyContent:'space-between',gap:8},
 kicker:{color:'#355787',fontSize:11,fontWeight:'800'},title:{color:'#102340',fontSize:30,fontWeight:'900',letterSpacing:-.9},
 subtitle:{color:'#102340',fontSize:17,fontWeight:'800'},body:{fontSize:13,lineHeight:19,color:'#415675'},
 finding:{color:'#10367E',fontSize:16,fontWeight:'800',lineHeight:22},findingCard:{borderColor:'#B9D1F6'},
 lead:{flexDirection:'row',alignItems:'center',gap:8,padding:9,backgroundColor:'#E7F0FF',borderRadius:7},
 card:{backgroundColor:'#FFFFFF',borderColor:'#D9E3F1',borderWidth:1,borderRadius:9,padding:11,gap:6},
 offer:{flexDirection:'row',justifyContent:'space-between',alignItems:'center',borderTopWidth:1,borderColor:'#E1E9F3',paddingVertical:7,gap:8},
 book:{color:'#102340',fontSize:14,fontWeight:'700'},price:{color:'#0B55BB',fontSize:20,fontWeight:'900',fontVariant:['tabular-nums']},old:{color:'#526787'},
 button:{borderWidth:1,borderColor:'#B9D1F6',borderRadius:6,minHeight:44,paddingHorizontal:10,alignSelf:'flex-start',justifyContent:'center',backgroundColor:'#F8FBFF'},
 buttonText:{color:'#0B55BB',fontSize:13,fontWeight:'800'},
});
