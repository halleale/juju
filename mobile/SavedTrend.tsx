import React,{useState} from 'react';
import {StyleSheet,Text,View} from 'react-native';
import {savedTrend,type LineTick} from './trend';
import {type,ui} from './visual';

export default function SavedTrend({history,cutoff,format}:{history:LineTick[];cutoff:number;format:(n:number)=>string}){
  const [width,setWidth]=useState(0);
  const trend=savedTrend(history,cutoff);
  if(!trend)return null;
  const h=52, pad=6, rows=trend.rows;
  const points=rows.map(row=>({x:pad+row.x*Math.max(0,width-2*pad),y:pad+row.y*(h-2*pad)}));
  return <View style={s.panel}
    accessibilityLabel={`Saved line, first ${format(rows[0].line)}, latest ${format(rows[rows.length-1].line)}; ${rows.length} observations`}>
    <View style={s.meta}><Text style={s.label}>Saved line</Text><Text style={s.value}>{format(rows[rows.length-1].line)}</Text></View>
    <View style={s.plot} onLayout={e=>setWidth(e.nativeEvent.layout.width)} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      {width>12&&points.map((p,i)=>{
        const previous=points[i-1];
        if(!previous)return <View key={rows[i].at} style={[s.dot,{left:p.x-3,top:p.y-3}]}/>;
        const dx=p.x-previous.x,dy=p.y-previous.y,length=Math.hypot(dx,dy);
        return <React.Fragment key={rows[i].at}>
          <View style={[s.segment,{width:length,left:(p.x+previous.x-length)/2,top:(p.y+previous.y)/2-1,
            transform:[{rotate:`${Math.atan2(dy,dx)}rad` as const}]}]}/>
          <View style={[s.dot,{left:p.x-3,top:p.y-3}]}/>
        </React.Fragment>;
      })}
    </View>
    <View style={s.meta}><Text style={s.caption}>First observed</Text><Text style={s.caption}>Latest saved</Text></View>
  </View>;
}
const s=StyleSheet.create({
 panel:{backgroundColor:ui.paper,borderRadius:12,padding:12,gap:5},
 meta:{flexDirection:'row',justifyContent:'space-between',alignItems:'baseline',gap:8},
 plot:{height:52,position:'relative'},
 segment:{position:'absolute',height:2,borderRadius:1,backgroundColor:ui.weak},
 dot:{position:'absolute',width:6,height:6,borderRadius:3,backgroundColor:ui.green},
 label:{fontFamily:type.family,color:ui.muted,fontSize:13,fontWeight:'500'},
 value:{fontFamily:type.family,color:ui.ink,fontSize:21,fontWeight:'600',fontVariant:['tabular-nums']},
 caption:{fontFamily:type.family,color:ui.muted,fontSize:11}
});
