import React,{useEffect,useState} from 'react';
import {AppState,Pressable,StyleSheet,Text,View} from 'react-native';
import {decodeSlate,endpoint} from './liveSlate';
import type {ProviderQuote} from './liveSlate';
import {watchState} from './bettorFlow';
import type {Watch} from './bettorFlow';
import {oddsLabel} from './odds';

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
    {!watches.length&&<Text style={s.text}>No live watches. Open a current line in the briefing to save it.</Text>}
    {watches.map(w=><View style={s.card} key={w.id}>
      <Text style={s.title}>{w.away} at {w.home}</Text>
      <Text style={s.text}>{w.book} · {w.selection} {w.market==='spreads'&&w.line>0?'+'+w.line:w.line} at {oddsLabel(w.minimumOdds)} or better</Text>
      <Text accessibilityLiveRegion="polite" style={s.title}>{watchState(w,state[scope(w)]??[],now,!!state[scope(w)])}</Text>
      <Pressable accessibilityRole="button" onPress={()=>remove(w.id)} style={s.button}><Text style={s.text}>Remove watch</Text></Pressable>
    </View>)}
  </View>;
}
const s=StyleSheet.create({wrap:{gap:10},card:{padding:12,gap:5,borderRadius:8,backgroundColor:'#FFFFFF',borderWidth:1,borderColor:'#D9E3F1'},
  title:{fontSize:15,fontWeight:'800',color:'#102340'},text:{fontSize:14,color:'#415675'},button:{minHeight:44,justifyContent:'center',alignSelf:'flex-start',paddingHorizontal:7}});
