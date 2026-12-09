import React,{useCallback,useEffect,useRef,useState} from 'react';
import {AppState,Linking,Pressable,StyleSheet,Text,View} from 'react-native';
import type {Book} from './briefing';
import {decodeSlate,endpoint,freshness,groupMatchups} from './liveSlate';
import type {LiveLeague,LiveMarket,ProviderSlate,QuoteStatus} from './liveSlate';
import {oddsLabel} from './odds';
import GameResearch from './GameResearch';
import {gameDestination,scoreEvidence,watchFrom} from './bettorFlow';
import type {Watch} from './bettorFlow';
import {type,ui} from './visual';
import Matchup from './Matchup';
import {friendlyContext} from './matchup';
import {briefingDecision,matchupVerdict} from './decision';
import {contextQuality} from './researchDesk';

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
  return <View style={styles.page}>
    <View style={styles.filterArea}>
      <View style={styles.sportTabs} accessibilityLabel="League">
        {(Object.keys(leagues) as LiveLeague[]).map(id=>
        <Pressable accessibilityRole="button" accessibilityState={{selected:league===id}} key={id}
          style={[styles.sportTab,league===id&&styles.sportActive]} onPress={()=>setLeague(id)}>
          <Text style={[styles.sportLabel,league===id&&styles.sportActiveLabel]}>{leagues[id]}</Text>
        </Pressable>)}
      </View>
      <View style={styles.segments} accessibilityLabel="Market">
        {(['spreads','totals'] as const).map(id=>
          <Pressable accessibilityRole="button" accessibilityState={{selected:market===id}} key={id}
            style={[styles.segment,market===id&&styles.segmentActive]} onPress={()=>setMarket(id)}>
            <Text style={[styles.segmentLabel,market===id&&styles.segmentActiveLabel]}>{id==='spreads'?'Spreads':'Totals'}</Text>
          </Pressable>)}
      </View>
    </View>
    <LeagueBriefing key={league+market} league={league} market={market} selected={selected} onPreferences={onPreferences} watches={watches} toggleWatch={toggleWatch}/>
  </View>;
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
    <View style={styles.intro}>
      <View style={styles.fill}>
        <Text accessibilityRole="header" style={styles.title}>Pregame briefing</Text>
        <Text numberOfLines={1} style={styles.caption}>{state.data?.ingestedAt?`Last scan · ${date(state.data.ingestedAt)}`:'Pregame research'}</Text>
      </View>
      <View style={styles.controls}>
        <Pressable accessibilityRole="button" accessibilityLabel={`Your books · ${selected.length}`} style={styles.quiet}
          onPress={onPreferences}><Text style={styles.quietText}>Books · {selected.length}</Text></Pressable>
        {!!researchOrigin&&<Pressable accessibilityRole="button" accessibilityLabel="Refresh" style={styles.quiet}
          onPress={()=>void refresh()}><Text accessible={false} style={styles.refresh}>↻</Text></Pressable>}
      </View>
    </View>
    {state.kind==='idle'&&<View style={styles.card}><Text accessibilityRole="header" style={styles.subtitle}>Live data isn’t configured</Text><Text style={styles.body}>Use the separate sample replay in Preferences.</Text></View>}
    {state.kind==='loading'&&<Text accessibilityLiveRegion="polite" style={styles.body}>Checking the latest saved scan…</Text>}
    {state.kind==='error'&&<View style={styles.card}><Text accessibilityRole="header" style={styles.subtitle}>Couldn’t reach Juju research</Text><Text style={styles.body}>No current prices shown. Try Refresh.</Text></View>}
    {state.kind==='ready'&&<View style={styles.feed}>

      {!selected.length?<Text style={styles.body}>Select at least one sportsbook.</Text>:
       state.data.status==='unavailable'?<Text style={styles.body}>No scan for this market has been collected yet.</Text>:
       !matches.some(m=>m.offer)?<Text style={styles.body}>No verified current prices from your books.</Text>:
       !findings?<View style={styles.empty}><Text style={styles.emptyTitle}>No new market moves</Text><Text style={styles.body}>No verified material changes from your books on the latest scan.</Text></View>:null}
      {display.map(({id,groups,move,holdout,offer,injury,pass,context})=>{
        const q=groups[0].rows[0], expanded=open===id;
        const call=briefingDecision(offer,holdout,move,pass,market,now);
        const flagged=call.status==='look';
        const verdict=matchupVerdict(league,market);
        const watch=offer&&(flagged||call.status==='watch')?watchFrom(offer,league,market):null;
        const watching=!!watch&&watches.some(w=>w.id===watch.id);
        const destination=offer&&flagged?gameDestination(offer.bookKey,offer.gameUrl):null;
        const kinds=new Set(context?.kinds??(context?.title==='Rest and schedule'?['rest']:[]));
        if(injury?.entries.length)kinds.add('availability');
        const score=offer?scoreEvidence(offer,now,holdout?.peers.length??0,!!move,contextQuality(league,market,kinds)):null;
        const proof=context?friendlyContext(context.title,context.detail):(injury?.entries.length?`Official NFL report: ${injury.entries[0].player} is listed ${injury.entries[0].status.toLowerCase()}.`:null);
        return <View key={id} style={[styles.card,flagged&&styles.findingCard]}>
          <View style={styles.topline}>
            <Text style={styles.tag}>{`MATCHUP TAKE · ${verdict.label.toUpperCase()}`}</Text>
            <Text style={styles.kicker}>{kickoff(q.kickoff)}</Text>
          </View>
          <Matchup away={q.away} home={q.home}/>
          <Text style={styles.finding}>{verdict.reason}</Text>
          {call.offer&&offer&&<View style={styles.lead}
            accessibilityLabel={`${flagged?'Better number, not a pick':'Current offer, not a pick'}: ${call.offer} at ${call.price} on ${call.book}`}>
            <View style={styles.fill}>
              <Text style={styles.offerLabel}>{flagged?'BETTER NUMBER · NOT A PICK':'CURRENT QUOTE · NOT A PICK'}</Text>
              <Text style={styles.quoteName}>{call.offer}</Text>
              <Text style={styles.quoteMeta}>{call.book} · checked {date(offer.providerUpdatedAt)}</Text>
            </View>
            <Text style={styles.quotePrice}>{call.price}</Text>
          </View>}
          <View style={styles.reason}>
            <Text style={styles.finding}><Text style={styles.strong}>{flagged?'Price comparison  ':call.status==='watch'?'Market movement  ':''}</Text>{call.reason}</Text>
            {!!call.limit&&<Text style={styles.body}><Text style={styles.strong}>Price comparison expires if  </Text>{call.limit}</Text>}
            {!!proof&&(flagged||call.status==='watch')&&<Text style={styles.body} numberOfLines={expanded?undefined:3}><Text style={styles.strong}>Context  </Text>{proof}</Text>}
          </View>
          <View style={styles.actions}>
            <Pressable accessibilityRole="button" accessibilityState={{expanded}} style={styles.primary} accessibilityLabel={expanded?'Hide research':'View research case'}
              onPress={()=>{setOpen(expanded?null:id);setLinkError(false);}}>
              <Text style={styles.primaryText}>{expanded?'Hide research':'View research case'}</Text>
              <Text accessible={false} style={styles.primaryArrow}>{expanded?'−':'›'}</Text>
            </Pressable>
            {offer&&watch&&<Pressable accessibilityRole="button" accessibilityState={{selected:watching}}
              accessibilityLabel={watching?'Watching · Remove':'Watch this exact line'} style={[styles.watch,watching&&styles.watchOn]}
              onPress={()=>toggleWatch(watch)}><Text style={[styles.watchText,watching&&styles.watchTextOn]}>{watching?'✓ Watching':'+ Watch'}</Text></Pressable>}
          </View>
          {(destination||score)&&<View style={styles.after}>
            {!!score&&<Text accessibilityLabel={`Evidence confidence ${score.score} out of 100. Not win probability.`} style={styles.score}>Evidence <Text style={styles.strong}>{score.score}/100</Text></Text>}
            {destination&&offer&&<Pressable accessibilityRole="link" style={styles.bookLink}
              onPress={()=>{setBookError(null);void Linking.openURL(destination.url).catch(()=>setBookError(id));}}>
              <Text style={styles.bookLinkText}>{destination.game?`View game at ${offer.book}`:`Open ${offer.book} website`}</Text>
              <Text accessible={false} style={styles.bookLinkText}>↗</Text>
            </Pressable>}
          </View>}
          {bookError===id&&<Text style={styles.body}>Couldn’t open the sportsbook. Recheck the line in your book.</Text>}
          {expanded&&<View style={styles.wrap}>
            {!!score&&<Text style={styles.body}>Score breakdown: quote recency {score.fresh}/35 · market confirmation {score.confirmation}/40 · sourced context {score.context}/25. A transparent evidence rubric, not a calibrated model or an edge.</Text>}
            <GameResearch key={id+String(state.data.ingestedAt)} origin={researchOrigin}
              event={id} league={league} market={market} quotes={groups.flatMap(g=>g.rows)} now={now} focus={offer} confidence={score?.score}/>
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
    {league!=='nfl'&&<Text style={styles.caption}>Basketball beta · manual scans</Text>}
  </View>;
}
const styles=StyleSheet.create({
 page:{gap:17},filterArea:{gap:8},sportTabs:{flexDirection:'row',borderBottomWidth:1,borderColor:ui.stroke,gap:15},
 sportTab:{flex:1,minHeight:44,borderBottomWidth:2,borderColor:'transparent',alignItems:'center',justifyContent:'center',paddingHorizontal:3},
 sportActive:{borderColor:ui.ink},sportLabel:{fontFamily:type.family,color:ui.muted,fontSize:14,fontWeight:'600',textAlign:'center'},sportActiveLabel:{color:ui.ink,fontWeight:'700'},
 segments:{flexDirection:'row',alignSelf:'flex-start',alignItems:'center',gap:5},
 segment:{minHeight:42,minWidth:83,alignItems:'center',justifyContent:'center',borderRadius:6,paddingHorizontal:10},
 segmentActive:{backgroundColor:ui.soft},segmentLabel:{fontFamily:type.family,color:ui.muted,fontSize:13,fontWeight:'700'},segmentActiveLabel:{color:ui.ink,fontWeight:'700'},
 intro:{flexDirection:'row',alignItems:'center',justifyContent:'space-between',gap:8},controls:{flexDirection:'row',gap:4,alignItems:'center'},
 quiet:{minHeight:44,minWidth:44,justifyContent:'center',alignItems:'center',paddingHorizontal:8,borderRadius:6},
 quietText:{fontFamily:type.family,color:ui.ink,fontSize:12,fontWeight:'800'},refresh:{fontFamily:type.family,color:ui.ink,fontSize:22,fontWeight:'700',lineHeight:26},
 wrap:{gap:12},feed:{gap:13},fill:{flex:1,minWidth:0},caption:{fontFamily:type.family,color:ui.muted,fontSize:12,marginTop:2},
 kicker:{fontFamily:type.family,color:ui.muted,fontSize:11,fontWeight:'600',flexShrink:1,textAlign:'right'},title:{fontFamily:type.family,color:ui.ink,fontSize:26,lineHeight:32,fontWeight:'700',letterSpacing:-1},
 subtitle:{fontFamily:type.family,color:ui.ink,fontSize:20,fontWeight:'800',letterSpacing:-.45,lineHeight:26},body:{fontFamily:type.family,fontSize:13,lineHeight:19,color:ui.muted},strong:{color:ui.ink,fontWeight:'800'},
 card:{backgroundColor:ui.paper,borderColor:ui.stroke,borderWidth:1,borderRadius:10,padding:13,gap:9},
 findingCard:{borderColor:ui.stroke},
 topline:{flexDirection:'row',justifyContent:'space-between',alignItems:'center',gap:8},
 tag:{fontFamily:type.family,fontSize:10,lineHeight:14,letterSpacing:1.3,color:ui.muted,fontWeight:'800'},
 tagGood:{color:ui.green},finding:{fontFamily:type.family,color:ui.muted,fontSize:13,lineHeight:19},
 lead:{flexDirection:'row',alignItems:'center',gap:9,padding:11,backgroundColor:ui.soft,borderRadius:7},
 offerLabel:{fontFamily:type.family,color:ui.green,fontSize:9,fontWeight:'800',letterSpacing:.9,marginBottom:2},quoteName:{fontFamily:type.family,color:ui.ink,fontSize:20,fontWeight:'800',lineHeight:23,letterSpacing:-.3},
 quoteMeta:{fontFamily:type.family,color:ui.muted,fontSize:11,marginTop:1},quotePrice:{fontFamily:type.family,color:ui.ink,fontSize:24,lineHeight:29,fontWeight:'700',fontVariant:['tabular-nums'],letterSpacing:-.7},
 reason:{gap:4},actions:{flexDirection:'row',alignItems:'stretch',gap:8,paddingTop:2},
 primary:{flex:1,minHeight:44,flexDirection:'row',justifyContent:'space-between',alignItems:'center',gap:5,paddingHorizontal:11,borderRadius:6,backgroundColor:ui.white},
 primaryText:{fontFamily:type.family,color:ui.inverse,fontSize:13,fontWeight:'700',flexShrink:1},primaryArrow:{fontFamily:type.family,fontSize:19,color:ui.inverse,fontWeight:'700'},
 watch:{minHeight:44,minWidth:89,justifyContent:'center',alignItems:'center',paddingHorizontal:8,borderRadius:6,backgroundColor:ui.soft,borderWidth:1,borderColor:ui.stroke},
 watchOn:{backgroundColor:ui.greenBg},watchText:{fontFamily:type.family,color:ui.ink,fontSize:12,fontWeight:'800'},watchTextOn:{color:ui.green},
 after:{flexDirection:'row',alignItems:'center',justifyContent:'space-between',gap:6,minHeight:41},
 score:{fontFamily:type.family,fontSize:11,color:ui.muted,fontWeight:'600'},
 bookLink:{flexDirection:'row',alignItems:'center',gap:4,minHeight:44,marginLeft:'auto',flexShrink:1,justifyContent:'flex-end'},
 bookLinkText:{fontFamily:type.family,fontSize:12,fontWeight:'700',color:ui.ink,flexShrink:1},
 offer:{flexDirection:'row',justifyContent:'space-between',alignItems:'center',borderTopWidth:1,borderColor:ui.stroke,paddingVertical:8,gap:8},
 book:{fontFamily:type.family,color:ui.ink,fontSize:14,fontWeight:'800'},price:{fontFamily:type.family,color:ui.ink,fontSize:20,fontWeight:'700',fontVariant:['tabular-nums']},old:{color:ui.muted},
 button:{borderWidth:1,borderColor:ui.stroke,borderRadius:7,minHeight:44,paddingHorizontal:10,alignSelf:'flex-start',justifyContent:'center',backgroundColor:ui.soft},
 buttonText:{fontFamily:type.family,color:ui.ink,fontSize:13,fontWeight:'800'},
 empty:{borderRadius:9,padding:13,backgroundColor:ui.soft,gap:4},emptyTitle:{fontFamily:type.family,fontSize:15,fontWeight:'700',color:ui.ink},
});
