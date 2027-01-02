import { useState } from 'react';
import { formatKickoff, formatLine, formatOdds, leagueShort } from './format';
import { bookLabel } from './ux';
import type { ForecastHistory } from './types';

const outcomes = {cover:'Covered',loss:'Did not cover',push:'Push',pending:'Awaiting final',unverified:'Grade unverified'};
const pct = (value:number) => (value*100).toFixed(1)+'%';

export function ForecastRecord({history}:{history:ForecastHistory}) {
  const leagues=Object.keys(history);
  const [selected,setSelected]=useState('');
  const league=history[selected] ? selected : leagues.sort((a,b)=>history[b].total-history[a].total)[0];
  const group=history[league];
  if (!group) return null;
  const {lean,pass}=group.counts;
  const trial=group.possessionTrial;
  const consensus=group.consensusTrial;
  const replay=group.possessionReplay;
  const coverage=group.signalCoverage;
  const passes=Object.values(pass).reduce((a,b)=>a+b,0);
  const skips=Object.entries(group.skipped).sort((a,b)=>b[1]-a[1]);
  return <section className="panel forecast-record" aria-label="Owner forecast history">
    <p className="eyebrow">Owner only · Last 28 days</p>
    <h3>Experimental spreads</h3>
    <div className="forecast-leagues" role="group" aria-label="Forecast league">
      {['nba','ncaab','nfl'].filter(key=>history[key]).map(key=>
        <button className="chip" type="button" key={key} aria-pressed={league===key}
          onClick={()=>setSelected(key)}>{leagueShort(key)}</button>)}
    </div>
    <h4>Saved leans</h4>
    <div className="record-counts">
      {(['cover','loss','push','pending'] as const).map(key=><div key={key}>
        <strong>{lean[key]||0}</strong><span>{{cover:'Covered',loss:'Missed',push:'Pushed',pending:'Pending'}[key]}</span>
      </div>)}
    </div>
    <p className="meta">{passes} {passes===1?'pass':'passes'} excluded from the lean record. Counts include all tested model versions.</p>
    {!!(lean.unverified || group.excluded) && <p className="warn">{(lean.unverified||0)+group.excluded} unverified leans or forecasts excluded.</p>}
    {group.comparison?.all && <details key={league+'-scores'}>
      <summary>How did leans compare with the market?</summary>
      <p>Lower Brier scores mean more accurate probabilities. Both forecasts use the same side and line, with the bookmaker margin removed from the market estimate.</p>
      {(['all','underdog','favorite','even'] as const).map(side=>{
        const score=group.comparison?.[side];
        if (!score) return null;
        return <p key={side}><strong>{{all:'All leans',underdog:'Underdogs',favorite:'Favorites',even:'Pick’em'}[side]}</strong>
          {' · '}{score.covers} of {score.games} covered<br/>
          Juju {score.modelBrier.toFixed(4)} · Market {score.marketBrier.toFixed(4)}</p>;
      })}
      <p className="meta">Only verified wins and losses count. Small samples can be misleading.</p>
    </details>}
    {consensus?.brier && consensus.games>0 &&
      <details key={league+'-consensus'}>
        <summary>Market consensus test · {consensus.games} graded</summary>
        <p>Only forecasts saved before tipoff, including passes. Lower Brier scores are better.</p>
        <p>Test {consensus.brier.trial.toFixed(4)} · Market {consensus.brier.market.toFixed(4)} · Current {consensus.brier.current.toFixed(4)} · 25% blend {consensus.brier.quarter.toFixed(4)}</p>
        <p>The test moved away from market odds in {consensus.moved} of {consensus.games} games across {consensus.slateDays} game days. It requires agreement between the margin and pace models.</p>
        <p>A short turnaround or a confirmed starter absence reduced the adjustment in {consensus.reduced} games. This test cannot publish picks.</p>
      </details>}
    {trial && trial.games>0 && trial.currentBrier!=null && trial.trialBrier!=null && trial.marketBrier!=null &&
      <details key={league+'-trial'}>
        <summary>Possession-based forecast test</summary>
        <p>Same {trial.games} graded {trial.games===1?'game':'games'} across all three forecasts, including passes. Lower scores are better.</p>
        <p>Test {trial.trialBrier.toFixed(4)} · Current {trial.currentBrier.toFixed(4)} · Market {trial.marketBrier.toFixed(4)}</p>
        <p className="meta">The test uses team efficiency and pace. It does not affect picks.</p>
      </details>}
    {replay?.retrospective && replay.games>0 && replay.currentBrier!=null && replay.trialBrier!=null && replay.marketBrier!=null &&
      <details key={league+'-replay'}>
        <summary>Historical replay · {replay.games} {replay.games===1?'game':'games'}</summary>
        <p>We applied the pace and efficiency formula after the games using only information saved before tipoff. Games with a saved trial are excluded.</p>
        <p>Replay {replay.trialBrier.toFixed(4)} · Original {replay.currentBrier.toFixed(4)} · Market {replay.marketBrier.toFixed(4)}</p>
        <p className="meta">Lower Brier scores are better. This includes passes and excludes pushes. Replay results stay separate from pregame forecasts.</p>
      </details>}
    {coverage?.packets != null && coverage.packets>0 &&
      <details key={league+'-coverage'}>
        <summary>Pregame data coverage · {coverage.packets} {coverage.packets===1?'game':'games'}</summary>
        <p className="meta">Games with verified pregame records, including ungraded games. Missing reports leave player status unknown.</p>
        {league==='nfl' ? <>
          <p>Quarterback flags · {coverage.quarterbackFlags} games, including {coverage.quarterbacksOut} with a QB listed out.</p>
          <p>Same quarterback with a changed injury designation · {coverage.quarterbackChanges ?? 0} games</p>
          <p>Outdoor wind and passing data · {coverage.windMatchups} games</p>
          <p className="meta">A flagged quarterback may be a backup.</p>
        </> : <p>Both teams have pace and adjusted efficiency · {coverage.paceAndEfficiency} games</p>}
        {league==='nba' && <>
          <p>Of {coverage.absences} games with players listed out, {coverage.matchedAbsences} had both teams listed and recent minutes for every absence.</p>
          <p>Single-absence rotation comparisons · {coverage.rotationComparisons} games</p>
          <p className="meta">Compares teammate minutes in games a player played and missed over the last five. This does not predict the replacement lineup.</p>
        </>}
      </details>}
    {skips.length>0 && <details key={league}>
      <summary>Skipped games · {skips.reduce((sum,[,n])=>sum+n,0)}</summary>
      {skips.map(([reason,n])=><p key={reason}>{n} · {reason}</p>)}
    </details>}
    {group.total>group.recent.length && <p className="meta">Showing the latest {group.recent.length} of {group.total} forecasts.</p>}
    {!group.recent.length && <p>No verified spreads to review yet for this league.</p>}
    {group.recent.map(r=><details key={[league,r.kickoff,r.home,r.away].join('|')}>
      <summary>
        <span>{r.verdict==='lean'?'Lean':'Pass'} · {r.selection} {formatLine(r.line)} ({formatOdds(r.odds)})</span>
        <small>{formatKickoff(r.kickoff)} · {r.verdict==='pass'?'Test side · ':''}{outcomes[r.outcome]}</small>
      </summary>
      <p>{r.away} {r.awayScore} at {r.home} {r.homeScore}</p>
      <p>{bookLabel(r.bookKey)} · Saved {formatKickoff(r.capturedAt)}</p>
      <p>Model cover {pct(r.cover)} · Market {pct(r.market)} after removing the bookmaker margin</p>
      {r.push>0 && <p>Both rates exclude pushes. Estimated push chance {pct(r.push)}.</p>}
      <small>{r.modelVersion}</small>
    </details>)}
  </section>;
}
