import React, {useState} from 'react';
import {Pressable, ScrollView, StatusBar, StyleSheet, Text, View, useWindowDimensions} from 'react-native';
import {SafeAreaProvider,SafeAreaView} from 'react-native-safe-area-context';
import {books,evaluate,snapshots,watchTransitions} from './briefing';
import type {Book,Signal} from './briefing';
import {oddsLabel,impliedProbability} from './odds';

const c={bg:'#090F1A',panel:'#111A2A',panel2:'#152236',border:'#27364C',text:'#F4F7FF',muted:'#A8B7CF',mint:'#A5FFCE',green:'#18382F',gold:'#FFD785',amber:'#352A1D',blue:'#A9BDFF',dim:'#87A0C0'};
const percent=(n:number)=>(n*100).toFixed(1)+'%';
const signedPercent=(n:number)=>(n>0?'+':'')+percent(n);
const spread=(n:number)=>n>0?'+'+n:String(n);
const abbr=(b:Book)=>b==='DraftKings'?'DK':b==='FanDuel'?'FD':'MGM';
type Tab='Briefing'|'Watchlist'|'Preferences';
const tabs:Tab[]=['Briefing','Watchlist','Preferences'];
function Button({label,onPress,primary=false}:{label:string;onPress:()=>void;primary?:boolean}) {
  return <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress} style={({pressed})=>[s.button,primary&&s.primary,pressed&&s.pressed]}><Text style={[s.buttonText,primary&&s.primaryText]}>{label}</Text></Pressable>;
}
function Pill({label,tone='blue'}:{label:string;tone?:'blue'|'mint'|'gold'}) {
  return <View style={[s.pill,tone==='mint'&&s.pillGreen,tone==='gold'&&s.pillGold]}><View style={[s.dot,{backgroundColor:c[tone]}]}/><Text style={[s.pillText,{color:c[tone]}]}>{label}</Text></View>;
}
function Radar({compact}:{compact:boolean}) {
  const size=compact?130:185;
  return <View pointerEvents="none" accessibilityElementsHidden importantForAccessibility="no-hide-descendants" style={[s.radar,{width:size,height:size,right:compact?-34:25,top:compact?-36:-24}]}>
    {[1,.77,.54,.30].map((r,i)=><View key={r} style={{position:'absolute',width:r*size,height:r*size,borderRadius:size,borderWidth:1,borderColor:i===0?'#35506B':'#335574',left:(1-r)*size/2,top:(1-r)*size/2}}/>)}
    <View style={{position:'absolute',left:size/2,top:0,bottom:0,width:1,backgroundColor:'#34546F'}}/>
    <View style={{position:'absolute',top:size/2,left:0,right:0,height:1,backgroundColor:'#34546F'}}/>
    <View style={{position:'absolute',left:size/2,top:size/2,width:size*.39,height:1.5,backgroundColor:'#7FDDB7',transformOrigin:'left center',transform:[{rotate:'-35deg'}]}}/>
    <View style={{position:'absolute',left:size*.49,top:size*.49,width:6,height:6,borderRadius:6,backgroundColor:c.mint}}/>
    <View style={{position:'absolute',left:size*.76,top:size*.32,width:7,height:7,borderRadius:7,backgroundColor:c.mint}}/>
    <View style={{position:'absolute',left:size*.29,top:size*.65,width:5,height:5,borderRadius:5,backgroundColor:c.blue}}/>
  </View>;
}

