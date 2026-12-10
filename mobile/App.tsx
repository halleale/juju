import './webType';
import React, {useEffect,useState} from 'react';
import {Pressable, ScrollView, StatusBar, StyleSheet, Text, View, useWindowDimensions} from 'react-native';
import {SafeAreaProvider,SafeAreaView} from 'react-native-safe-area-context';
import {books,evaluate,snapshots,watchTransitions} from './briefing';
import type {Signal} from './briefing';
import {oddsLabel,impliedProbability} from './odds';
import {researchCase} from './research';
import AsyncStorage from '@react-native-async-storage/async-storage';
import LiveWatchlist from './LiveWatchlist';
import {defaultProfile,storedProfile} from './bettorFlow';
import type {Profile,Watch} from './bettorFlow';
import LiveBriefing,{researchOrigin} from './LiveBriefing';
import {type,ui} from './visual';

const c={bg:ui.bg,panel:ui.paper,panel2:ui.soft,border:ui.stroke,text:ui.ink,muted:ui.muted,mint:ui.green,green:ui.greenBg,
 gold:ui.amber,amber:ui.amberBg,blue:ui.blue,dim:ui.muted,brand:ui.white,brandDeep:ui.ink,white:ui.white};
const percent=(n:number)=>(n*100).toFixed(1)+'%';
const signedPercent=(n:number)=>(n>0?'+':'')+percent(n);
const spread=(n:number)=>n>0?'+'+n:String(n);
type Tab='Briefing'|'Watchlist'|'Preferences';
const tabs:Tab[]=['Briefing','Watchlist','Preferences'];
function Button({label,onPress,primary=false}:{label:string;onPress:()=>void;primary?:boolean}) {
  return <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress} style={({pressed})=>[s.button,primary&&s.primary,pressed&&s.pressed]}><Text style={[s.buttonText,primary&&s.primaryText]}>{label}</Text></Pressable>;
}
function Pill({label,tone='blue'}:{label:string;tone?:'blue'|'mint'|'gold'}) {
  return <View style={[s.pill,tone==='mint'&&s.pillGreen,tone==='gold'&&s.pillGold]}><View style={[s.dot,{backgroundColor:c[tone]}]}/><Text style={[s.pillText,{color:c[tone]}]}>{label}</Text></View>;
}
function Screen(){
  const {width}=useWindowDimensions();
  const compact=width<600;
  const [tab,setTab]=useState<Tab>('Briefing');
  const [mode,setMode]=useState<'Live research'|'Demo replay'>(researchOrigin?'Live research':'Demo replay');
  const [step,setStep]=useState(0);
  const [profile,setProfile]=useState<Profile>(defaultProfile);
  const [profileReady,setProfileReady]=useState(false);
  useEffect(()=>{
    let live=true;
    void AsyncStorage.getItem('juju-profile-v1').then(raw=>{if(live)setProfile(storedProfile(raw));}).catch(()=>{}).finally(()=>{if(live)setProfileReady(true);});
    return ()=>{live=false;};
  },[]);
  useEffect(()=>{
    if(profileReady)void AsyncStorage.setItem('juju-profile-v1',JSON.stringify(profile)).catch(()=>{});
  },[profileReady,profile]);
  const selected=profile.books;
  const toggleLiveWatch=(w:Watch)=>setProfile(prev=>({...prev,watches:prev.watches.some(old=>old.id===w.id)?prev.watches.filter(old=>old.id!==w.id):
    [w,...prev.watches].slice(0,30)}));
  const removeWatch=(id:string)=>setProfile(prev=>({...prev,watches:prev.watches.filter(w=>w.id!==id)}));
  const [watches,setWatches]=useState<string[]>([]);
  const [open,setOpen]=useState<string|null>(null);
  const [notice,setNotice]=useState<string|null>(null);
  const now=snapshots[step];
  const sorted=[...now.games].sort((a,b)=>rank(evaluate(a,selected).status)-rank(evaluate(b,selected).status) ||
    (evaluate(b,selected).edge?.ev??-Infinity)-(evaluate(a,selected).edge?.ev??-Infinity));
  const found=sorted.filter(g=>evaluate(g,selected).status==='Worth a look');
  function rank(status:string) {return ({'Worth a look':0,Wait:1,Paused:2,Pass:3,Closed:4} as Record<string,number>)[status]??5;}
  function scan(){
    if(step===snapshots.length-1){setStep(0);setNotice('Replay restarted. Your demo watches are still saved.');return;}
    const next=snapshots[step+1];
    const alerts=watchTransitions(now,next,watches,selected);
    setStep(step+1);
    setNotice(alerts.length?alerts.map(a=>{
      const game=next.games.find(g=>g.id===a.id)!;
      return a.status==='Paused'?`Watch paused: ${game.selection}. New sample injury news changed the case.`:`Watch update: ${game.selection} ${spread(game.line)} reached your sample target.`;
    }).join(' '):'Sample scan complete. No saved watches changed.');
  }
  function toggle(id:string){setWatches(w=>w.includes(id)?w.filter(x=>x!==id):[...w,id]);}
  function card(g:Signal) {
    const {status,best,quotes,edge}=evaluate(g,selected), expanded=open===g.id, watched=watches.includes(g.id);
    const why=status==='Worth a look'?'The offered price beats both sample reference estimates.':status==='Wait'?'This price or its estimated edge misses the review threshold.':status==='Paused'?'Fictional injury news made the earlier benchmark unreliable.':status==='Closed'?'This market is closed. No watch can trigger.':'No usable exact-line price and benchmark at this check.';
    const research=researchCase(g.id,step);
    return <View key={g.id} style={[s.card,status==='Worth a look'&&s.cardMint]}>
      <View style={s.rowBetween}>
        <View style={s.row}><View style={s.team}><Text style={s.teamText}>{g.code}</Text></View><View style={s.flex}><Text style={s.match}>{g.match}</Text><Text style={s.note}>NFL  /  PRICE REVIEW</Text></View></View>
        <Pill label={status} tone={status==='Worth a look'?'mint':status==='Wait'||status==='Paused'?'gold':'blue'}/>
      </View>
      <View style={s.marketRow}>
        <View style={s.betCell}><Text style={s.note}>SPREAD</Text><Text style={s.price}>{g.selection} {spread(g.line)}</Text></View>
        <View style={s.offerCell}><Text style={s.offerLabel}>{best?best.book:'No exact quote'}</Text><Text style={s.offerNumber}>{best?oddsLabel(best.odds):'—'}</Text></View>
        <View style={s.edgeCell}><Text style={s.note}>EST. EDGE</Text><Text style={[s.edgeValue,{color:status==='Worth a look'?c.mint:c.muted}]}>{edge?signedPercent(edge.ev):'—'}</Text></View>
      </View>
      <Text style={s.researchHeadline}>{status==='Worth a look'||status==='Paused'?research.headline:why}</Text>
      {edge&&status==='Worth a look'&&<Text style={s.caption}>Break-even {percent(edge.breakEven)} · Vig-free benchmark {percent(edge.probability)}</Text>}
      <View style={s.actions}><Button label={expanded?'Hide evidence':'View evidence'} onPress={()=>setOpen(expanded?null:g.id)} primary={!expanded&&status==='Worth a look'}/>{(g.phase!=='closed'&&status!=='Paused'&&status!=='Pass') || watched ? <Button label={watched?'Remove watch':'Watch this line'} onPress={()=>toggle(g.id)}/>:null}</View>
      {expanded&&<View style={s.evidence}>
        <View style={s.researchLead}>
          <Text style={s.eyebrow}>JUJU RESEARCH  /  REPLAY</Text>
          <Text accessibilityRole="header" style={s.researchTitle}>{research.headline}</Text>
          <Text style={s.body}>{research.takeaway}</Text>
        </View>
        <Text accessibilityRole="header" style={s.subheading}>What Juju checked</Text>
        {research.observations.map(o=><View key={o.category} style={s.researchRow}>
          <View style={s.rowBetween}><Text style={s.researchCategory}>{o.category}</Text>
            <Text style={[s.researchRole,o.role==='Decisive'&&s.researchDecisive,o.role==='Caution'&&s.researchCaution]}>{o.role}</Text></View>
          <Text style={s.strong}>{o.finding}</Text><Text style={s.body}>{o.reading}</Text>
          <Text style={s.caption}>{o.source} · {o.observed}</Text>
        </View>)}
        <Text accessibilityRole="header" style={s.subheading}>Does the current price pay enough?</Text>
        {edge&&<View style={s.metrics}>
          <View style={s.metric}><Text style={s.note}>BREAK-EVEN</Text><Text style={s.metricValue}>{percent(edge.breakEven)}</Text></View>
          <View style={s.metric}><Text style={s.note}>VIG-FREE EST.</Text><Text style={s.metricValue}>{percent(edge.probability)}</Text></View>
          <View style={s.metric}><Text style={s.note}>EDGE RANGE</Text><Text style={s.metricValue}>{signedPercent(edge.low)} to {signedPercent(edge.high)}</Text></View>
        </View>}
        <Text style={s.body}><Text style={s.strong}>What changes the call: </Text>{status==='Paused'?'Wait for a fresh benchmark after the news.':`${spread(g.line)} at ${oddsLabel(g.target)} or better, with a positive edge across the reference prices and no material change in the evidence.`}</Text>
        <Text style={s.note}>EXACT-LINE QUOTES · SAMPLE {now.time} ET</Text>
        {quotes.length?quotes.map(q=><View key={q.book} style={s.evidenceRow}><Text style={s.body}>{q.book}</Text><Text style={s.strong}>{oddsLabel(q.odds)} · {(impliedProbability(q.odds)*100).toFixed(1)}% break-even</Text></View>):<Text style={s.body}>No exact quotes in scope.</Text>}
        {g.quotes.filter(q=>selected.includes(q.book)&&q.line!==g.line).map(q=><Text key={q.book} style={s.caption}>Excluded: {q.book} offered {spread(q.line)}, a different spread.</Text>)}
        {edge&&<>
          <Text style={s.note}>TWO-SIDED MARKET INPUTS · SAMPLE {now.time} ET</Text>
          {edge.sources.map(r=><View key={r.name} style={s.evidenceRow}><Text style={s.body}>{r.name}</Text><Text style={s.strong}>{oddsLabel(r.forOdds)} / {oddsLabel(r.againstOdds)}</Text></View>)}
        </>}
        <Text style={s.caption}>Estimate removes each reference book’s margin and uses the median. The range shows reference disagreement, not statistical confidence. Research context is not automatically added to the probability. No real betting pick.</Text>
        <View style={s.researchLead}>
          <Text style={s.researchCategory}>Learning from the next check</Text>
          <Text style={s.body}>{step===0?'The first call is on record. Run the replay to see which later finding changes it.':`The scan at ${snapshots[step-1].time} ET called this ${evaluate(snapshots[step-1].games.find(old=>old.id===g.id)!,selected).status.toLowerCase()} using the current book selection. This check calls it ${status.toLowerCase()}.`}</Text>
          <Text style={s.caption}>Production goal: record the reasoning before kickoff, grade it after settlement, and only keep signals that improve performance on unseen games. Model learning is not active in this demo.</Text>
        </View>
      </View>}
    </View>;
  }
  return <SafeAreaView style={s.safe}><StatusBar barStyle="light-content"/>
    <View style={s.header}><View style={s.innerHeader}><View style={s.row}><Text style={s.wordmark}>juju.</Text></View><View style={s.headerBadge}><Text style={s.headerBadgeText}>{mode==='Demo replay'?'SIMULATION':'RESEARCH ONLY'}</Text></View></View></View>
    <ScrollView key={tab} contentContainerStyle={[s.container,{paddingHorizontal:compact?18:32}]} keyboardShouldPersistTaps="handled">
      {tab==='Briefing'&&mode==='Live research'&&(profileReady?<LiveBriefing selected={selected}
        league={profile.league} market={profile.market} watches={profile.watches} toggleWatch={toggleLiveWatch}
        setLeague={league=>setProfile(prev=>({...prev,league}))} setMarket={market=>setProfile(prev=>({...prev,market}))}
        onPreferences={()=>setTab('Preferences')}/>:<Text style={s.body}>Loading your briefing…</Text>)}
      {tab==='Briefing'&&mode==='Demo replay'&&<>
        <View style={s.kickerRow}><View style={s.leagueChip}><Text style={s.leagueText}>NFL</Text></View><Text style={s.caption}>Pregame spreads</Text></View>
        <View style={s.sectionTop}><View style={s.flex}>
          <Text accessibilityRole="header" style={[s.h1,{fontSize:compact?32:38,lineHeight:compact?37:44}]}>Value briefing</Text>
          <Text style={s.heroText}>{found.length===0?'Nothing cleared your review threshold.':`${found.length} ${found.length===1?'candidate met':'candidates met'} the value threshold.`}</Text>
        </View><Button label={step===snapshots.length-1?'Restart replay':'Run next scan'} onPress={scan}/></View>
        <View style={s.scanBar}>
          <View style={s.scanDot}/><Text style={s.scanText}>Checked {now.time} ET</Text>
          <Text style={s.scanSeparator}>·</Text><Text style={s.scanText}>{selected.length} of {books.length} books</Text>
          {!compact&&<><Text style={s.scanSeparator}>·</Text><Text style={s.scanText}>{step===snapshots.length-1?'End of replay':`Next sample ${now.next} ET`}</Text></>}
        </View>
        <View style={s.sectionTop}><Text accessibilityRole="header" style={s.h2}>Best candidates</Text><Text style={s.caption}>Sample data</Text></View>
        {notice&&<View style={s.notice}><Text accessibilityLiveRegion="polite" style={s.noticeText}>{notice}</Text></View>}
        {selected.length===0&&<Text style={s.body}>No books selected. Add one in Preferences to scope your scan.</Text>}
        {sorted.map(card)}
      </>}
      {tab==='Watchlist'&&<>
        <Text style={s.eyebrow}>YOUR CONDITIONS</Text><Text accessibilityRole="header" style={s.h2}>Watchlist</Text>
        {mode==='Live research'?<LiveWatchlist watches={profile.watches} origin={researchOrigin} remove={removeWatch}/>:
          <Text style={s.heroText}>Replay watches use sample data only. Run the next scan to see what changes.</Text>}
        {mode==='Demo replay'&&<><View style={s.actions}><Button label={step===snapshots.length-1?'Restart replay':'Run next scan'} onPress={scan} primary/></View>
        {notice&&<View style={s.notice}><Text accessibilityLiveRegion="polite" style={s.noticeText}>{notice}</Text></View>}
        {watches.length?sorted.filter(g=>watches.includes(g.id)).map(card):<View style={s.card}><Text style={s.subheading}>No watches yet</Text><Text style={s.body}>Add an exact line from your briefing, then run the next scan to see what changes.</Text><View style={s.actions}><Button label="Back to briefing" onPress={()=>setTab('Briefing')}/></View></View>}</>}
      </>}
      {tab==='Preferences'&&<>
        <Text style={s.eyebrow}>SCOPE OF COVERAGE</Text><Text accessibilityRole="header" style={s.h2}>Preferences</Text>
        <Text style={s.heroText}>Set where Juju looks. Book selection changes which prices qualify, not the underlying evidence or target.</Text>
              <View style={s.modeSelector}>{(['Live research','Demo replay'] as const).map(view=><Pressable key={view} accessibilityRole="button" accessibilityState={{selected:view===mode}} style={[s.modeChoice,view===mode&&s.modeActive]} onPress={()=>{setMode(view);setTab('Briefing');}}><Text style={[s.modeLabel,view===mode&&s.modeActiveLabel]}>{view}</Text></Pressable>)}</View>
        <View style={s.card}><Text style={s.subheading}>Your sportsbooks</Text>{books.map(b=><Pressable accessibilityRole="checkbox" accessibilityState={{checked:selected.includes(b)}} onPress={()=>setProfile(prev=>({...prev,books:prev.books.includes(b)?prev.books.filter(x=>x!==b):[...prev.books,b]}))} key={b} style={s.evidenceRow}><Text style={s.body}>{b}</Text><Text style={selected.includes(b)?s.checked:s.caption}>{selected.includes(b)?'✓ Included':'Excluded'}</Text></Pressable>)}</View>
        <View style={s.card}><Text style={s.subheading}>Markets and alerts</Text><Text style={s.body}>Live research supports pregame spreads and totals. League, market, books, and exact-line watches are saved on this device.</Text></View>
      </>}
      <Text style={s.footer}>{mode==='Demo replay'?'Sample data only. Juju does not place bets.':'Research only. Juju does not place bets.'}</Text>
    </ScrollView>
    <View style={s.nav}><View style={s.navInner}>{tabs.map((t,i)=><Pressable key={t} accessibilityRole="tab" accessibilityState={{selected:t===tab}} accessibilityLabel={t==='Briefing'&&mode==='Live research'?'Today':t} style={[s.tab,t===tab&&s.tabActive]} onPress={()=>setTab(t)}><View style={[s.tabIcon,t===tab&&s.tabIconActive]}><Text accessible={false} style={[s.tabNum,t===tab&&s.activeColor]}>{['▤','◷','⚙︎'][i]}</Text></View><Text style={[s.tabText,t===tab&&s.activeColor]}>{t==='Briefing'&&mode==='Live research'?'Today':t}{t==='Watchlist'&&!!(mode==='Live research'?profile.watches.length:watches.length)?' · '+(mode==='Live research'?profile.watches.length:watches.length):''}</Text></Pressable>)}</View></View>
  </SafeAreaView>;
}
export default function App(){return <SafeAreaProvider><Screen/></SafeAreaProvider>;}
const s=StyleSheet.create({
 modeSelector:{flexDirection:'row',gap:2,backgroundColor:ui.soft,borderRadius:8,padding:3,marginBottom:13},modeChoice:{flex:1,minHeight:43,justifyContent:'center',alignItems:'center',borderRadius:6},modeActive:{backgroundColor:c.panel},modeLabel:{fontFamily:type.family,color:c.muted,fontSize:13,fontWeight:'700'},modeActiveLabel:{color:c.brandDeep,fontWeight:'700'},
 safe:{flex:1,backgroundColor:ui.bg},header:{backgroundColor:ui.navyDark},
 innerHeader:{width:'100%',maxWidth:920,alignSelf:'center',paddingHorizontal:18,paddingVertical:9,flexDirection:'row',alignItems:'center',justifyContent:'space-between'},
 container:{width:'100%',maxWidth:920,alignSelf:'center',paddingTop:10,paddingBottom:19},
 row:{flexDirection:'row',alignItems:'center',gap:10,flexShrink:1},
 rowBetween:{flexDirection:'row',alignItems:'center',justifyContent:'space-between',gap:8},flex:{flex:1,minWidth:0},
 wordmark:{fontFamily:type.family,color:c.white,fontSize:25,lineHeight:30,letterSpacing:-1.05,fontWeight:'500'},
 headerRule:{height:16,width:1,backgroundColor:ui.stroke,marginHorizontal:3},
 wordMeta:{fontFamily:type.family,color:ui.muted,fontSize:10,fontWeight:'600',letterSpacing:1.15},
 headerBadge:{backgroundColor:ui.soft,borderRadius:6,paddingHorizontal:7,paddingVertical:4},
 headerBadgeText:{fontFamily:type.family,fontSize:10,letterSpacing:.85,fontWeight:'600',color:ui.ink},
 kickerRow:{flexDirection:'row',alignItems:'center',gap:9,marginBottom:7},
 leagueChip:{borderRadius:5,backgroundColor:ui.soft,paddingHorizontal:7,paddingVertical:4},
 leagueText:{fontFamily:type.family,fontSize:11,fontWeight:'700',letterSpacing:.75,color:c.blue},
 h1:{color:c.text,fontWeight:'700',letterSpacing:-.7},
 heroText:{fontFamily:type.family,color:c.muted,fontSize:14,lineHeight:21,marginTop:5},
 eyebrow:{fontFamily:type.family,color:c.blue,fontSize:11,fontWeight:'700',letterSpacing:1.1,marginBottom:6},
 note:{fontFamily:type.family,color:c.dim,fontSize:10,fontWeight:'600',letterSpacing:.55},
 scanBar:{flexDirection:'row',alignItems:'center',flexWrap:'wrap',gap:6,borderBottomWidth:1,borderColor:c.border,paddingBottom:14,marginTop:10,marginBottom:14},
 scanDot:{height:6,width:6,borderRadius:3,backgroundColor:c.blue,marginRight:1},
 scanSeparator:{fontFamily:type.family,color:c.dim,fontSize:12},scanText:{fontFamily:type.family,color:c.muted,fontSize:12,fontWeight:'600'},
 h2:{fontFamily:type.family,fontSize:22,lineHeight:28,fontWeight:'700',color:c.text,letterSpacing:-.5},
 sectionTop:{flexDirection:'row',alignItems:'center',gap:8,justifyContent:'space-between',marginBottom:4},
 card:{backgroundColor:c.panel,borderColor:c.border,borderWidth:1,borderRadius:15,padding:13,marginTop:8,gap:8},
 cardMint:{borderColor:ui.stroke,borderTopWidth:3,borderTopColor:c.brand},
 body:{fontFamily:type.family,fontSize:14,color:c.muted,lineHeight:21},caption:{fontFamily:type.family,color:c.dim,fontSize:12,lineHeight:18},
 match:{fontFamily:type.family,color:c.text,fontWeight:'600',fontSize:15},team:{height:33,minWidth:35,borderRadius:6,alignItems:'center',justifyContent:'center',backgroundColor:ui.blueLight},
 teamText:{fontFamily:type.family,color:c.brandDeep,fontSize:10,fontWeight:'700'},
 marketRow:{flexDirection:'row',alignItems:'stretch',gap:7,marginVertical:2},
 betCell:{flex:1.35,minWidth:0,backgroundColor:c.bg,borderRadius:6,justifyContent:'center',padding:9,gap:3},
 offerCell:{flex:.9,minWidth:76,backgroundColor:ui.soft,borderColor:ui.stroke,borderWidth:1,borderRadius:6,justifyContent:'center',padding:8,gap:2},
 edgeCell:{flex:.72,minWidth:67,borderLeftWidth:1,borderColor:c.border,justifyContent:'center',paddingLeft:8,gap:3},
 offerLabel:{fontFamily:type.family,color:ui.muted,fontSize:11,fontWeight:'700'},
 offerNumber:{fontFamily:type.family,color:c.blue,fontSize:22,fontWeight:'700',fontVariant:['tabular-nums'],letterSpacing:-.6},
 price:{fontFamily:type.family,color:c.text,fontSize:17,fontWeight:'700',fontVariant:['tabular-nums'],letterSpacing:-.25},
 edgeValue:{fontFamily:type.family,fontSize:22,fontWeight:'700',fontVariant:['tabular-nums'],letterSpacing:-.55},
 metrics:{flexDirection:'row',flexWrap:'wrap',gap:7},
 metric:{flexGrow:1,backgroundColor:c.panel,borderWidth:1,borderColor:c.border,borderRadius:6,padding:8},
 metricValue:{fontFamily:type.family,color:c.text,fontSize:14,fontWeight:'600',marginTop:4,fontVariant:['tabular-nums']},
 pill:{flexDirection:'row',alignItems:'center',paddingHorizontal:7,paddingVertical:4,borderRadius:5,backgroundColor:c.panel2,gap:4,alignSelf:'flex-start'},
 pillGreen:{backgroundColor:c.green},pillGold:{backgroundColor:c.amber},
 pillText:{fontFamily:type.family,fontSize:10,fontWeight:'600'},dot:{width:4,height:4,borderRadius:2},
 button:{minHeight:44,borderRadius:6,borderWidth:1,borderColor:ui.stroke,paddingHorizontal:11,justifyContent:'center',backgroundColor:ui.soft,alignSelf:'flex-start'},
 buttonText:{fontFamily:type.family,color:c.blue,fontSize:13,fontWeight:'600'},primary:{backgroundColor:c.brand,borderColor:c.brand},primaryText:{color:ui.inverse},pressed:{opacity:.74},
 actions:{flexDirection:'row',flexWrap:'wrap',gap:7,marginTop:3},
 evidence:{backgroundColor:ui.soft,borderRadius:8,padding:11,marginTop:3,gap:8},
 researchHeadline:{fontFamily:type.family,color:c.text,fontSize:14,lineHeight:20,fontWeight:'700'},
 researchLead:{backgroundColor:ui.soft,borderColor:ui.stroke,borderWidth:1,borderRadius:7,padding:11,gap:6},
 researchTitle:{fontFamily:type.family,fontSize:20,lineHeight:25,fontWeight:'700',color:c.text},
 researchRow:{backgroundColor:c.panel,borderWidth:1,borderColor:c.border,borderRadius:7,padding:9,gap:4},
 researchCategory:{fontFamily:type.family,color:c.brandDeep,fontSize:13,fontWeight:'600'},
 researchRole:{fontFamily:type.family,color:c.dim,backgroundColor:ui.soft,paddingVertical:3,paddingHorizontal:6,borderRadius:4,fontSize:10,fontWeight:'600'},
 researchDecisive:{backgroundColor:ui.greenBg,color:c.blue},
 researchCaution:{backgroundColor:c.amber,color:c.gold},
 subheading:{fontFamily:type.family,fontSize:17,color:c.text,fontWeight:'700'},
 evidenceRow:{flexDirection:'row',alignItems:'center',justifyContent:'space-between',gap:8,paddingVertical:9,borderBottomWidth:1,borderColor:c.border},
 strong:{color:c.text,fontWeight:'600'},checked:{color:c.mint,fontWeight:'600'},
 notice:{marginTop:7,marginBottom:3,padding:10,borderRadius:7,borderColor:ui.stroke,borderWidth:1,backgroundColor:ui.soft},
 noticeText:{fontFamily:type.family,color:c.brandDeep,fontSize:13,fontWeight:'700',lineHeight:18},
 nav:{borderTopWidth:1,borderColor:c.border,backgroundColor:ui.bg},
 navInner:{width:'100%',maxWidth:920,alignSelf:'center',flexDirection:'row',gap:4,paddingHorizontal:12,paddingVertical:5},
 tab:{flex:1,alignItems:'center',justifyContent:'center',gap:1,paddingVertical:4,paddingHorizontal:4,minHeight:49,borderRadius:12},
 tabActive:{backgroundColor:'transparent'},tabIcon:{width:32,height:21,alignItems:'center',justifyContent:'center',borderRadius:7},tabIconActive:{backgroundColor:ui.soft},tabNum:{fontFamily:type.family,fontSize:17,lineHeight:19,color:c.dim,fontWeight:'700'},
 tabText:{fontFamily:type.family,fontSize:11,lineHeight:16,color:c.muted,fontWeight:'700'},activeColor:{color:ui.ink},
 footer:{fontFamily:type.family,color:c.dim,fontSize:11,marginTop:18,marginBottom:6},
});
