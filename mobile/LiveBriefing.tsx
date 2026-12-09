import React,{useCallback,useEffect,useRef,useState} from 'react';
import {AppState,Linking,Modal,Pressable,ScrollView,StyleSheet,Text,View} from 'react-native';
import {SafeAreaView} from 'react-native-safe-area-context';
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
const bookTitles:Record<string,string>={draftkings:'DraftKings',fanduel:'FanDuel',betmgm:'BetMGM'};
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
  const [filters,setFilters]=useState(false);
  const nav=<>
    <View style={styles.sportTabs} accessibilityLabel="League">
      {(Object.keys(leagues) as LiveLeague[]).map(id=>
      <Pressable accessibilityRole="button" accessibilityState={{selected:league===id}} key={id}
        style={[styles.sportTab,league===id&&styles.sportActive]} onPress={()=>setLeague(id)}>
        <Text style={[styles.sportLabel,league===id&&styles.sportActiveLabel]}>{leagues[id]}</Text>
      </Pressable>)}
    </View>
    {filters&&<View style={styles.filterPanel}>
      <Text style={styles.body}>Market</Text>
      <View style={styles.segments} accessibilityLabel="Market">
        {(['spreads','totals'] as const).map(id=>
          <Pressable accessibilityRole="button" accessibilityState={{selected:market===id}} key={id}
            style={[styles.segment,market===id&&styles.segmentActive]} onPress={()=>{setMarket(id);setFilters(false);}}>
            <Text style={[styles.segmentLabel,market===id&&styles.segmentActiveLabel]}>{id==='spreads'?'Spreads':'Totals'}</Text>
          </Pressable>)}
      </View>
      <Pressable accessibilityRole="button" style={styles.quiet} onPress={()=>{setFilters(false);onPreferences();}}>
        <Text style={styles.quietText}>Manage sportsbooks · {selected.length}</Text>
      </Pressable>
    </View>}
  </>;
  return <LeagueBriefing key={league+market} league={league} market={market} selected={selected}
    onPreferences={onPreferences} watches={watches} toggleWatch={toggleWatch}
    nav={nav} filters={filters} toggleFilters={()=>setFilters(v=>!v)}/>;
}
function LeagueBriefing({league,market,selected,watches,toggleWatch,nav,filters,toggleFilters}:
    Inputs&{nav:React.ReactNode; filters:boolean; toggleFilters:()=>void}){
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
  const hasOpenMatch=matches.some(m=>m.id===open);
  useEffect(()=>{if(state.kind==='ready'&&open&&!hasOpenMatch)setOpen(null);},[open,state.kind,hasOpenMatch]);
  const displayed=showAll?matches:matches.slice(0,5);
  const detail=matches.find(m=>m.id===open);
  const display=detail&&!displayed.some(m=>m.id===open)?[...displayed,detail]:displayed;
  return <View style={styles.wrap}>
    <View style={styles.intro}>
      <View style={styles.fill}>
        <Text accessibilityRole="header" style={styles.title}>Pregame briefing</Text>
        <Text style={styles.caption}>{market==='spreads'?'Spreads':'Totals'}{state.data?.ingestedAt?` · Last checked ${date(state.data.ingestedAt)}`:''}</Text>
      </View>
      <View style={styles.controls}>
        <Pressable accessibilityRole="button" accessibilityLabel="Filters" accessibilityState={{expanded:filters}} style={styles.quiet}
          onPress={toggleFilters}><Text style={styles.quietText}>Filters {filters?'−':'+'}</Text></Pressable>
        {!!researchOrigin&&<Pressable accessibilityRole="button" accessibilityLabel="Refresh" style={styles.quiet}
          onPress={()=>void refresh()}><Text accessible={false} style={styles.refresh}>↻</Text></Pressable>}
      </View>
    </View>
    {nav}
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
        const movement=move?{book:bookTitles[move.bookKey]??move.bookKey,  before:move.kind==='price'?oddsLabel(move.fromOdds):fmt(move.fromLine),
          after:move.kind==='price'?oddsLabel(move.toOdds):fmt(move.toLine)}:null;
        const proof=context?friendlyContext(context.title,context.detail):(injury?.entries.length?`Official NFL report: ${injury.entries[0].player} is listed ${injury.entries[0].status.toLowerCase()}.`:null);
        return <View key={id} style={styles.card}>
          <Text style={styles.kicker}>{kickoff(q.kickoff)}</Text>
          <Matchup away={q.away} home={q.home}/>
          <View style={styles.verdict}>
            <Text accessibilityRole="header" style={styles.verdictTitle}>{verdict.label}</Text>
            <Text style={styles.finding}>{league==='nfl'&&market==='spreads'?'NFL spread model still in testing.':'No validated forecast for this market.'}</Text>
          </View>
          <View style={styles.evidence}>
            <Text style={styles.evidenceTitle}>At a glance</Text>
            {movement&&move?<View style={styles.evidenceRow}>
              <View style={styles.tileIcon}><Text accessible={false} style={styles.glyph}>→</Text></View>
              <View style={styles.fill}>
                <Text style={styles.evidenceCaption}>{move.kind==='price'?'Price move':'Line move'} · {movement.book}</Text>
                <Text style={styles.moveLabel}>{movement.before} <Text style={styles.movementArrow}>→</Text> {movement.after} <Text style={styles.evidenceCaption}>· {move.selection}</Text></Text>
              </View>
            </View>:<View style={styles.evidenceRow}>
              <View style={styles.tileIcon}><Text accessible={false} style={styles.glyph}>–</Text></View>
              <Text style={styles.evidenceCaption}>{flagged?'A better number is available':'No verified move in this scan'}</Text>
            </View>}
            {!!proof&&<View style={styles.evidenceRow}>
              <View style={styles.tileIcon}><Text accessible={false} style={styles.glyph}>•</Text></View>
              <View style={styles.fill}>
                <Text style={styles.evidenceCaption}>{context?.title??'Player availability'}</Text>
                <Text style={styles.evidenceCopy} numberOfLines={2}>{proof}</Text>
              </View>
            </View>}
            {flagged&&call.offer&&offer&&<View style={styles.quietOffer}
              accessibilityLabel={`Better price, not a pick: ${call.offer} at ${call.price} on ${call.book}`}>
              <Text style={styles.offerLabel}>Better price · not a pick</Text>
              <Text style={styles.quoteMeta}>{call.offer} · {call.price} at {call.book}</Text>
            </View>}
          </View>
          <View style={styles.actions}>
            <Pressable accessibilityRole="button" style={styles.primary} accessibilityLabel="View research"
              onPress={()=>{setOpen(id);setLinkError(false);}}>
              <Text style={styles.primaryText}>View research</Text>
              <Text accessible={false} style={styles.primaryArrow}>›</Text>
            </Pressable>
            {offer&&watch&&<Pressable accessibilityRole="button" accessibilityState={{selected:watching}}
              accessibilityLabel={watching?'Remove from watchlist':'Watch this exact line'} style={[styles.watch,watching&&styles.watchOn]}
              onPress={()=>toggleWatch(watch)}><Text style={[styles.watchText,watching&&styles.watchTextOn]}>{watching?'Watching':'Watch'}</Text></Pressable>}
          </View>
          {expanded&&<Modal animationType="slide" presentationStyle="fullScreen" onRequestClose={()=>setOpen(null)}>
            <SafeAreaView style={styles.modal} accessibilityViewIsModal>
              <View style={styles.modalBar}>
                <Pressable accessibilityRole="button" accessibilityLabel="Back to briefing" onPress={()=>setOpen(null)} style={styles.quiet}>
                  <Text style={styles.back}>‹ Briefing</Text>
                </Pressable>
                <Text style={styles.kicker}>{leagues[league]} · {market==='spreads'?'Spread':'Total'}</Text>
              </View>
              <ScrollView contentContainerStyle={styles.detailBody} accessibilityLabel="Game research">
              <Matchup away={q.away} home={q.home}/>
              <View style={styles.verdict}>
                 <Text accessibilityRole="header" style={styles.verdictTitle}>{verdict.label}</Text>
                 <Text style={styles.finding}>{verdict.reason}</Text>
                 {!!proof&&<Text style={styles.body}>{proof}</Text>}
              </View>
              <GameResearch key={id} origin={researchOrigin}
                event={id} league={league} market={market} quotes={groups.flatMap(g=>g.rows)} now={now} scan={state.data.ingestedAt} focus={offer} confidence={score?.score}/>
              {!!call.limit&&<Text style={styles.body}><Text style={styles.strong}>When the price comparison expires  </Text>{call.limit}</Text>}
              {destination&&offer&&<Pressable accessibilityRole="link" style={styles.bookLink}
                onPress={()=>{setBookError(null);void Linking.openURL(destination.url).catch(()=>setBookError(id));}}>
                <Text style={styles.bookLinkText}>{destination.game?`View game at ${offer.book}`:`Open ${offer.book} website`}</Text>
                <Text accessible={false} style={styles.bookLinkText}>↗</Text>
              </Pressable>}
              {bookError===id&&<Text style={styles.body}>Couldn’t open the sportsbook. Recheck the line in your book.</Text>}
              {!!score&&<Text style={styles.body}>Evidence quality {score.score}/100 · quote recency {score.fresh}/35 · market confirmation {score.confirmation}/40 · sourced context {score.context}/25. Not a win probability.</Text>}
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
              </ScrollView>
            </SafeAreaView>
          </Modal>}
        </View>;
      })}
      {matches.length>5&&<Pressable accessibilityRole="button" style={styles.button} onPress={()=>setShowAll(v=>!v)}><Text style={styles.buttonText}>{showAll?'Show fewer games':`Show all ${matches.length} games`}</Text></Pressable>}
      {!!olderCount&&<Pressable accessibilityRole="button" accessibilityState={{expanded:includeOther}} style={styles.button} onPress={()=>{setIncludeOther(v=>!v);setShowAll(false);}}><Text style={styles.buttonText}>{includeOther?'Hide older or unverified quotes':`Show ${olderCount} older or unverified quotes`}</Text></Pressable>}
    </View>}
    {league!=='nfl'&&<Text style={styles.caption}>Basketball beta · manual scans</Text>}
  </View>;
}
const styles=StyleSheet.create({
 evidence:{borderTopWidth:1,borderTopColor:ui.stroke,paddingTop:12,gap:9},
 evidenceTitle:{fontFamily:type.family,color:ui.ink,fontSize:14,fontWeight:'600'},
 evidenceRow:{flexDirection:'row',alignItems:'center',gap:9,minHeight:30},
 tileIcon:{width:27,height:27,borderRadius:8,backgroundColor:ui.soft,justifyContent:'center',alignItems:'center'},
 glyph:{color:ui.green,fontSize:15,fontWeight:'500'},
 evidenceCaption:{color:ui.muted,fontFamily:type.family,fontSize:12,fontWeight:'400'},
 evidenceCopy:{color:ui.ink,fontFamily:type.family,fontSize:14,lineHeight:21,fontWeight:'400'},
 moveLabel:{color:ui.ink,fontFamily:type.family,fontSize:16,lineHeight:22,fontWeight:'500',fontVariant:['tabular-nums']},
 movementArrow:{color:ui.green,fontWeight:'400'},

 filterPanel:{borderRadius:12,padding:12,gap:4,backgroundColor:ui.paper,alignItems:'flex-start'},
 verdict:{gap:4,paddingTop:3},verdictTitle:{fontFamily:type.family,color:ui.ink,fontSize:36,lineHeight:42,fontWeight:'500',letterSpacing:-1.7},
 quietOffer:{borderTopColor:ui.stroke,borderTopWidth:1,paddingTop:10,gap:3},
 modal:{flex:1,backgroundColor:ui.bg},modalBar:{flexDirection:'row',alignItems:'center',justifyContent:'space-between',paddingHorizontal:16,borderBottomWidth:1,borderColor:ui.stroke},
 back:{fontFamily:type.family,color:ui.ink,fontSize:15,fontWeight:'600'},
 detailBody:{alignSelf:'center',width:'100%',maxWidth:520,paddingHorizontal:20,paddingTop:18,paddingBottom:36,gap:16},

 sportTabs:{flexDirection:'row',borderBottomWidth:1,borderColor:ui.stroke,gap:15},
 sportTab:{flex:1,minHeight:44,borderBottomWidth:2,borderColor:'transparent',alignItems:'center',justifyContent:'center',paddingHorizontal:3},
 sportActive:{borderColor:ui.green},sportLabel:{fontFamily:type.family,color:ui.muted,fontSize:14,fontWeight:'600',textAlign:'center'},sportActiveLabel:{color:ui.ink,fontWeight:'600'},
 segments:{flexDirection:'row',alignSelf:'flex-start',alignItems:'center',gap:5},
 segment:{minHeight:42,minWidth:83,alignItems:'center',justifyContent:'center',borderRadius:6,paddingHorizontal:10},
 segmentActive:{backgroundColor:ui.soft},segmentLabel:{fontFamily:type.family,color:ui.muted,fontSize:13,fontWeight:'600'},segmentActiveLabel:{color:ui.ink,fontWeight:'600'},
 intro:{flexDirection:'row',alignItems:'center',justifyContent:'space-between',gap:8},controls:{flexDirection:'row',gap:4,alignItems:'center'},
 quiet:{minHeight:44,minWidth:44,justifyContent:'center',alignItems:'center',paddingHorizontal:8,borderRadius:6},
 quietText:{fontFamily:type.family,color:ui.ink,fontSize:12,fontWeight:'600'},refresh:{fontFamily:type.family,color:ui.ink,fontSize:22,fontWeight:'600',lineHeight:26},
 wrap:{gap:10},feed:{gap:13},fill:{flex:1,minWidth:0},caption:{fontFamily:type.family,color:ui.muted,fontSize:12,marginTop:2},
 kicker:{fontFamily:type.family,color:ui.muted,fontSize:12,fontWeight:'600',flexShrink:1},title:{fontFamily:type.family,color:ui.ink,fontSize:29,lineHeight:34,fontWeight:'500',letterSpacing:-1.2},
 subtitle:{fontFamily:type.family,color:ui.ink,fontSize:20,fontWeight:'600',letterSpacing:-.45,lineHeight:26},body:{fontFamily:type.family,fontSize:13,lineHeight:19,color:ui.muted},strong:{color:ui.ink,fontWeight:'600'},
 card:{backgroundColor:ui.paper,borderRadius:16,padding:16,gap:13},



 finding:{fontFamily:type.family,color:ui.muted,fontSize:14,lineHeight:20},

 offerLabel:{fontFamily:type.family,color:ui.muted,fontSize:11,fontWeight:'600'},
 quoteMeta:{fontFamily:type.family,color:ui.ink,fontSize:13,marginTop:1,fontVariant:['tabular-nums']},
 actions:{flexDirection:'row',alignItems:'stretch',gap:8,paddingTop:2},
 primary:{flex:1,minHeight:44,flexDirection:'row',justifyContent:'space-between',alignItems:'center',gap:5,paddingHorizontal:11,borderRadius:6,backgroundColor:ui.white},
 primaryText:{fontFamily:type.family,color:ui.inverse,fontSize:13,fontWeight:'600',flexShrink:1},primaryArrow:{fontFamily:type.family,fontSize:19,color:ui.inverse,fontWeight:'600'},
 watch:{minHeight:44,minWidth:89,justifyContent:'center',alignItems:'center',paddingHorizontal:8,borderRadius:6,backgroundColor:'transparent'},
 watchOn:{backgroundColor:ui.greenBg},watchText:{fontFamily:type.family,color:ui.ink,fontSize:12,fontWeight:'600'},watchTextOn:{color:ui.green},


 bookLink:{flexDirection:'row',alignItems:'center',gap:4,minHeight:44,marginLeft:'auto',flexShrink:1,justifyContent:'flex-end'},
 bookLinkText:{fontFamily:type.family,fontSize:12,fontWeight:'600',color:ui.ink,flexShrink:1},
 offer:{flexDirection:'row',justifyContent:'space-between',alignItems:'center',borderTopWidth:1,borderColor:ui.stroke,paddingVertical:8,gap:8},
 book:{fontFamily:type.family,color:ui.ink,fontSize:14,fontWeight:'600'},price:{fontFamily:type.family,color:ui.ink,fontSize:20,fontWeight:'600',fontVariant:['tabular-nums']},old:{color:ui.muted},
 button:{borderWidth:1,borderColor:ui.stroke,borderRadius:7,minHeight:44,paddingHorizontal:10,alignSelf:'flex-start',justifyContent:'center',backgroundColor:ui.soft},
 buttonText:{fontFamily:type.family,color:ui.ink,fontSize:13,fontWeight:'600'},
 empty:{borderRadius:9,padding:13,backgroundColor:ui.soft,gap:4},emptyTitle:{fontFamily:type.family,fontSize:15,fontWeight:'600',color:ui.ink},
});
