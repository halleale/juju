import React,{useState} from 'react';
import {Image,Platform,StyleSheet,Text,View} from 'react-native';
import {teamIdentity} from './matchup';
import {type,ui} from './visual';

const preview=Platform.OS==='web'&&process.env.EXPO_PUBLIC_JUJU_PREVIEW_MARKS==='1';
const approvedOrigin=process.env.EXPO_PUBLIC_TEAM_MARKS_ORIGIN?.trim();
function Mark({team}:{team:string}){
  const id=teamIdentity(team,preview,approvedOrigin);
  const [missing,setMissing]=useState(false);
  if(!id.uri||missing)return <View style={[s.mark,s.initial]} accessible={false}><Text style={s.initialText}>{id.initials}</Text></View>;
  return <View style={s.mark} accessible={false}>
    <Image accessibilityIgnoresInvertColors accessible={false} resizeMode="contain" source={{uri:id.uri}} style={s.image}
      onError={()=>setMissing(true)} />
  </View>;
}
export default function Matchup({away,home}:{away:string;home:string}){
  return <View accessibilityRole="header" accessibilityLabel={`${away} at ${home}`} style={s.block}>
    <View style={s.row}><Mark key={away} team={away}/><Text style={s.name}>{away}</Text></View>
    <View style={s.row}><Mark key={home} team={home}/><Text style={s.name}>{home}</Text></View>
  </View>;
}
const s=StyleSheet.create({
 block:{gap:5,paddingVertical:1},row:{flexDirection:'row',gap:9,alignItems:'center',minHeight:29},
 mark:{width:29,height:29,borderRadius:6,backgroundColor:'#ECEFE8',alignItems:'center',justifyContent:'center',flexShrink:0},
 image:{width:24,height:24},initial:{backgroundColor:ui.soft,borderWidth:1,borderColor:ui.stroke},
 initialText:{fontFamily:type.family,fontSize:9,fontWeight:'600',color:ui.muted},name:{fontFamily:type.family,fontSize:16,lineHeight:22,fontWeight:'600',color:ui.ink,flex:1},
});
