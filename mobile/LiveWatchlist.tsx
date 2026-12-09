import React,{useEffect,useState} from 'react';
import {AppState,Pressable,StyleSheet,Text,View} from 'react-native';
import {decodeSlate,endpoint} from './liveSlate';
import type {ProviderQuote} from './liveSlate';
import {watchState} from './bettorFlow';
import type {Watch} from './bettorFlow';
import {oddsLabel} from './odds';
import {type,ui} from './visual';
import Matchup from './Matchup';

const scope=(w:Watch)=>w.league+':'+w.market;
export default function LiveWatchlist({watches,origin,remove}:{watches:Watch[];origin:string;remove:(id:string)=>void}){
  const [state,setState]=useState<Record<string,ProviderQuote[]>>({});
  const [now,setNow]=useState(Date.now);
  useEffect(()=>{
    if(!origin||!watches.length)return;
    let controller:AbortController|undefined,limit:ReturnType<typeof setTimeout>|undefined;
    let mounted=true;
    const update=async()=>{
      controller?.abort();clearTimeout(limit);
      const request=new AbortController();
      controller=request;
      const cutoff=setTimeout(()=>request.abort(),8000);limit=cutoff;
      const byScope=new Map(watches.filter(w=>Date.parse(w.kickoff)>Date.now()).map(w=>[scope(w),w]));
      const rows=await Promise.all([...byScope.entries()].map(async ([k,w])=>{
        try{
          const response=await fetch(endpoint(origin,w.league,w.market),{signal:request.signal});
          if(!response.ok)throw Error();
          const s=decodeSlate(await response.json(),w.league,w.market);
          return [k,s.status==='available'?s.quotes:undefined] as const;
        }catch{return [k,undefined] as const;}
      }));
      clearTimeout(cutoff);
      if(mounted&&controller===request){setNow(Date.now());setState(Object.fromEntries(rows.filter((a):a is readonly [string,ProviderQuote[]]=>!!a[1])));}
    };
    const first=setTimeout(()=>void update(),0);
    const timer=setInterval(()=>{setNow(Date.now());if(AppState.currentState==='active')void update();},30000);
    const listener=AppState.addEventListener('change',s=>{if(s==='active')void update();});
    return ()=>{mounted=false;controller?.abort();clearTimeout(limit);clearTimeout(first);clearInterval(timer);listener.remove();};
  },[origin,watches]);
  return <View style={s.wrap}>
    <Text style={s.text}>Saved on this device. Juju checks the saved quote while this view is open. No push alerts yet.</Text>
    {!watches.length&&<View style={s.empty}><Text style={s.title}>Nothing on watch</Text><Text style={s.text}>In Briefing, tap Watch on an exact line to track that number and price.</Text></View>}
    {watches.map(w=>{
      const status=watchState(w,state[scope(w)]??[],now,!!state[scope(w)]);
      return <View style={s.card} key={w.id}>
        <View style={s.top}><Text style={s.scope}>{w.league.toUpperCase()} · {w.market.toUpperCase()}</Text>
          <Text accessibilityLiveRegion="polite" style={[s.status,status==='Target available'&&s.good,status==='Target not met'&&s.wait]}>{status}</Text></View>
        <Matchup away={w.away} home={w.home}/>
        <Text style={s.text}>{w.book} · {w.selection} {w.market==='spreads'&&w.line>0?'+'+w.line:w.line} at {oddsLabel(w.minimumOdds)} or better</Text>
        <Pressable accessibilityRole="button" onPress={()=>remove(w.id)} style={s.button}><Text style={s.remove}>Remove watch</Text></Pressable>
      </View>;
    })}
  </View>;
}
const s=StyleSheet.create({
 wrap:{gap:10,paddingTop:8},card:{padding:13,gap:6,borderRadius:10,backgroundColor:ui.paper,borderWidth:1,borderColor:ui.stroke},
 title:{fontFamily:type.family,fontSize:16,fontWeight:'700',color:ui.ink},text:{fontFamily:type.family,fontSize:13,lineHeight:19,color:ui.muted},
 top:{flexDirection:'row',justifyContent:'space-between',alignItems:'center',gap:6},scope:{fontFamily:type.family,fontSize:10,fontWeight:'700',letterSpacing:.55,color:ui.blue},
 status:{fontFamily:type.family,backgroundColor:ui.soft,color:ui.muted,paddingHorizontal:7,paddingVertical:4,borderRadius:7,fontSize:11,fontWeight:'700'},
 good:{backgroundColor:ui.greenBg,color:ui.green},wait:{backgroundColor:ui.amberBg,color:ui.amber},
 button:{minHeight:44,justifyContent:'center',alignSelf:'flex-start',paddingHorizontal:2},
 remove:{fontFamily:type.family,color:ui.ink,fontWeight:'800',fontSize:12},empty:{borderRadius:14,backgroundColor:ui.blueLight,padding:14,gap:4},
});
