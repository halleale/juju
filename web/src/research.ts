import type { Game } from './types';
import { pickSummary, sourceLink } from './ux';

type Finding = {detail:string; urls:string[]; label:string; at?:string};
const normalize=(value?:string)=>value?.trim().replace(/\s+/g,' ').toLowerCase().replace(/[.!?]+$/,'') || '';

// Keep the saved wording. A report, a market observation and a published pick
// are distinct even when the server returns them together.
export function matchupRead(game:Game) {
  const web=game.webResearch;
  const stale=web?.state==='stale';
  const blocked=game.scheduleChanged || game.scheduleOnly || !!game.researchGap;
  const allowed=!blocked && (!web || web.state==='live' || stale);
  const note=allowed ? game.brief?.web : null;
  const move=game.scheduleChanged || game.scheduleOnly ? null : game.brief?.move;
  const facts=new Map<string,Finding>();
  function add(label:string,detail:string,source:string,at?:string) {
    const key=normalize(detail);
    if(!key || !sourceLink(source)) return;
    const prior=facts.get(key);
    if(!prior) facts.set(key,{label,detail:detail.trim(),urls:[source],at});
    else if(!prior.urls.includes(source)) prior.urls.push(source);
  }
  if(note) add('AI research',note.detail,note.sourceUrl,note.observedAt);
  if(allowed && web) {
    for(const [label,items] of [['Matchup',web.matchup],['Schedule and rest',web.situational],['Player news',web.injuries]] as const) {
      for(const item of items || []) add(label,item.detail,item.sourceUrl,web.researchedAt);
    }
    // Summaries may concatenate the same underlying claims.
    if(!facts.size && web.summary) {
      for(const url of web.sources || []) add('AI research',web.summary,url,web.researchedAt);
    }
  }
  const findings=[...facts.values()];
  const current=stale?[]:findings;
  const lead=current[0];
  const thesis=game.reasoning?.thesis?.trim() || game.thesis?.bull?.trim();
  const takeaway=lead?.detail || move?.detail || thesis;
  const decision=pickSummary(game);
  const published=decision.status==='play'||decision.status==='lean';
  const seen=new Set([normalize(takeaway),normalize(move?.detail),normalize(move?.meaning),
    ...current.map(item=>normalize(item.detail)),published?normalize(decision.detail):'']);
  function distinct(options:(string|undefined)[]) {
    const value=options.find(item=>!seen.has(normalize(item)) && !!normalize(item));
    if(value) seen.add(normalize(value));
    return value?.trim();
  }
  const risk=distinct([published?game.pick?.countercase:undefined,move?.counterpoint,game.reasoning?.countercase,game.thesis?.bear]);
  const follow=game.nextCheck;
  const closed=follow?.status==='resolved'||follow?.status==='closed';
  if(closed) seen.add(normalize(follow?.detail));
  const next=distinct([closed?undefined:follow?.detail,move?.nextCheck,...(game.reasoning?.invalidators||[])]);
  const nextSource=next && normalize(follow?.detail)===normalize(next) && sourceLink(follow?.sourceUrl)?follow.sourceUrl:undefined;
  const context=distinct([thesis]);
  return {takeaway,lead,move,risk,next,nextSource,context,more:current.slice(1),earlier:stale?findings:[]};
}
