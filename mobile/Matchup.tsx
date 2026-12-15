import React,{useState} from 'react';
import {Image,Platform,StyleSheet,Text,View} from 'react-native';
import {teamIdentity} from './matchup';
import {type,ui} from './visual';

const preview=Platform.OS==='web'&&process.env.EXPO_PUBLIC_JUJU_PREVIEW_MARKS==='1';
const approvedOrigin=process.env.EXPO_PUBLIC_TEAM_MARKS_ORIGIN?.trim();
function Mark({team,compact}:{team:string;compact:boolean}){
  const id=teamIdentity(team,preview,approvedOrigin);
  const [missing,setMissing]=useState(false);
  if(!id.uri||missing)return <View style={[s.mark,s.initial,compact&&s.markCompact]} accessible={false}><Text style={s.initialText}>{id.initials}</Text></View>;
  return <View style={[s.mark,compact&&s.markCompact]} accessible={false}>
    <Image accessibilityIgnoresInvertColors accessible={false} resizeMode="contain" source={{uri:id.uri}} style={[s.image,compact&&s.imageCompact]}
      onError={()=>setMissing(true)} />
  </View>;
}
export default function Matchup({away,home,compact=false}:{away:string;home:string;compact?:boolean}){
  return <View accessibilityRole={compact?undefined:"header"} accessibilityLabel={`${away} at ${home}`} style={[s.block,compact&&s.blockCompact]}>
    <View style={[s.row,compact&&s.rowCompact]}><Mark key={away} team={away} compact={compact}/><Text style={[s.name,compact&&s.nameCompact]}>{away}</Text></View>
    <View style={[s.row,compact&&s.rowCompact]}><Mark key={home} team={home} compact={compact}/><Text style={[s.name,compact&&s.nameCompact]}>{home}</Text></View>
  </View>;
}
const s=StyleSheet.create({
 block:{gap:5,paddingVertical:1},row:{flexDirection:'row',gap:9,alignItems:'center',minHeight:29},
 blockCompact:{gap:3},rowCompact:{minHeight:21,gap:7},markCompact:{height:21,width:21,borderRadius:4},imageCompact:{height:18,width:18},nameCompact:{fontSize:13,lineHeight:18},
 mark:{width:29,height:29,borderRadius:6,backgroundColor:'#ECEFE8',alignItems:'center',justifyContent:'center',flexShrink:0},
 image:{width:24,height:24},initial:{backgroundColor:ui.soft,borderWidth:1,borderColor:ui.stroke},
 initialText:{fontFamily:type.family,fontSize:9,fontWeight:'500',color:ui.muted},name:{fontFamily:type.family,fontSize:16,lineHeight:22,fontWeight:'500',color:ui.ink,flex:1},
});
