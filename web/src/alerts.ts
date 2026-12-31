import type {FeedEvent, SlateResponse} from './types';
import {hasWebReport, rankedPicks, watchId} from './ux';

export const TOPICS = {
  line_move: 'Line and price changes',
  injury_flip: 'Player availability changes',
  research: 'New research reports',
  pick: 'Published picks and leans',
};
export type Topic = keyof typeof TOPICS;
export const TOPIC_KEY = 'juju.watch-topics.v1';
export function readTopics(raw:string|null):Topic[] {
  try {
    const parsed=JSON.parse(raw||'null');
    if(Array.isArray(parsed)) return (Object.keys(TOPICS) as Topic[]).filter(k=>parsed.includes(k));
  } catch { /* Use the original two categories for legacy devices. */ }
  return ['line_move','injury_flip'];
}

// The inbox stays usable without browser permission. Delivery preferences only affect push.
export function watchUpdates(feed:FeedEvent[],slate:SlateResponse|null,ids:string[],now:number):FeedEvent[] {
  const watched=new Set(ids);
  const seen=new Set<string>();
  const entries:FeedEvent[]=[];
  const time=(e:FeedEvent)=>Date.parse(e.generatedAt || e.savedAt || '') || 0;
  function add(e:FeedEvent) {
    if(!e.league || !e.eventId || !watched.has(watchId(e.league,e.eventId)))return;
    const key=JSON.stringify([e.league,e.eventId,e.trigger||e.kind,time(e),e.detail]);
    if(!seen.has(key)){entries.push(e);seen.add(key);}
  }
  feed.forEach(add);
  if(slate && !slate.demoFixtures) for(const group of Object.values(slate.leagues)) {
    const games=group.games.filter(g=>!g.sample && !g.scheduleOnly && !g.scheduleChanged && Date.parse(g.kickoff)>now);
    const enabled=slate.recommendationsEnabled===true && slate.marketUpdates==='scheduled' &&
      group.marketSnapshotStatus==='saved' && group.coverage.marketSnapshotStatus==='saved';
    for(const {game,summary,captured} of rankedPicks(games,enabled,now)) {
      add({kind:'published_pick',league:game.league,eventId:game.eventId,home:game.home,away:game.away,
        generatedAt:new Date(captured).toISOString(),detail:summary.title+' · '+summary.price});
    }
    for(const game of games) {
      const report=game.brief?.web;
      if(report && hasWebReport(game) && Date.parse(report.observedAt)<=now) {
        add({kind:'research_report',league:game.league,eventId:game.eventId,home:game.home,away:game.away,
          generatedAt:report.observedAt,detail:report.detail});
      }
    }
  }
  return entries.sort((a,b)=>time(b)-time(a));
}
