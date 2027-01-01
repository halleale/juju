import type { Game, FeedEvent } from './types';
import { formatKickoff, formatLine, formatOdds } from './format';

export function researchTiming(game: Game, now = Date.now()): string | null {
  const minutes = game.researchWindowMinutes;
  const tip = Date.parse(game.kickoff);
  if (game.researchGap && !game.sample && !game.scheduleOnly && !game.scheduleChanged &&
      tip > now) {
    if (game.researchGap === 'line_changed') return 'The spread moved since the last report. Check the updated line.';
    if (game.researchGap === 'sources') return 'The report lacked usable sources, so we withheld it.';
  }
  if ((minutes !== 110 && minutes !== 165) || game.sample || game.scheduleOnly || game.scheduleChanged ||
      game.brief?.web || (game.marketUpdates && game.marketUpdates !== 'scheduled') ||
      (game.webResearch && game.webResearch.reason !== 'not_researched') ||
      !Number.isFinite(tip) || tip <= now) return null;
  const opens = tip - minutes * 60000;
  if (now < opens) return 'Web research window opens ' + formatKickoff(new Date(opens).toISOString());
  if (tip - now < 10 * 60000) return 'Research window closed without a verified report.';
  return 'Research window open · No verified report yet';
}

export const WATCH_KEY = 'juju.watchlist.v1';
export const watchId = (league: string, eventId: string) => `${league}:${eventId}`;
export function parseWatchlist(raw: string | null): string[] {
  try { const value: unknown = JSON.parse(raw || '[]'); return Array.isArray(value) ? [...new Set(value.filter((x): x is string => typeof x === 'string'))] : []; } catch { return []; }
}
export function relativeAge(timestamp?: string | null, now = Date.now()): string {
  const at = Date.parse(timestamp || '');
  if (!Number.isFinite(at) || at > now) return 'Time unavailable';
  const minutes = Math.floor((now - at) / 60000);
  if (minutes < 1) return 'Just now';
  if (minutes < 60) return `${minutes}m ago`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)}h ago`;
  return `${Math.floor(minutes / 1440)}d ago`;
}
export function formRecord(game:Game, side:'home'|'away') {
  const row = game.archiveForm?.[side];
  if (game.sample || game.scheduleOnly || game.scheduleChanged || !row || !Number.isInteger(row.wins) ||
      row.wins<0 || row.wins>5 || !(Date.parse(row.through)<Date.parse(game.kickoff))) return null;
  return row.wins+'–'+(5-row.wins);
}

export function seasonSummary(game: Game): string | null {
  const pair = game.seasonComparison;
  if (!pair || game.sample || game.scheduleOnly || game.scheduleChanged ||
      !sourceLink(pair.sourceUrl) || !(Date.parse(pair.observedAt) < Date.parse(game.kickoff))) return null;
  for (const team of [pair.away, pair.home]) {
    if (!team || !Number.isFinite(team.adjustedNet) || !Number.isFinite(team.pace) ||
        !Number.isInteger(team.games) || team.games < 3 || !(Date.parse(team.through)<Date.parse(pair.observedAt))) return null;
  }
  const delta = pair.away.adjustedNet - pair.home.adjustedNet;
  if (delta === 0) return 'Both teams have the same adjusted scoring margin this season.';
  const leader = delta > 0 ? game.away : game.home;
  return leader+' lead by '+Math.abs(delta).toFixed(1)+' points per 100 possessions in opponent-adjusted season margin.';
}

export function hasResearch(game: Game): boolean {
  return !game.scheduleOnly && (!!seasonSummary(game) || !!game.archiveForm || !!game.brief?.web || !!game.brief?.move ||
    game.researchStatus === 'sourced' || game.researchStatus === 'partial');
}

export function gameSignal(game: Game): { label: string; tone: 'neutral' | 'info' | 'warning'; priority: number } {
  if (game.scheduleOnly && !game.sample) return {label:'Schedule only',tone:'neutral',priority:0};
  if (game.sample) return { label: 'Sample', tone: 'neutral', priority: 0 };
  if (game.webResearch?.state==='stale' && !game.brief?.move) return {label:'Earlier report',tone:'warning',priority:0};
  if (hasWebReport(game)) return { label: 'AI research', tone: 'info', priority: 3 };
  if (game.brief?.move) return { label: game.brief.move.kind === 'price' ? 'Saved price change' : 'Saved spread change', tone: 'info', priority: 2 };
  if (game.nextCheck && game.nextCheck.status !== 'resolved' && game.nextCheck.status !== 'closed') return { label: 'Follow-up pending', tone: 'warning', priority: 3 };
  if (game.latestReeval?.diff?.flipped) return { label: 'Research changed', tone: 'info', priority: 4 };
  const market = game.currentMarket?.state === 'observed' ? game.currentMarket : game.marketAnalysis;
  if (market?.state === 'observed' && Math.abs(market.consensus?.lineMove ?? 0) > 0) return { label: 'Saved line movement', tone: 'info', priority: 2 };
  if (seasonSummary(game)) return {label:'Season comparison',tone:'neutral',priority:0};
  if (game.archiveForm) return {label:'Team results',tone:'neutral',priority:0};
  return { label: game.researchStatus === 'sourced' ? 'Research available' : game.researchStatus === 'partial' ? 'Partial research' : 'Market data only', tone: 'neutral', priority: 0 };
}
export function relevantGames(games: Game[], now: string): Game[] {
  const at = Date.parse(now);
  return games.filter(g => !g.sample && Date.parse(g.kickoff) > at && gameSignal(g).priority > 0)
    .sort((a,b) => gameSignal(b).priority - gameSignal(a).priority || Date.parse(a.kickoff) - Date.parse(b.kickoff));
}
export function feedLabel(event: FeedEvent): string {
  const value = event.kind.replaceAll('_', ' ');
  return value.charAt(0).toUpperCase() + value.slice(1);
}
export function bookLabel(book?: string): string {
  const names: Record<string,string> = { draftkings: 'DraftKings', fanduel: 'FanDuel', betmgm: 'BetMGM', caesars: 'Caesars', pinnacle: 'Pinnacle', betonlineag: 'BetOnline', espnbet: 'ESPN BET', fanatics: 'Fanatics', pointsbetus: 'PointsBet' };
  return book ? names[book] || book.replaceAll('_', ' ') : 'No saved book';
}


/** Presentation only. Neither saved offers nor unpublished/shadow model output is a pick. */
export type PickSummary = { title: string; detail: string; price?: string; captured?: number; status: 'pending' | 'unpublished' | 'pass' | 'play' | 'lean' };
export function forecastExplanation(game:Game, now=Date.now()): string | null {
  const status=game.forecastStatus;
  const tip=Date.parse(game.kickoff);
  if (!status || game.sample || game.scheduleOnly || game.scheduleChanged || game.publishPicks || !(tip>now)) return null;
  if (status.state==='recorded') {
    const at=Date.parse(status.recordedAt);
    return at<=now ? 'Private forecast saved '+formatKickoff(status.recordedAt)+'. Accuracy testing is still underway.' : null;
  }
  if (status.state==='skipped') return 'Forecast skipped. '+status.reason;
  if (status.state!=='waiting') return null;
  const open=Date.parse(status.opensAt),close=Date.parse(status.closesAt);
  if (!(open<close && close<tip)) return null;
  if (now>close) return 'The forecast window closed. Refresh to check for a saved evaluation.';
  if (game.marketUpdates!=='scheduled') return 'Forecast timing is unconfirmed while odds updates are unavailable.';
  if (now>=open) return 'Private forecast window open until '+formatKickoff(status.closesAt)+'. A current spread is required.';
  return 'Private forecast window opens '+formatKickoff(status.opensAt)+'. Picks remain unpublished during accuracy testing.';
}

// Market history is one-sided. Never infer an opposite price from a spread.
export function latestBookQuote(game:Game, book:string|undefined, now=Date.now()) {
  if(!book || game.sample || game.scheduleChanged || game.scheduleOnly) return;
  const market=game.currentMarket;
  const history=market?.state==='observed' ? market.books?.[book]?.latestSaved : undefined;
  const move=game.brief?.move;
  // Compact cards receive the verified movement without full book history.
  const candidates=[
    {selection:market?.selection,line:history?.line,odds:history?.odds,capturedAt:history?.observedAt},
    ...(move?.observed?.bookKey===book ? [move.observed] : []),
  ];
  return candidates.flatMap(({selection,line,odds,capturedAt})=>{
    const time=Date.parse(capturedAt || '');
    if(!selection || ![game.home,game.away].includes(selection) || !capturedAt || !(time<=now) ||
       typeof line!=='number' || line%0.5!==0 || typeof odds!=='number' || !Number.isInteger(odds) || Math.abs(odds)<100) return [];
    return [{selection,bookKey:book,line,odds,capturedAt,time}];
  }).sort((a,b)=>b.time-a.time)[0];
}

export const quoteLifetime=300_000;

export function pickSummary(game: Game, enabled = true, now = Date.now()): PickSummary {
  if (game.sample) return {title:'Sample only',detail:'Illustrative data, not a published pick.',status:'unpublished'};
  if (game.scheduleOnly) return {title:'Not evaluated',detail:'No verified market quote is available.',status:'pending'};
  const pick = game.pick;
  const unpublished: PickSummary = {title:'No published pick',detail:'A validated recommendation is not available. Saved odds are market information, not a pick.',status:'unpublished'};
  if (!enabled || !game.eventId || !Number.isFinite(now) || game.scheduleChanged ||
      (game.marketUpdates && game.marketUpdates!=='scheduled') || game.publishPicks !== true || game.recommendationsEnabled !== true || pick?.modelValidated !== true ||
      pick.recommendationsEnabled !== true || !Number.isFinite(Date.parse(game.kickoff)) || Date.parse(game.kickoff) <= now) return unpublished;
  if (pick.tier === 'PASS') return {title:'Pass · no bet',detail:pick.why || 'The evaluated matchup did not qualify.',status:'pass'};
  // The current contract is spread-only. Fail closed for an unknown market or incomplete quote.
  if ((pick.tier !== 'PLAY' && pick.tier !== 'LEAN') || pick.market !== 'Spread' ||
      (pick.selection !== game.home && pick.selection !== game.away) || typeof pick.line !== 'number' || !Number.isFinite(pick.line) ||
      typeof pick.odds !== 'number' || !Number.isFinite(pick.odds) || Math.abs(pick.odds) < 100 ||
      typeof pick.bookKey !== 'string' || !pick.bookKey.trim()) return unpublished;
  const probability=pick.coverProbability;
  if(typeof probability!=='number' || !(probability>=0 && probability<=1) ||
     !pick.why?.trim() || !pick.countercase?.trim() || !Number.isInteger(pick.odds) || pick.line%0.5!==0) return unpublished;
  const matches=(game.offers||[]).filter(q=>q.selection===pick.selection && q.bookKey===pick.bookKey);
  const captured=Date.parse(matches[0]?.capturedAt||'');
  const latest=latestBookQuote(game,pick.bookKey,now);
  if(matches.length!==1 || matches[0].line!==pick.line || matches[0].odds!==pick.odds ||
     !(captured<=now && now-captured<=quoteLifetime) ||
     (latest && latest.time>=captured && (latest.selection===pick.selection
       ? latest.line!==pick.line || latest.odds!==pick.odds
       : latest.line!==-pick.line || latest.time>captured))) {
    return {...unpublished,detail:'Waiting for a recent matching line and price.'};
  }
  return {
    captured,
    title: `${pick.selection} ${formatLine(pick.line)}`,
    price: `${pick.tier === 'PLAY' ? 'Pick' : 'Lean'} · Spread · ${formatOdds(pick.odds)} · ${bookLabel(pick.bookKey)}`,
    detail: pick.why || 'Saved recommendation. Verify the current line and price before relying on it.',
    status: pick.tier === 'PLAY' ? 'play' : 'lean',
  };
}


/** Curate saved research, never infer a recommendation from a quote or a missing report. */
export function discoverResearch(games: Game[], watched: string[], now: number, day: string, limit = 12): Game[] {
  if (!Number.isFinite(now)) return [];
  const date = new Intl.DateTimeFormat('en-CA', {timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit'});
  const dayAt = (at:number) => {const p=date.formatToParts(at);return ['year','month','day'].map(k=>p.find(part=>part.type===k)?.value).join('-');};
  const score = (g: Game) => g.brief?.move && hasWebReport(g) ? 5 : g.brief?.move ? 4 : hasWebReport(g) ? 3 : g.researchStatus === 'sourced' ? 2 : g.researchStatus === 'partial' || g.archiveForm || seasonSummary(g) ? 1 : 0;
  const unique = new Map<string,Game>();
  for (const g of games) {
    const start = Date.parse(g.kickoff);
    if (g.sample || g.scheduleOnly || !score(g) || !Number.isFinite(start) || start <= now || dayAt(start) !== day) continue;
    const key = watchId(g.league,g.eventId);
    const prior = unique.get(key);
    if (!prior || score(g)>score(prior) || (score(g)===score(prior) && Date.parse(g.savedAt)>Date.parse(prior.savedAt))) unique.set(key,g);
  }
  return [...unique.values()].sort((a,b) =>
    Number(watched.includes(watchId(b.league,b.eventId)))-Number(watched.includes(watchId(a.league,a.eventId))) ||
    score(b)-score(a) || Date.parse(a.kickoff)-Date.parse(b.kickoff) || a.eventId.localeCompare(b.eventId)
  ).slice(0,limit);
}

export type ComparisonMetric = { label:string; away:number; home:number; decimals:number; suffix?:string; sourceUrl:string; observedAt:string };
const finite = (v:unknown): v is number => typeof v==='number' && Number.isFinite(v);
const record = (v:unknown): Record<string,unknown> => v && typeof v==='object' && !Array.isArray(v) ? v as Record<string,unknown> : {};
/** Only compare explicitly sourced, paired values from the same stored factor. */
export function matchupComparisons(game:Game, now=Date.now()):ComparisonMetric[] {
  if(game.sample || game.scheduleOnly || !Number.isFinite(Date.parse(game.kickoff))) return [];
  const metrics:ComparisonMetric[]=[];
  for(const f of game.matchupDepth?.factors || []) {
    const observed=Date.parse(f.observedAt || '');
    if(f.status!=='verified' || !f.sourceUrl?.startsWith('https://') || !Number.isFinite(observed) || observed>now || observed>=Date.parse(game.kickoff)) continue;
    const v=record(f.values), home=record(v.home), away=record(v.away);
    const add=(label:string,a:unknown,h:unknown,decimals=1,suffix?:string,multiplier=1)=>{
      if(finite(a)&&finite(h)) metrics.push({label,away:a*multiplier,home:h*multiplier,decimals,suffix,sourceUrl:f.sourceUrl!,observedAt:f.observedAt!});
    };
    if(game.league==='nfl' && f.id==='nfl_matchup_efficiency'){
      add('Adjusted passing EPA / dropback',away.passOff,home.passOff,3);
      add('Adjusted passing EPA allowed',away.passAllowed,home.passAllowed,3);
      add('Sack rate taken',away.sackTakenRate,home.sackTakenRate,1,'%',100);
      add('Sack rate made',away.sackMadeRate,home.sackMadeRate,1,'%',100);
      add('Games in sample',away.games,home.games,0);
    }
    if(game.league==='nba' && f.id==='nba_pace_net'){
      add('Pace',away.pace,home.pace);
      add('Net rating',away.netRating,home.netRating);
    }
    if(game.league==='ncaab' && f.id==='ncaab_efficiency')add('Adjusted efficiency margin',v.away,v.home);
    if(game.league==='ncaab' && f.id==='ncaab_tempo')add('Adjusted tempo',v.away,v.home);
  }
  return metrics;
}

/** Require an explicit, current, exact quote and publication approval at both levels. */
export function rankedPicks(games: Game[], enabled:boolean, now:number) {
  if (!enabled || !Number.isFinite(now)) return [];
  const counts = new Map<string,number>();
  for (const g of games) {
    const id=watchId(g.league,g.eventId);
    counts.set(id,(counts.get(id)||0)+1);
  }
  return games.flatMap(game=>{
    const pick=game.pick;
    if (!pick || !game.eventId || game.scheduleChanged || counts.get(watchId(game.league,game.eventId))!==1) return [];
    const summary=pickSummary(game,enabled,now);
    if (summary.status!=='play' && summary.status!=='lean') return [];
    return [{game,summary,confidence:pick.coverProbability!,captured:summary.captured!,risk:pick.countercase!}];
  }).sort((a,b)=>Number(b.summary.status==='play')-Number(a.summary.status==='play') ||
    b.confidence-a.confidence || Date.parse(a.game.kickoff)-Date.parse(b.game.kickoff));
}

export function sourceLink(value?:string):value is string {
  if (!value) return false;
  try {
    const url=new URL(value);
    return url.protocol==='https:' && !url.username && !url.password;
  } catch { return false; }
}

// A market observation or recent team form alone is not a web report.
export function hasWebReport(game: Game): boolean {
  return !game.scheduleOnly && !game.scheduleChanged && !game.sample &&
    !game.researchGap && !!game.brief?.web?.detail?.trim() && sourceLink(game.brief.web.sourceUrl) &&
    (!game.webResearch || game.webResearch.state==='live');
}

// Input is the selected sport's upcoming Eastern-day slate. Each matchup gets one slot.
export function todaySections(games:Game[], watched:string[], now:number, day:string, enabled:boolean, ranked=rankedPicks(games,enabled,now)) {
  const key = (g:Game)=>watchId(g.league,g.eventId);
  const upcoming=games.filter(g=>!g.sample && !g.scheduleChanged && Date.parse(g.kickoff)>now)
    .sort((a,b)=>Date.parse(a.kickoff)-Date.parse(b.kickoff));
  const research=discoverResearch(upcoming,watched,now,day,upcoming.length);
  const following=new Set(watched);
  const used=new Set<string>();
  const sections:{title:string; games:Game[]; published:boolean}[]=[];
  function add(title:string, candidates:Game[], limit:number, published=false) {
    const selected:Game[]=[];
    for (const game of candidates) {
      if(used.has(key(game))) continue;
      selected.push(game);
      used.add(key(game));
      if(selected.length===limit) break;
    }
    if(selected.length) sections.push({title,games:selected,published});
  }
  add('Picks and leans',ranked.map(p=>p.game),3,true);
  // Overflow belongs on the full Picks board, never in a research-only card.
  for(const {game} of ranked) used.add(key(game));
  add('Following',[...research,...upcoming].filter(g=>following.has(key(g))),4);
  add('Latest reports',research.filter(hasWebReport).sort((a,b)=>
    Date.parse(b.brief!.web!.observedAt)-Date.parse(a.brief!.web!.observedAt)),4);
  add('Line changes',research.filter(g=>g.brief?.move),4);
  add('Matchup research',research,4);
  if(!sections.length) add('Up next',upcoming,4);
  return sections;
}
