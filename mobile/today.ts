import type {groupMatchups} from './liveSlate';

type Finding = Pick<ReturnType<typeof groupMatchups>[number], 'id'|'offer'|'move'|'holdout'>;

// Only roll up evidence already matched to fresh exact quotes by groupMatchups.
export function todayBrief<T extends Finding>(games: readonly T[], selectedBooks: number, available: boolean) {
  if (!selectedBooks) return {title:'Choose your sportsbooks',description:'Open Filters to choose the books Juju checks.',featured:[]};
  if (!available) return {title:'No saved scan yet',description:'Juju can’t assess this market without a saved scan.',featured:[]};
  const current=games.filter(g=>g.offer);
  if (!current.length) return {title:'No verified current prices',description:'There isn’t a fresh quote from your books to assess.',featured:[]};
  const relevant=current.filter(g=>g.move||g.holdout);
  const priority=(g:T)=>g.move?.keyNumber?0:g.move?.kind==='spread'?1:g.holdout?2:3;
  const featured=relevant.sort((a,b)=>priority(a)-priority(b)).slice(0,3);
  if (!featured.length) return {title:'No material moves',description:'Nothing materially changed in the latest scan from your books. No pick.',featured};
  return {title:'Moves to review',description:'Juju found market changes, not a verified betting edge.',featured};
}