function Screen(){
  const {width}=useWindowDimensions();
  const compact=width<600;
  const [tab,setTab]=useState<Tab>('Briefing');
  const [step,setStep]=useState(0);
  const [selected,setSelected]=useState<Book[]>([...books]);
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
    const prior=step>0?snapshots[step-1].games.find(x=>x.id===g.id):undefined;
    const priorBest=prior?evaluate(prior,selected).best:undefined;
    const sameBookMove=priorBest&&best&&priorBest.book===best.book&&priorBest.odds!==best.odds
      ? `${best.book} moved from ${oddsLabel(priorBest.odds)} to ${oddsLabel(best.odds)} on the same spread.` : null;
    return <View key={g.id} style={[s.card,status==='Worth a look'&&s.cardMint]}>
      <View style={s.rowBetween}>
        <View style={s.row}><View style={[s.team,{borderColor:g.color}]}><Text style={[s.teamText,{color:g.color}]}>{g.code}</Text></View><View style={s.flex}><Text style={s.match}>{g.match}</Text><Text style={s.note}>PREGAME SPREAD · DEMO</Text></View></View>
        <Pill label={status} tone={status==='Worth a look'?'mint':status==='Wait'||status==='Paused'?'gold':'blue'}/>
      </View>
      <View style={s.priceBox}><View style={s.flex}><Text style={s.note}>THE BET</Text><Text style={s.price}>{g.selection} {spread(g.line)}</Text><Text style={s.caption}>{best?`${oddsLabel(best.odds)} at ${best.book}`:'No exact quote'}</Text></View><View style={s.quotePrice}><Text style={s.note}>EST. MARKET EDGE</Text><Text style={[s.edgeValue,{color:status==='Worth a look'?c.mint:c.muted}]}>{edge?signedPercent(edge.ev):'—'}</Text><Text style={s.caption}>Demo estimate</Text></View></View>
      <Text style={s.body}>{why}</Text>
      {edge&&status==='Worth a look'&&<Text style={s.caption}>Break-even {percent(edge.breakEven)} · Vig-free benchmark {percent(edge.probability)}</Text>}
      <View style={s.actions}><Button label={expanded?'Hide evidence':'View evidence'} onPress={()=>setOpen(expanded?null:g.id)}/>{(g.phase!=='closed'&&status!=='Paused'&&status!=='Pass') || watched ? <Button label={watched?'Remove watch':'Watch this line'} onPress={()=>toggle(g.id)} primary={!watched&&status==='Wait'}/>:null}</View>
      {expanded&&<View style={s.evidence}>
        <Text accessibilityRole="header" style={s.subheading}>The case for this line</Text>
        {edge&&<View style={s.metrics}>
          <View style={s.metric}><Text style={s.note}>BREAK-EVEN</Text><Text style={s.metricValue}>{percent(edge.breakEven)}</Text></View>
          <View style={s.metric}><Text style={s.note}>VIG-FREE EST.</Text><Text style={s.metricValue}>{percent(edge.probability)}</Text></View>
          <View style={s.metric}><Text style={s.note}>EDGE RANGE</Text><Text style={s.metricValue}>{signedPercent(edge.low)} to {signedPercent(edge.high)}</Text></View>
        </View>}
        <Text style={s.body}>{g.context}</Text>
        {sameBookMove&&<Text style={s.body}><Text style={s.strong}>Since the last scan: </Text>{sameBookMove}</Text>}
        {g.id==='buf'&&<Text style={s.body}><Text style={s.strong}>Why +3.5 matters: </Text>Buffalo losing by exactly 3 covers +3.5 but loses at +2.5. These are different bets.</Text>}
        {g.id==='det'&&<Text style={s.body}><Text style={s.strong}>Why -2.5 matters: </Text>Detroit winning by exactly 3 covers -2.5 but pushes at -3.</Text>}
        <Text style={s.body}><Text style={s.strong}>Strongest caveat: </Text>{g.risk}</Text>
        <Text style={s.body}><Text style={s.strong}>What changes the call: </Text>{status==='Paused'?'Wait for a fresh benchmark after the news.':`${spread(g.line)} at ${oddsLabel(g.target)} or better, with a positive edge across the reference prices and no material change in the evidence.`}</Text>
        <Text style={s.note}>EXACT-LINE QUOTES · SAMPLE {now.time} ET</Text>
        {quotes.length?quotes.map(q=><View key={q.book} style={s.evidenceRow}><Text style={s.body}>{q.book}</Text><Text style={s.strong}>{oddsLabel(q.odds)} · {(impliedProbability(q.odds)*100).toFixed(1)}% break-even</Text></View>):<Text style={s.body}>No exact quotes in scope.</Text>}
        {g.quotes.filter(q=>selected.includes(q.book)&&q.line!==g.line).map(q=><Text key={q.book} style={s.caption}>Excluded: {q.book} offered {spread(q.line)}, a different spread.</Text>)}
        {edge&&<>
          <Text style={s.note}>TWO-SIDED MARKET INPUTS · SAMPLE {now.time} ET</Text>
          {edge.sources.map(r=><View key={r.name} style={s.evidenceRow}><Text style={s.body}>{r.name}</Text><Text style={s.strong}>{oddsLabel(r.forOdds)} / {oddsLabel(r.againstOdds)}</Text></View>)}
        </>}
        <Text style={s.caption}>Estimate removes each reference book’s margin and uses the median. The range shows reference disagreement, not statistical confidence. No real betting pick.</Text>
      </View>}
    </View>;
  }
  return <SafeAreaView style={s.safe}><StatusBar barStyle="light-content"/>
    <View style={s.header}><View style={s.innerHeader}><View style={s.row}><View style={s.mark}><Text style={s.markText}>j.</Text></View><Text style={s.wordmark}>juju</Text><Text style={s.wordSep}>/</Text><Text style={s.wordMeta}>NFL LAB</Text></View><Pill label="DEMO REPLAY" tone="gold"/></View></View>
    <ScrollView key={tab} contentContainerStyle={[s.container,{paddingHorizontal:compact?18:32}]} keyboardShouldPersistTaps="handled">
      {tab==='Briefing'&&<>
        <View style={s.hero}><Radar compact={compact}/><View style={[s.heroCopy,{maxWidth:compact?'83%':'65%'}]}>
          <Text style={s.eyebrow}>AGENT BRIEFING / NFL</Text>
          <Text accessibilityRole="header" style={[s.h1,{fontSize:compact?35:46,lineHeight:compact?39:50}]}>Value briefing</Text>
          <Text style={s.heroText}>{found.length===0?'Nothing cleared your review threshold. No need to force a play.':`${found.length} ${found.length===1?'candidate cleared':'candidates cleared'} the sample value screen.`}</Text>
        </View></View>
        <View style={s.statusGrid}>
          <View style={s.stat}><Text style={s.note}>LAST SCAN · ET</Text><Text style={s.statValue}>{now.time}</Text></View>
          <View style={s.stat}><Text style={s.note}>NEXT SAMPLE</Text><Text style={s.statValue}>{now.next}</Text></View>
          <View style={s.stat}><Text style={s.note}>YOUR BOOKS</Text><Text style={s.statValue}>{selected.length} of {books.length}</Text></View>
        </View>
        <View style={s.sectionTop}><View style={s.flex}><Text accessibilityRole="header" style={s.h2}>Best candidates</Text></View><Button label={step===snapshots.length-1?'Restart replay':'Run next scan'} onPress={scan}/></View>
        <Text style={s.caption}>Simulated market data · Not live picks</Text>
        {notice&&<View style={s.notice}><Text accessibilityLiveRegion="polite" style={s.noticeText}>{notice}</Text></View>}
        {selected.length===0&&<Text style={s.body}>No books selected. Add one in Preferences to scope your scan.</Text>}
        {sorted.map(card)}
      </>}
      {tab==='Watchlist'&&<>
        <Text style={s.eyebrow}>YOUR CONDITIONS</Text><Text accessibilityRole="header" style={s.h2}>Watchlist</Text>
        <Text style={s.heroText}>Juju checks the exact spread and price, then looks for anything that invalidates the watch. Demo updates appear here and in your briefing.</Text>
        <View style={s.actions}><Button label={step===snapshots.length-1?'Restart replay':'Run next scan'} onPress={scan} primary/></View>
        {notice&&<View style={s.notice}><Text accessibilityLiveRegion="polite" style={s.noticeText}>{notice}</Text></View>}
        {watches.length?sorted.filter(g=>watches.includes(g.id)).map(card):<View style={s.card}><Text style={s.subheading}>No watches yet</Text><Text style={s.body}>Add an exact line from your briefing, then run the next scan to see what changes.</Text><View style={s.actions}><Button label="Back to briefing" onPress={()=>setTab('Briefing')}/></View></View>}
      </>}
      {tab==='Preferences'&&<>
        <Text style={s.eyebrow}>SCOPE OF COVERAGE</Text><Text accessibilityRole="header" style={s.h2}>Preferences</Text>
        <Text style={s.heroText}>Set where Juju looks. Book selection changes which prices qualify, not the underlying evidence or target.</Text>
        <View style={s.card}><Text style={s.subheading}>Your sportsbooks</Text>{books.map(b=><Pressable accessibilityRole="checkbox" accessibilityState={{checked:selected.includes(b)}} onPress={()=>setSelected(prev=>prev.includes(b)?prev.filter(x=>x!==b):[...prev,b])} key={b} style={s.evidenceRow}><Text style={s.body}>{b}</Text><Text style={selected.includes(b)?s.checked:s.caption}>{selected.includes(b)?'✓ Included':'Excluded'}</Text></Pressable>)}</View>
        <View style={s.card}><Text style={s.subheading}>Markets and alerts</Text><Text style={s.body}>NFL pregame spreads only. This replay uses in-app updates, not notifications. Your settings apply for this session.</Text></View>
      </>}
      <Text style={s.footer}>JUJU / PRODUCT PROTOTYPE · SAMPLE ODDS ONLY</Text>
    </ScrollView>
    <View style={s.nav}><View style={s.navInner}>{tabs.map((t,i)=><Pressable key={t} accessibilityRole="tab" accessibilityState={{selected:t===tab}} accessibilityLabel={t} style={[s.tab,t===tab&&s.tabActive]} onPress={()=>setTab(t)}><Text style={[s.tabNum,t===tab&&s.activeColor]}>{['◈','◎','≡'][i]}</Text><Text style={[s.tabText,t===tab&&s.activeColor]}>{t}{t==='Watchlist'&&watches.length?' · '+watches.length:''}</Text></Pressable>)}</View></View>
  </SafeAreaView>;
}
export default function App(){return <SafeAreaProvider><Screen/></SafeAreaProvider>;}
const s=StyleSheet.create({
 safe:{flex:1,backgroundColor:c.bg},header:{borderBottomWidth:1,borderColor:c.border},innerHeader:{width:'100%',maxWidth:956,alignSelf:'center',paddingHorizontal:20,paddingVertical:13,flexDirection:'row',alignItems:'center',justifyContent:'space-between'},
 container:{width:'100%',maxWidth:956,alignSelf:'center',paddingVertical:22},row:{flexDirection:'row',alignItems:'center',gap:9,flexShrink:1},rowBetween:{flexDirection:'row',alignItems:'center',justifyContent:'space-between',gap:8},flex:{flex:1,minWidth:0},
 mark:{width:36,height:36,borderRadius:11,backgroundColor:c.mint,alignItems:'center',justifyContent:'center'},markText:{color:'#10261C',fontSize:25,fontWeight:'900',lineHeight:28},wordmark:{color:c.text,fontSize:25,letterSpacing:-1,fontWeight:'900'},wordSep:{color:c.dim,fontSize:19},wordMeta:{color:c.dim,fontSize:11,letterSpacing:1.35,fontWeight:'700'},
 hero:{position:'relative',backgroundColor:'#15263B',borderWidth:1,borderColor:'#314866',borderRadius:22,overflow:'hidden',paddingHorizontal:20,paddingVertical:16,minHeight:132,justifyContent:'center'},heroCopy:{zIndex:1},radar:{position:'absolute',opacity:.86},
 eyebrow:{color:c.mint,fontSize:11,fontWeight:'800',letterSpacing:2.0,marginBottom:8},h1:{color:c.text,fontWeight:'900',letterSpacing:-1.8},heroText:{color:c.muted,fontSize:16,lineHeight:23,marginTop:8},
 statusGrid:{flexDirection:'row',gap:8,marginTop:8,marginBottom:16},stat:{backgroundColor:c.panel,borderWidth:1,borderColor:c.border,borderRadius:13,flex:1,minWidth:0,paddingHorizontal:10,paddingVertical:12},statValue:{fontSize:15,marginTop:4,color:c.text,fontWeight:'800',fontVariant:['tabular-nums']},
 note:{color:c.dim,fontSize:10,fontWeight:'800',letterSpacing:.7,marginTop:2},h2:{fontSize:25,lineHeight:31,fontWeight:'900',color:c.text,letterSpacing:-.7},sectionTop:{flexDirection:'row',alignItems:'center',gap:5,justifyContent:'space-between',marginBottom:5},
 card:{backgroundColor:c.panel,borderColor:c.border,borderWidth:1,borderRadius:18,padding:15,marginTop:12,gap:9},cardMint:{borderColor:'#42685D'},body:{fontSize:14,color:c.muted,lineHeight:21},caption:{color:c.dim,fontSize:12,lineHeight:18},match:{color:c.text,fontWeight:'800',fontSize:16},team:{height:36,minWidth:37,borderWidth:1,borderRadius:10,alignItems:'center',justifyContent:'center',backgroundColor:'#17283E'},teamText:{fontSize:11,fontWeight:'900'},
 priceBox:{flexDirection:'row',alignItems:'center',backgroundColor:c.bg,borderRadius:12,padding:10,gap:12},price:{color:c.text,fontSize:18,fontWeight:'900',fontVariant:['tabular-nums']},target:{color:c.mint,fontSize:17,fontWeight:'800',fontVariant:['tabular-nums']},quotePrice:{alignItems:'flex-end',minWidth:41},
 edgeValue:{fontSize:27,fontWeight:'900',fontVariant:['tabular-nums'],letterSpacing:-.7},
 metrics:{flexDirection:'row',flexWrap:'wrap',gap:7},metric:{flexGrow:1,backgroundColor:c.bg,borderWidth:1,borderColor:c.border,borderRadius:9,padding:8},metricValue:{color:c.text,fontSize:14,fontWeight:'800',marginTop:4,fontVariant:['tabular-nums']},
 pill:{flexDirection:'row',alignItems:'center',paddingHorizontal:8,paddingVertical:5,borderRadius:20,backgroundColor:'#202B46',gap:5,alignSelf:'flex-start'},pillGreen:{backgroundColor:c.green},pillGold:{backgroundColor:c.amber},pillText:{fontSize:10,fontWeight:'800'},dot:{width:5,height:5,borderRadius:3},
 button:{minHeight:42,borderRadius:10,borderWidth:1,borderColor:'#3B5272',paddingHorizontal:12,justifyContent:'center',backgroundColor:c.panel2,alignSelf:'flex-start'},buttonText:{color:c.text,fontSize:13,fontWeight:'800'},primary:{backgroundColor:c.mint,borderColor:c.mint},primaryText:{color:'#0B2318'},pressed:{opacity:.74},actions:{flexDirection:'row',flexWrap:'wrap',gap:8,marginTop:4},
 evidence:{borderTopWidth:1,borderColor:c.border,paddingTop:12,marginTop:2,gap:8},subheading:{fontSize:17,color:c.text,fontWeight:'900'},evidenceRow:{flexDirection:'row',alignItems:'center',justifyContent:'space-between',gap:8,paddingVertical:9,borderBottomWidth:1,borderColor:c.border},strong:{color:c.text,fontWeight:'800'},checked:{color:c.mint,fontWeight:'800'},
 notice:{marginTop:10,padding:12,borderRadius:11,borderColor:'#3F685F',borderWidth:1,backgroundColor:c.green},noticeText:{color:c.mint,fontSize:13,fontWeight:'700',lineHeight:18},
 nav:{borderTopWidth:1,borderColor:c.border,backgroundColor:c.bg},navInner:{width:'100%',maxWidth:956,alignSelf:'center',flexDirection:'row',gap:4,paddingHorizontal:14,paddingVertical:8},tab:{flex:1,flexDirection:'row',alignItems:'center',justifyContent:'center',gap:5,paddingVertical:9,paddingHorizontal:4,minHeight:44,borderRadius:10},tabActive:{backgroundColor:'#17283A'},tabNum:{fontSize:15,color:c.dim,fontWeight:'800'},tabText:{fontSize:12,color:c.muted,fontWeight:'800'},activeColor:{color:c.mint},
 footer:{color:c.dim,fontSize:10,fontWeight:'800',letterSpacing:1.6,marginTop:24,marginBottom:6},
});
