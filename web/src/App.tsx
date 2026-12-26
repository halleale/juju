import { createContext, FormEvent, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { Link, NavLink, Route, Routes, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  askJuju, authStatus, loadBankroll, loadFeed, loadGame, loadLearning, loadPerformance, loadSlate, login,
  promoteChallenger, rollbackChampion, saveBankroll, loadChat, clearChat, requestEmailCode, exchangeEmailLink, logout,
} from './api';
import {
  coverageCaption, formatClv, formatKickoff, formatLine, formatOdds, formatOffer,
  leagueShort, leagueTitle, thesisHeadline,
} from './format';
import { teamLogo } from './teamLogos';
import { usePushAlerts } from './push';
import { bookLabel, feedLabel, gameSignal, parseWatchlist, relativeAge, relevantGames, watchId, WATCH_KEY } from './ux';
import type {
  AskResponse, BankrollResponse, FeedResponse, Game, League, LearningResponse, MarketAnalysis, PerformanceResponse, SlateResponse,
} from './types';

const LEAGUES: (League | 'all')[] = ['all', 'nfl', 'nba', 'ncaab'];
const NAV = [
  { to: '/', label: 'Today', glyph: 'home', end: true },
  { to: '/feed', label: 'Updates', glyph: 'bell', end: false },
  { to: '/ask', label: 'Ask', glyph: 'chat', end: false },
  { to: '/performance', label: 'Results', glyph: 'chart', end: false },
];

const PushContext = createContext<ReturnType<typeof usePushAlerts>|null>(null);
const WatchContext = createContext<{ ids: string[]; toggle: (id: string) => void }>({ids: [], toggle: () => {}});
function Icon({name, filled = false}: {name: string; filled?: boolean}) {
  const paths: Record<string, string> = {
    home: 'M3 10 12 3l9 7v10h-6v-6H9v6H3z',
    bell: 'M18 8a6 6 0 0 0-12 0c0 5-3 6-3 8h18c0-2-3-3-3-8M10 20h4',
    chat: 'M21 11a9 9 0 0 1-9 9H4l2-4a9 9 0 1 1 15-5Z',
    chart: 'M3 3v18h18M8 15v-4m5 4V6m5 9V9',
    bookmark: 'M6 3h12v18l-6-4-6 4z',
    settings: 'M4 7h16M4 12h16M4 17h16M8 5v4m8 1v4m-6 1v4',
    refresh: 'M20 8a8 8 0 1 0 0 8M20 3v5h-5',
    activity: 'M2 12h5l3-7 4 14 3-7h5',
  };
  return <svg className="ui-icon" viewBox="0 0 24 24" aria-hidden="true" fill={filled ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name] || paths.activity}/></svg>;
}
function WatchButton({league,eventId}: {league: string; eventId: string}) {
  const {ids,toggle} = useContext(WatchContext);
  const id = watchId(league,eventId);
  const saved = ids.includes(id);
  return <button className={'watch-button '+(saved?'saved':'')} aria-label={saved?'Remove matchup from watchlist':'Add matchup to watchlist'} aria-pressed={saved} title={saved?'Remove from watchlist':'Watch matchup'} onClick={() => toggle(id)}><Icon name="bookmark" filled={saved}/></button>;
}
function Skeleton({count=3}: {count?:number}) {
  return <div className="cards" role="status" aria-label="Loading research">{Array.from({length:count},(_,i)=><div className="skeleton-card" key={i}><span/><span/><span/></div>)}</div>;
}
export default function App() {
  const [ids,setIds] = useState<string[]>(() => {try {return parseWatchlist(localStorage.getItem(WATCH_KEY));} catch {return [];}});
  useEffect(()=>{try {localStorage.setItem(WATCH_KEY,JSON.stringify(ids));} catch {/* private storage unavailable */}},[ids]);
  const toggle = (id:string) => setIds(prev=>prev.includes(id)?prev.filter(x=>x!==id):[...prev,id].slice(-100));
  const push = usePushAlerts(ids);
  return (<PushContext.Provider value={push}><WatchContext.Provider value={{ids,toggle}}>
    <div className="shell">
      <header className="topbar">
        <div>
          <h1 className="brand">juju<span>.</span></h1>
          <p className="kicker">Independent sports research</p>
        </div>
        <div className="header-actions"><LoginBox /><Link to="/settings" className="icon-button" aria-label="Settings and diagnostics"><Icon name="settings"/></Link></div>
      </header>
      <nav className="desktop-nav" aria-label="Primary">
        {NAV.map((item) => (
          <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => (isActive ? 'active' : '')}>
            {item.label === 'Today' ? "Today's slate" : item.label === 'Updates' ? 'Updates' : item.label === 'Ask' ? 'Ask Juju' : 'Track record'}
          </NavLink>
        ))}
      </nav>
      <Routes>
        <Route path="/" element={<SlatePage />} />
        <Route path="/games/:league/:eventId" element={<GamePage />} />
        <Route path="/feed" element={<FeedPage />} />
        <Route path="/ask" element={<AskPage />} />
        <Route path="/performance" element={<LearningPage />} />
        <Route path="/settings" element={<LearningPage diagnostics />} />
      </Routes>
      <nav className="bottom-nav" aria-label="Primary">
        {NAV.map((item) => (
          <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => (isActive ? 'active' : '')}>
            <Icon name={item.glyph}/>
            {item.label}
          </NavLink>
        ))}
      </nav>
    </div></WatchContext.Provider></PushContext.Provider>
  );
}

function LoginBox() {
  const [enabled, setEnabled] = useState(false);
  const [hosted, setHosted] = useState(false);
  const [emailEnabled, setEmailEnabled] = useState(false);
  const [emailRequired, setEmailRequired] = useState(false);
  const [email, setEmail] = useState('');
  const [linkSent, setLinkSent] = useState(false);
  const linkHandled = useRef(false);
  const [busy, setBusy] = useState(() => {
    const fragment = new URLSearchParams(window.location.hash.slice(1));
    return Boolean(fragment.get('access_token') && fragment.get('type') === 'magiclink');
  });
  const [viewer, setViewer] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [message, setMessage] = useState(() => {
    const fragment = new URLSearchParams(window.location.hash.slice(1));
    const token = fragment.get('access_token');
    return (token || fragment.has('error')) && !(token && fragment.get('type') === 'magiclink')
      ? 'This sign-in link has expired or is invalid. Request a new one.' : '';
  });
  useEffect(() => {
    if (!linkHandled.current) {
      linkHandled.current = true;
      const fragment = new URLSearchParams(window.location.hash.replace(/^#/, ''));
      const token = fragment.get('access_token');
      if (token || fragment.has('error')) {
        // Clear the credential and refresh token before any later navigation.
        window.history.replaceState(null, '', window.location.pathname + window.location.search);
        if (token && fragment.get('type') === 'magiclink') {
          exchangeEmailLink(token).then(() => window.location.replace('/')).catch(() => {
            setMessage('This sign-in link has expired or is invalid. Request a new one.');
            setBusy(false);
          });
        }
      }
    }
    authStatus().then((status) => {
      setEnabled(status.loginEnabled);
      setEmailEnabled(Boolean(status.emailLoginEnabled));
      setEmailRequired(Boolean(status.emailLoginRequired));
      setHosted(Boolean(status.hostedSignIn));
      setViewer(status.viewerName || '');
    }).catch(() => setEnabled(false));
  }, []);
  if (hosted) return <p className="session">{viewer ? `Signed in as ${viewer}` : 'Private session'}</p>;
  if (viewer) return <div className="session"><span>Signed in</span> <button type="button" onClick={async () => {
    try { await logout(); window.location.reload(); } catch { setMessage('Could not sign out. Try again.'); }
  }}>Sign out</button>{message && <p role="alert">{message}</p>}</div>;
  if (emailRequired && !emailEnabled) return <p role="alert" className="session">Email sign-in is temporarily unavailable.</p>;
  if (emailEnabled) return <form className="login" onSubmit={async (event) => {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    try {
      await requestEmailCode(email);
      setLinkSent(true);
      setMessage('Check your email for a one-time sign-in link.');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Sign-in failed. Try again.');
    } finally { setBusy(false); }
  }}>
    <input aria-label="Email" placeholder="Email address" type="email" autoComplete="email" required value={email}
      readOnly={linkSent} onChange={(e) => setEmail(e.target.value)} />
    {!linkSent && <button type="submit" disabled={busy}>{busy ? 'Please wait…' : 'Email me a sign-in link'}</button>}
    {linkSent && <button type="button" disabled={busy} onClick={() => { setLinkSent(false); setMessage(''); }}>Change email or resend</button>}
    {message && <p className="muted" role="status">{message}</p>}
  </form>;
  if (!enabled) return <p className="session">Local research session</p>;
  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    try {
      await login(username, password);
      setPassword('');
      window.location.reload();
    } catch {
      setMessage('Sign-in failed');
    }
  }
  return (
    <form className="login" onSubmit={onSubmit}>
      <input aria-label="Username" value={username} onChange={(e) => setUsername(e.target.value)} />
      <input aria-label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
      <button type="submit">Sign in</button>
      {message && <p className="muted">{message}</p>}
    </form>
  );
}

function coverageLabel(game: Pick<Game, 'researchStatus' | 'sample' | 'scheduleOnly'>) {
  if (game.sample) return 'Sample';
  if (game.scheduleOnly) return 'Scheduled';
  if (game.researchStatus === 'sourced') return 'Sourced context';
  if (game.researchStatus === 'partial') return 'Partial context';
  return 'Market only';
}

function VerdictBadge({ game }: { game: Game }) {
  const signal = gameSignal(game);
  return <span className={`badge signal-${signal.tone}`}>{signal.label}</span>;
}

function LeaguePill({ league }: { league?: string }) {
  return league ? <span className="pill league">{leagueShort(league)}</span> : null;
}

function Team({ name, league }: { name: string; league?: League }) {
  const initials = name.split(/\s+/).filter(Boolean).map(word => word[0]).join('').slice(0, 3).toUpperCase();
  const logo = teamLogo(league,name);
  const [failed,setFailed] = useState<string>('');
  return <span className="team-name"><span className={`team-mark ${logo&&failed!==logo.url?'team-logo':''}`} aria-hidden="true">{logo&&failed!==logo.url?<img src={logo.url} alt="" loading="lazy" referrerPolicy="no-referrer" onError={()=>setFailed(logo.url)}/>:initials}</span><span>{name}</span></span>;
}

function dateKey(value: string) {
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date(value));
  const get = (key: string) => parts.find(part => part.type === key)?.value || '';
  return `${get('year')}-${get('month')}-${get('day')}`;
}

function SlatePage() {
  const [params, setParams] = useSearchParams();
  const rawLeague = params.get('league');
  const league = LEAGUES.includes(rawLeague as League) && rawLeague !== 'all' ? rawLeague as League : undefined;
  const [data, setData] = useState<SlateResponse | null>(null);
  const [error, setError] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const onlyResearch = params.get('research') === '1';
  const showUpcoming = params.get('when') === 'upcoming';
  const watchOnly = params.get('watch') === '1';
  const {ids} = useContext(WatchContext);
  function setFilter(key: string, value?: string) {
    const next = new URLSearchParams(params);
    if(value) next.set(key,value); else next.delete(key);
    setParams(next);
  }
  const selectedDate = params.get('date');
  const [updates, setUpdates] = useState<FeedResponse | null>(null);
  const requestId = useRef(0);
  const requestActive = useRef(false);
  async function reload() {
    if (requestActive.current) return;
    requestActive.current = true;
    const id = ++requestId.current;
    setRefreshing(true);
    setError('');
    try {
      const slate = await loadSlate();
      if (id === requestId.current) setData(slate);
      loadFeed().then(feed => { if (id === requestId.current) setUpdates(feed); }).catch(() => {});
    } catch (err) {
      if (id === requestId.current) setError(err instanceof Error ? err.message : 'Could not load the slate.');
    } finally {
      requestActive.current = false;
      if (id === requestId.current) setRefreshing(false);
    }
  }
  useEffect(() => {
    // Schedule the initial read as well as periodic reads. StrictMode cleanup
    // cancels the first scheduled callback before it can duplicate the request.
    const initial = window.setTimeout(reload, 0);
    const timer = window.setInterval(reload, 60_000);
    return () => { window.clearTimeout(initial); window.clearInterval(timer); };
  }, []);
  const dateCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const group of Object.values(data?.leagues || {})) {
      if (league && group.league !== league) continue;
      const games = [...group.games, ...(group.upcoming || []).filter(g => !group.games.some(b => b.eventId === g.eventId))];
      for (const game of games) {
        const date = dateKey(game.kickoff);
        counts.set(date, (counts.get(date) || 0) + 1);
      }
    }
    return [...counts].sort(([a], [b]) => a.localeCompare(b));
  }, [data, league]);
  const activeDate = selectedDate && dateCounts.some(([date]) => date === selectedDate)
    ? selectedDate : (showUpcoming || watchOnly ? undefined : dateCounts.find(([date])=>date===dateKey(data?.generatedAt || new Date().toISOString()))?.[0] || dateCounts[0]?.[0]);
  const groups = useMemo(() => {
    if (!data) return [];
    return Object.values(data.leagues).filter(group => !league || league === group.league).map(group => {
      const visible = (g: {kickoff: string; eventId: string}) => (!activeDate || dateKey(g.kickoff)===activeDate) && (!watchOnly || ids.includes(watchId(group.league,g.eventId)));
      const games = group.games.filter(g => visible(g) && (!onlyResearch || !g.scheduleOnly)).sort((a,b)=>Date.parse(a.kickoff)-Date.parse(b.kickoff));
      const pending = (group.upcoming || []).filter(g => visible(g) && !group.games.some(b => b.eventId === g.eventId));
      return { ...group, games, pending };
    });
  }, [data, league, activeDate, onlyResearch, watchOnly, ids]);
  const notable = data ? relevantGames(groups.flatMap(group=>group.games), data.generatedAt).slice(0,3) : [];
  const totalGames = groups.reduce((sum,group)=>sum+group.games.length+(onlyResearch?0:group.pending.length),0);
  const recent = (updates?.events || []).filter(event => event.kind !== 'sample' && (!league || event.league === league)).slice(0, 2);
  return (
    <section>
      <div className="page-heading">
        <div><p className="eyebrow">{data ? formatKickoff(data.generatedAt).split(',').slice(0, 2).join(',') : 'Pregame research'}</p><h2 className="page-title">{watchOnly ? 'Watchlist' : showUpcoming ? 'Upcoming games' : 'Today’s research'}</h2></div>
        <button type="button" className="chip refresh-button" onClick={reload} disabled={refreshing}>{refreshing ? 'Refreshing…' : <><Icon name="refresh"/> Refresh</>}</button>
      </div>
      <div className="filters" aria-label="Filter by sport">
        {LEAGUES.map(item => <button key={item} className={`chip ${(!league && item === 'all') || league === item ? 'active' : ''}`} aria-pressed={(!league && item === 'all') || league === item} onClick={() => setFilter('league',item === 'all' ? undefined : item)}>{item === 'all' ? 'All sports' : leagueShort(item)}</button>)}
        <button className={`chip ${showUpcoming ? 'active' : ''}`} aria-pressed={showUpcoming} onClick={() => { const next=new URLSearchParams(params); next.delete('date'); if(showUpcoming) next.delete('when'); else next.set('when','upcoming'); setParams(next); }}>Upcoming</button>
        <button className={`chip ${onlyResearch ? 'active' : ''}`} aria-pressed={onlyResearch} onClick={() => setFilter('research',onlyResearch?undefined:'1')}>Research available</button>
        <button className={`chip ${watchOnly ? 'active' : ''}`} aria-pressed={watchOnly} onClick={()=>setFilter('watch',watchOnly?undefined:'1')}><Icon name="bookmark"/> Watchlist ({ids.length})</button>
      </div>
      {dateCounts.length > 0 && <div className="filters" aria-label="Game dates">
        {dateCounts.map(([date, count]) => <button key={date} className={`chip ${date === activeDate ? 'active' : ''}`} aria-pressed={date === activeDate} onClick={() => setFilter('date', date)}>
          {new Intl.DateTimeFormat('en-US', { weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC' }).format(new Date(`${date}T12:00:00Z`))} · {count}
        </button>)}
      </div>}
      {error && <p className="bad" role="alert">{error}</p>}
      {!data && !error && <Skeleton/>}
      {data && <>
        <div className={`notice ${data.demoFixtures ? 'warn' : ''}`}>{data.demoFixtures ? 'Offline sample data — not real games or offers.' : 'Research beta · No validated predictions or suggested stakes.'}</div>
        {!watchOnly && <section className="daily-brief">
          <div className="daily-head"><Icon name="activity"/><h3>Daily briefing</h3><time className="meta" title={formatKickoff(data.generatedAt)}>Saved {relativeAge(data.generatedAt)}</time></div>
          {notable.length ? <><p>Saved research highlights for upcoming games.</p><div className="brief-list">{notable.map(game=><Link key={game.decisionKey} to={`/games/${game.league}/${game.eventId}`}><span><strong>{game.away} at {game.home}</strong><small>{gameSignal(game).label}</small></span><span aria-hidden="true">→</span></Link>)}</div></> : <p>{data.demoFixtures?'Sample slate for exploring the interface.': 'No notable saved changes in this view. Coverage may be incomplete.'}</p>}
          <Link to="/feed" className="brief-link">View research updates →</Link>
        </section>}
        <div className="section-heading"><h3>{watchOnly?'Followed matchups':'Matchups'} <span className="count-label">{totalGames}</span></h3><span className="meta">Local time · slate date ET</span></div>
        {watchOnly && !totalGames && <p className="empty">No followed matchups in this view. Clear the sport or research filter, or bookmark games from the slate. Followed games are stored on this device.</p>}
        {groups.filter(group=>!watchOnly || group.games.length || (!onlyResearch&&group.pending.length)).map(group => <section className="league-block" key={group.league}>
          <div className="league-head"><h2>{group.title}</h2><p className="meta">{coverageCaption(group.coverage.marketSnapshotStatus, group.coverage.marketSnapshotAt)}</p></div>
          {group.scheduleCoverage && <p className="meta schedule-coverage">{group.scheduleCoverage.state === 'fresh' ? `Provider lists ${group.scheduleCoverage.listedUpcoming} upcoming games · official coverage unconfirmed` : 'Provider schedule ' + group.scheduleCoverage.state.replaceAll('_', ' ') + ' · coverage may be incomplete'}</p>}
          {!group.games.length && (onlyResearch || !group.pending.length) && <p className="empty">No {onlyResearch ? 'saved briefs' : 'known matchups'} for this date. Coverage may be incomplete.</p>}
          <div className="cards">{group.games.map(game => <GameCard key={game.decisionKey} game={game}/>)}
            {!onlyResearch && group.pending.map(game => <article className="game-card pending-card" key={game.eventId}><div className="card-top"><p className="eyebrow">{formatKickoff(game.kickoff)}</p><span className="badge pass">Pending research</span><WatchButton league={group.league} eventId={game.eventId}/></div><Team name={game.away} league={group.league}/><Team name={game.home} league={group.league}/><p className="muted">Schedule saved. No verified matchup briefing yet.</p></article>)}
          </div>
        </section>)}
        <div className="section-heading"><h3>Recent updates</h3><Link to="/feed">All updates →</Link></div>
        {recent.length ? <div className="updates-grid">{recent.map((event, index) => <article className="alert-card" key={`${event.eventId}-${event.savedAt}-${index}`}><p className="eyebrow">{feedLabel(event)}</p><strong>{event.away} at {event.home}</strong><p className="muted">{event.detail}</p>{event.eventId && event.league && <Link to={`/games/${event.league}/${event.eventId}`}>View research →</Link>}</article>)}</div> : <p className="muted">No new saved updates. Check coverage below; this does not mean nothing has changed.</p>}

      </>}
    </section>
  );
}

function GameCard({ game }: { game: Game }) {
  const location = useLocation();
  const book = game.featuredOffer?.bookKey;
  const offers = (game.offers || []).filter(o => o.bookKey === book);
  const summary = thesisHeadline([game.reasoning?.thesis, game.thesis?.bull]);
  return <article className="game-card">
    <div className="card-top"><VerdictBadge game={game}/><WatchButton league={game.league} eventId={game.eventId}/></div>
    <Link className="game-card-link" to={`/games/${game.league}/${game.eventId}`} state={{slateSearch:location.search}}>
    <p className="eyebrow">{leagueShort(game.league)} · {formatKickoff(game.kickoff)}</p>
    {[game.away, game.home].map(team => { const offer = offers.find(o => o.selection === team); return <div key={team} className="team-row"><Team name={team} league={game.league}/><span className="team-price">{formatLine(offer?.line)} <small>{formatOdds(offer?.odds)}</small></span></div>; })}
    <p className="meta saved-label" title={formatKickoff(game.featuredOffer?.capturedAt || game.savedAt)}>{game.scheduleOnly ? 'Schedule saved' : bookLabel(book)+' · Original quote'} · {relativeAge(game.featuredOffer?.capturedAt || game.savedAt)}</p>
    <p className="thesis-line">{game.scheduleOnly ? 'Odds and analysis not yet available.' : summary}</p>
    <span className="card-cta">View research <span>→</span></span>
  </Link></article>;
}

function MarketHistory({ market, team }: { market: MarketAnalysis; team: string }) {
  const all = Object.entries(market.books || {});
  const [selected, setSelected] = useState('');
  const book = all.find(([name]) => name === selected) || all[0];
  if (!book) return <p className="empty">No comparable saved book history.</p>;
  const [name, info] = book;
  const first = info.firstSaved;
  const points = [
    ...first && typeof first.line === 'number' && first.observedAt ? [{line: first.line, at: first.observedAt}] : [],
    ...(info.transitions || []).map(t => ({line: t.toLine, at: t.at})),
    ...info.latestSaved && typeof info.latestSaved.line === 'number' && info.latestSaved.observedAt ? [{line: info.latestSaved.line, at: info.latestSaved.observedAt}] : [],
  ].filter(point => Number.isFinite(Date.parse(point.at)) && Number.isFinite(point.line)).sort((a,b) => Date.parse(a.at) - Date.parse(b.at));
  const unique = points.filter((p,i) => i === 0 || p.at !== points[i-1].at || p.line !== points[i-1].line);
  const lo = Math.min(...unique.map(p => p.line)) - 0.5;
  const hi = Math.max(...unique.map(p => p.line)) + 0.5;
  const t0 = Date.parse(unique[0]?.at || '');
  const t1 = Date.parse(unique.at(-1)?.at || '');
  const xy = unique.map(p => ({x: 52 + 240 * (Date.parse(p.at) - t0) / Math.max(1, t1 - t0), y: 12 + 80 * (hi - p.line) / (hi - lo)}));
  return <div className="market-chart">
    <label>Sportsbook<select value={name} onChange={e => setSelected(e.target.value)}>{all.map(([key]) => <option key={key} value={key}>{bookLabel(key)}</option>)}</select></label>
    <p className="meta">{team} spread · recorded snapshots, not the true opener</p>
    {unique.length > 1 && t1 > t0 ? <><svg viewBox="0 0 310 110" role="img" aria-label={`${team} saved spread at ${name}: ${formatLine(unique[0].line)} to ${formatLine(unique.at(-1)?.line)}`}>
      {[hi, (lo+hi)/2, lo].map((value,i) => <g key={i}><line x1="52" x2="292" y1={12+i*40} y2={12+i*40} stroke="#344858"/><text x="45" y={16+i*40} textAnchor="end" fill="#bac9d5" fontSize="10">{formatLine(Number(value.toFixed(1)))}</text></g>)}
      <path d={xy.map((p,i) => i ? `H ${p.x} V ${p.y}` : `M ${p.x} ${p.y}`).join(' ')} stroke="#a3f6ca" strokeWidth="2" fill="none"/>
      {xy.map((p,i) => <circle key={i} cx={p.x} cy={p.y} r="2.5" fill="#a3f6ca"/>)}
    </svg><div className="chart-dates"><span>{formatKickoff(unique[0].at)}</span><span>{formatKickoff(unique.at(-1)!.at)}</span></div></> : <p className="empty">Only one saved observation — no movement chart yet.</p>}
  </div>;
}

function GamePage() {
  const { league, eventId } = useParams();
  return <GameDetail key={`${league}:${eventId}`} league={league} eventId={eventId}/>;
}

function GameDetail({league, eventId}: {league?: string; eventId?: string}) {
  const location = useLocation();
  const backTo = typeof location.state?.slateSearch === "string" && location.state.slateSearch.startsWith("?") ? "/"+location.state.slateSearch : `/?league=${league || "all"}`;
  const [game, setGame] = useState<Game | null>(null);
  const [error, setError] = useState('');
  const [tab, setTab] = useState<'overview' | 'market' | 'evidence'>('overview');
  const [askOpen, setAskOpen] = useState(false);
  useEffect(() => {
    let active = true;
    if (league && eventId) loadGame(league as League, eventId).then(data => { if (active) setGame(data); }).catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [league, eventId]);
  if (error) return <><Link className="back" to={backTo}>← Today’s slate</Link><p className="bad" role="alert">{error}</p></>;
  if (!game) return <Skeleton count={2}/>;
  if (game.scheduleOnly) return <article>
    <Link className="back" to={backTo}>← Upcoming games</Link>
    <section className="hero">
      <p className="eyebrow">{leagueTitle(game.league)} · {formatKickoff(game.kickoff)}</p>
      <h1>{game.away} <span className="at">at</span> {game.home}</h1>
      <VerdictBadge game={game}/>
      <p>{game.scheduleSource ? 'Fixture listed by the market data provider.' : 'Schedule verified.'} Current odds and analysis are not available yet.</p>
      <p className="muted">Schedule checked {formatKickoff(game.savedAt)}.</p>
      {game.sourceUrl && <Sources urls={[game.sourceUrl]}/>}
    </section>
  </article>;
  const market = game.currentMarket?.state === 'observed' ? game.currentMarket : game.marketAnalysis;
  const availability = (game.evidence || []).filter(e => e.kind === 'availability');
  const research = game.webResearch;
  const sourcedClaims = [...(research?.injuries || []), ...(research?.situational || []), ...(research?.matchup || [])];
  return <article>
    <Link className="back" to={backTo}>← Slate</Link>
    <section className="hero">
      <div className="card-top"><p className="eyebrow">{leagueTitle(game.league)} · {formatKickoff(game.kickoff)}</p><WatchButton league={game.league} eventId={game.eventId}/></div>
      <div className="matchup-hero"><Team name={game.away} league={game.league}/><span className="muted">AT</span><Team name={game.home} league={game.league}/></div>
      <div className="hero-summary"><VerdictBadge game={game}/><h1>{thesisHeadline([game.reasoning?.thesis,game.thesis?.bull])}</h1></div>
      <p className="page-copy">{game.sample ? 'Illustrative sample matchup.' : 'Saved matchup research. No validated prediction is published.'}</p>
      <div className="hero-metrics">
        <div className="metric"><span>Brief saved</span><strong title={formatKickoff(game.savedAt)}>{relativeAge(game.savedAt)}</strong></div>
        <div className="metric"><span>First saved home line</span><strong>{formatLine(market?.consensus?.firstSavedLine)}</strong></div>
        <div className="metric"><span>Latest saved home line</span><strong>{formatLine(market?.consensus?.currentLine)}</strong></div>
      </div>
      <button className="chip ask-toggle" type="button" aria-expanded={askOpen} onClick={() => setAskOpen(!askOpen)}>{askOpen ? 'Close Ask Juju' : 'Ask Juju about this game'}</button>
    </section>
    {askOpen && <AskPanel key={game.decisionKey} league={game.league} eventId={game.eventId}/>}
    <div className="tabs" role="tablist" aria-label="Matchup research">{(['overview', 'market', 'evidence'] as const).map(id => <button key={id} role="tab" aria-selected={tab===id} aria-controls={`panel-${id}`} id={`tab-${id}`} className={tab===id ? 'active' : ''} onClick={() => setTab(id)}>{id[0].toUpperCase()+id.slice(1)}</button>)}</div>
    <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
      {tab === 'overview' && <div className="stack">
        <section className="panel"><h3>What we know</h3><p>{game.reasoning?.thesis || game.thesis?.bull || 'No sourced briefing is stored yet.'}</p><Sources urls={game.reasoning?.citations.map(c => c.sourceUrl) || []}/></section>
        <section className="panel"><h3>What could change</h3><p>{game.reasoning?.countercase || game.thesis?.bear || 'No verified countercase is stored yet.'}</p><p className="muted">{game.nextCheck?.detail || 'No further check is stored.'}</p>{game.latestReeval?.trigger && <p className="meta">Rechecked: {game.latestReeval.trigger.replaceAll('_', ' ')}{game.latestReeval.at ? ` · ${formatKickoff(game.latestReeval.at)}` : ''}</p>}</section>
        <section className="panel"><h3>Research activity</h3><ol className="activity-list"><li><strong>Brief saved</strong><small>{formatKickoff(game.savedAt)} · {coverageLabel(game)}</small></li>{game.latestReeval?.at && <li><strong>Research rechecked</strong><small>{formatKickoff(game.latestReeval.at)} · {game.latestReeval.trigger?.replaceAll('_',' ') || 'Saved recheck'}</small></li>}{game.nextCheck?.detail && <li><strong>{game.nextCheck.status === 'resolved' ? 'Follow-up resolved' : 'Research follow-up'}</strong><small>{game.nextCheck.detail}</small></li>}</ol></section>
        <section className="panel"><h3>Player availability</h3>{availability.length ? <ul className="evidence-list">{availability.map((item,i) => <li key={i}>{String(item.detail || item.kind)}<Sources urls={typeof item.sourceUrl === 'string' ? [item.sourceUrl] : []}/></li>)}</ul> : <p className="empty">No verified player availability in the saved briefing. Missing reports do not mean healthy.</p>}{!!game.latestReeval?.availability?.length && <><h4>At last recheck</h4><p className="meta">Saved update, not a current status guarantee.</p><ul className="evidence-list">{game.latestReeval.availability.map((item,i) => <li key={i}>{item.detail}<Sources urls={item.sourceUrl ? [item.sourceUrl] : []}/></li>)}</ul></>}</section>
        <section className="panel"><h3>Web research</h3><p className="meta">{research?.state === 'live' ? 'AI summary · not independently verified' : research?.state === 'stale' ? 'Earlier AI summary · refresh needed' : 'Web research unavailable'}{research?.researchedAt ? ` · ${formatKickoff(research.researchedAt)}` : ''}</p><p>{research?.summary || 'No web research saved.'}</p>{sourcedClaims.map((claim,i) => <div key={i} className="evidence-item">{claim.detail}<Sources urls={[claim.sourceUrl]}/></div>)}<Sources urls={research?.sources || []}/></section>
      </div>}
      {tab === 'market' && <div className="stack">
        <section className="panel"><h3>Saved line movement</h3>{market?.state === 'observed' ? <><div className="market-summary"><div>First saved<strong>{formatLine(market.consensus?.firstSavedLine)}</strong></div><div>Latest saved<strong>{formatLine(market.consensus?.currentLine)}</strong></div><div>Tracked books<strong>{market.bookCount ?? '—'}</strong></div></div><MarketHistory market={market} team={game.home}/><p className="muted">Market movements do not establish cause or predictive value.</p><ul className="book-list">{Object.entries(market.books || {}).map(([book, info]) => <li key={book}><span>{bookLabel(book)}</span><span>{formatLine(info.firstSaved?.line)} → {formatLine(info.latestSaved?.line)} ({formatOdds(info.latestSaved?.odds)})</span></li>)}</ul></> : <p className="empty">No verified saved market history.</p>}</section>
        <section className="panel"><h3>Original saved offers</h3><p className="meta">These quotes are preserved for evaluation; they may no longer be available.</p><ul className="book-list">{game.offers.map((offer,i) => <li key={i}>{formatOffer(offer)}</li>)}</ul></section>
      </div>}
      {tab === 'evidence' && <div className="stack">
        <section className="panel"><h3>Research coverage</h3>{(game.matchupDepth?.factors || []).map(f => <div className="stat-row" key={f.id}><span>{f.id.replaceAll('_',' ')}<small className="factor-detail">{f.detail}</small></span><strong>{f.status}</strong></div>)}{(game.gaps || []).length > 0 && <ul>{game.gaps?.map((gap,i) => <li key={i}>{gap}</li>)}</ul>}</section>
        <section className="panel"><h3>Sources linked to the briefing</h3>{(game.reasoning?.citations || []).map((cite,i) => <div key={i} className="evidence-item"><p>{cite.claim}</p><Sources urls={[cite.sourceUrl]}/></div>)}{(game.writeup || []).map(block => <div className="evidence-item" key={block.title}><strong>{block.title}</strong><p>{block.text}</p><Sources urls={block.sources}/></div>)}</section>
        <section className="panel"><h3>Research process</h3><ol className="trace">{game.researchTrace?.steps.map(step => <li key={step.id}>{step.title} · {step.status}</li>)}</ol>{game.lessons?.map((lesson,i) => <p key={i}>{lesson.lesson}</p>)}</section>
      </div>}
    </div>
  </article>;
}

function FeedPage() {
  const [filter,setFilter] = useState('all');
  const [watched,setWatched] = useState(false);
  const {ids} = useContext(WatchContext);
  const [data, setData] = useState<FeedResponse | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    loadFeed().then(setData).catch((err: Error) => setError(err.message));
  }, []);
  if (error) return <p className="bad">{error}</p>;
  if (!data) return <Skeleton/>;
  const events = data.events.filter(e=>(filter==='all'||e.league===filter)&&(!watched||!!e.league&&!!e.eventId&&ids.includes(watchId(e.league,e.eventId))));
  return (
    <section>
      <h2 className="page-title">Updates</h2>
      <p className="page-copy">Saved market changes, player availability and research rechecks.</p>
      <div className="filters">{LEAGUES.map(item=><button key={item} className={`chip ${filter===item?'active':''}`} aria-pressed={filter===item} onClick={()=>setFilter(item)}>{item==='all'?'All sports':leagueShort(item)}</button>)}<button className={`chip ${watched?'active':''}`} aria-pressed={watched} onClick={()=>setWatched(!watched)}>Watchlist only</button></div>
      {events.length === 0 && <p className="empty">No saved updates matching this view. This does not mean nothing has changed.</p>}
      <div className="feed-list">
        {events.map((event, index) => (
          <article className="alert-card" key={`${event.savedAt}-${index}`}>
            <div className="alert-top">
              <div className="actions" style={{ marginTop: 0 }}>
                <span className="badge pass">{feedLabel(event)}</span>
                <LeaguePill league={event.league} />
                {event.thesisDiff && (
                  <span className="pill delta">{event.thesisDiff.previousStance} → {event.thesisDiff.currentStance}</span>
                )}
              </div>
              <p className="meta">{formatKickoff(event.savedAt || event.generatedAt || '')}</p>
            </div>
            <p>{event.away && event.home ? `${event.away} at ${event.home}` : 'Desk alert'}</p>
            <p className="muted">{event.detail}</p>
            {event.league && event.eventId && <Link to={`/games/${event.league}/${event.eventId}`}>Open briefing</Link>}
          </article>
        ))}
      </div>
    </section>
  );
}

function AskPage() {
  return (
    <section>
      <h2 className="page-title">Ask Juju</h2>
      <p className="page-copy">Answers come from frozen research, line history, bull/bear theses, and graded history. Demo picks are never used.</p>
      <AskPanel />
    </section>
  );
}

function AskPanel({ league, eventId }: { league?: League; eventId?: string }) {
  const [question, setQuestion] = useState('');
  const [asking, setAsking] = useState(false);
  const [turns, setTurns] = useState<Array<{question:string; reply:AskResponse}>>([]);
  const [memory,setMemory] = useState(false);
  const [loadedScope,setLoadedScope] = useState<string|null>(null);
  const [error, setError] = useState('');
  const navigate = useNavigate();
  const replyRef = useRef<HTMLDivElement | null>(null);
  const [slate,setSlate] = useState<SlateResponse|null>(null);
  const [context,setContext] = useState('');
  useEffect(()=>{if(!eventId)loadSlate().then(setSlate).catch(()=>{});},[eventId]);
  const games = Object.values(slate?.leagues || {}).flatMap(g=>g.games).filter(g=>!g.sample);
  const selected = games.find(g=>watchId(g.league,g.eventId)===context);
  const scopeLeague = league || selected?.league;
  const scopeEvent = eventId || selected?.eventId;
  const scopeKey = (scopeLeague||'all')+':'+(scopeEvent||'');
  const historyLoading = loadedScope !== scopeKey;
  const visibleTurns = historyLoading ? [] : turns;
  useEffect(()=>{
    let active=true;
    loadChat(scopeLeague,scopeEvent).then(data=>{if(active){setTurns(data.turns);setMemory(data.memoryEnabled);setError('');}})
      .catch(()=>{if(active){setTurns([]);setMemory(false);setError('Saved conversation unavailable. You can still ask a new question.');}})
      .finally(()=>{if(active)setLoadedScope(scopeKey);});
    return()=>{active=false;};
  },[scopeLeague,scopeEvent,scopeKey]);
  const prompts = eventId || selected ? ['Explain the research case','Show saved line history','What if player availability changes?','What are the bear case and invalidators?'] : ['What is on the slate?','How has Juju performed in the NFL?','What is the NBA research record?'];
  async function submit(text:string) {
    if(asking||historyLoading||!text.trim()) return;
    setError(''); setAsking(true);
    try {
      const reply = await askJuju(text, scopeLeague, scopeEvent);
      setMemory(!!reply.memoryEnabled);
      if(reply.turns)setTurns(reply.turns);else setTurns(prev=>[...prev,{question:text,reply}]);
      setQuestion('');
      requestAnimationFrame(()=>replyRef.current?.scrollIntoView({behavior:'smooth',block:'nearest'}));
    } catch(err) {setError(err instanceof Error?err.message:'Ask failed');setQuestion(text);}
    finally {setAsking(false);}
  }
  async function clear() {
    if(asking||historyLoading)return;
    setAsking(true);setError('');
    try{if(memory){const result=await clearChat(scopeLeague,scopeEvent);setMemory(result.memoryEnabled);}setTurns([]);}
    catch(e){setError(e instanceof Error?e.message:'Unable to clear conversation.');}
    finally{setAsking(false);}
  }
  return <section className="panel chat-panel">
    {!eventId && <label className="context-select">Research context<select value={context} disabled={asking} onChange={e=>{setContext(e.target.value);setTurns([]);setError('');}}><option value="">All saved research</option>{games.map(g=><option key={watchId(g.league,g.eventId)} value={watchId(g.league,g.eventId)}>{g.away} at {g.home}</option>)}</select></label>}
    <p className="meta">{memory&&!historyLoading?'Conversation saved to your account. Follow-up questions reuse matchup context, but answers rely on saved research.':'Each answer uses saved research. Conversation memory is unavailable for this session.'}</p>
    {historyLoading && <p role="status" className="muted">Loading conversation…</p>}
    {!historyLoading&&!visibleTurns.length && <div className="chat-intro"><h3>What would you like to explore?</h3><div className="prompt-grid">{prompts.map(q=><button key={q} className="prompt" disabled={asking} onClick={()=>submit(q)}>{q}<span aria-hidden="true">→</span></button>)}</div></div>}
    <div className="chat-turns" aria-live="polite">{visibleTurns.map((turn,i)=><div key={i} className="chat-turn"><p className="chat-question">{turn.question}</p><div className="chat-answer"><strong>Juju</strong><p>{turn.reply.answer}</p>{turn.reply.citations.length>0&&<div className="citation-list">{turn.reply.citations.map((c,j)=><div key={j}><span>{c.claim}</span><Sources urls={[c.sourceUrl]}/></div>)}</div>}</div></div>)}{asking&&<p role="status" className="muted">Checking saved research…</p>}<div ref={replyRef}/></div>
    <form onSubmit={e=>{e.preventDefault();submit(question);}} className="chat-form">
      <label><span className="sr-only">Question</span><textarea placeholder="Ask about saved research…" value={question} onChange={e=>setQuestion(e.target.value)} maxLength={2000}/></label>
      <div className="actions"><button type="submit" disabled={asking||historyLoading||!question.trim()}>{asking?'Researching…':'Send'}</button>{visibleTurns.length>0&&<button className="chip" type="button" disabled={asking||historyLoading} onClick={clear}>Clear conversation</button>}{eventId&&<button className="chip" type="button" onClick={()=>navigate('/ask')}>Open full Ask Juju</button>}</div>
      {error&&<p role="alert" className="bad">{error}</p>}
    </form>
  </section>;
}

function PushSettings() {
  const push=useContext(PushContext);
  const {ids}=useContext(WatchContext);
  if(!push)return null;
  return <section className="panel"><h3>Watchlist notifications</h3>
    <p>Receive browser alerts for material line or player availability changes in followed games. {ids.length} watched on this device.</p>
    <p className="meta">{!push.supported?'Browser push is unavailable. On iPhone, add Juju to your Home Screen and open it there.':!push.loaded?'Checking push availability…':!push.configured?'Push signing credentials have not been configured on this server.':push.enabled?'Enabled for this device.':'Notifications are off.'}</p>
    <div className="actions">{push.enabled?<button className="chip" disabled={push.busy} onClick={push.disable}>Disable notifications</button>:<button disabled={!push.ready||push.busy||!push.configured} onClick={push.enable}>Enable notifications</button>}</div>
    {push.message&&<p className="muted" role="status">{push.message}</p>}
    <p className="meta">Team logos served from a third-party catalog with text fallbacks. Logo marks belong to their respective owners.</p>
  </section>;
}

function DataSettings() {
  const [data,setData] = useState<SlateResponse|null>(null);
  const [working,setWorking] = useState(false);
  const [note,setNote] = useState('');
  useEffect(()=>{loadSlate().then(setData).catch(e=>setNote(e.message));},[]);
  async function refresh() {
    setWorking(true);setNote('Reloading saved data…');
    try {setData(await loadSlate());setNote('Saved coverage reloaded. Collection runs in the background worker.');}
    catch(e){setNote(e instanceof Error?e.message:'Refresh failed.');}
    finally{setWorking(false);}
  }
  return <section className="panel"><h3>Data and research</h3>
    {data ? <><p className="meta">{data.webResearch?.detail || 'Web research status unavailable.'}</p><p className="meta">{data.oddsQuota?.creditsRemaining != null ? data.oddsQuota.creditsRemaining+' provider credits remaining' : 'Provider balance unavailable.'}{data.oddsQuota ? ' · '+data.oddsQuota.dailyReservedCredits+'/'+data.oddsQuota.dailyLimit+' reserved today' : ''}</p><div className="actions"><button type="button" onClick={refresh} disabled={working}>Reload saved coverage</button></div></> : !note && <p role="status">Loading data status…</p>}
    {note&&<p className="muted" role="status">{note}</p>}
    </section>;
}

function LearningPage({diagnostics=false}: {diagnostics?:boolean}) {
  const [data, setData] = useState<PerformanceResponse | null>(null);
  const [learning, setLearning] = useState<LearningResponse | null>(null);
  const [bankroll, setBankroll] = useState<BankrollResponse | null>(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [bankrollMessage, setBankrollMessage] = useState('');
  useEffect(() => {
    Promise.all([loadPerformance(), loadLearning(), diagnostics ? loadBankroll() : Promise.resolve(null)])
      .then(([perf, lab, cash]) => {
        setData(perf);
        setLearning(lab);
        setBankroll(cash);
      })
      .catch((err: Error) => setError(err.message));
  }, [diagnostics]);
  if (error) return <p className="bad" role="alert">{error}</p>;
  if (!data || !learning || (diagnostics && !bankroll)) return <Skeleton/>;
  const graded = Object.values(learning.segments).reduce((sum, league) => sum + league.gradedOffers, 0);
  const games = Object.values(data.leagues).reduce((sum, league) => sum + league.gradedDecisions, 0);
  const samples = Object.values(learning.segments).reduce((sum, league) => sum + (league.prospective?.models.reduce((n, model) => n + model.samples, 0) || 0), 0);
  async function onPromote() {
    setMessage('');
    try {
      await promoteChallenger(learning!.headToHead.challenger.version);
      setMessage('Challenger promoted.');
      setLearning(await loadLearning());
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Promotion blocked by sample-size guardrails.');
    }
  }
  async function onRollback() {
    setMessage('');
    try {
      await rollbackChampion();
      setMessage('Champion rolled back.');
      setLearning(await loadLearning());
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Rollback unavailable.');
    }
  }
  async function onBankroll(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
    const saved = await saveBankroll({
      bankroll: Number(form.get('bankroll')),
      unitSize: Number(form.get('unitSize')),
      kellyFraction: Number(form.get('kellyFraction')),
      maxDailyUnits: Number(form.get('maxDailyUnits')),
    });
    setBankroll(saved);
    setBankrollMessage('Bankroll settings saved.');
    } catch (err) { setBankrollMessage(err instanceof Error ? err.message : 'Unable to save settings.'); }
  }
  return (
    <section>
      <h2 className="page-title">{diagnostics?"Settings and diagnostics":"Track record"}</h2>
      {!diagnostics && <>
      <p className="page-copy">Last 28 days of graded research. These are not placed bets or proof of a profitable model.</p>
      <div className="notice warn">Prediction validation is in progress. No model has been approved for publication.</div>
      <div className="slate-stats">
        <div><span>Graded matchups</span><strong>{games}</strong></div>
        <div><span>Saved offers graded</span><strong>{graded}</strong></div>
        <div><span>Prospective games scored</span><strong>{samples}</strong></div>
      </div>
      {Object.values(learning.segments).map(league => <section className="panel" key={league.league}>
        <div className="league-head"><h2>{leagueTitle(league.league)}</h2><LeaguePill league={league.league}/></div>
        <div className="stat-row"><span>Graded quotes (not independent games)</span><strong>{league.gradedOffers}</strong></div>
        <div className="stat-row"><span>Quote cover rate, excluding pushes</span><strong>{fmtPct(league.winRate)}</strong></div>
        <div className="stat-row"><span>Closing-line diagnostic</span><strong>{formatClv(league.meanClv)}</strong></div>
        <h3>Validation against the market</h3>
        <p className="meta">First cutoff observation per registered matchup. Only real games that have started in the last 28 days.</p>
        {league.prospective ? <>
          {league.prospective.fixtureCoverage && <div className="coverage-audit">
            <h4>Fixture coverage</h4>
            <div className="stat-row"><span>Known before cutoff</span><strong>{league.prospective.fixtureCoverage.knownBeforeCutoffEnd}</strong></div>
            <div className="stat-row"><span>Registered before start</span><strong>{league.prospective.fixtureCoverage.registeredBeforeStart}</strong></div>
            <div className="stat-row"><span>Missed registration</span><strong>{league.prospective.fixtureCoverage.missingRegistration}</strong></div>
            <div className="stat-row"><span>Late discovery / ambiguous identity</span><strong>{league.prospective.fixtureCoverage.lateDiscovery} / {league.prospective.fixtureCoverage.ambiguousIdentity}</strong></div>
            <p className="meta">Observed fixtures only, not complete league schedule coverage.{league.prospective.fixtureCoverage.historyLimitReached ? ' History limit reached.' : ''}</p>
          </div>}
          <div className="stat-row"><span>Registered games</span><strong>{league.prospective.registeredGames}</strong></div>
          <div className="stat-row"><span>Valid forecasts</span><strong>{league.prospective.forecastedGames}</strong></div>
          <div className="stat-row"><span>No forecast</span><strong>{league.prospective.abstainedGames}</strong></div>
          <div className="stat-row"><span>Awaiting grade / pushes</span><strong>{league.prospective.pendingGrades} / {league.prospective.pushes}</strong></div>
          {league.prospective.models.length === 0 && <p className="muted">No scored forecasts in this prospective cohort yet.</p>}
          {league.prospective.models.map(model => <div key={model.modelVersion + (model.modelFingerprint || "-legacy")} className="evidence-item">
            <strong>{model.modelVersion} · {model.samples} games</strong>
            <p className="meta">{model.modelFingerprint ? `Revision ${model.modelFingerprint.slice(0,8)}` : "Legacy model identity — not a frozen revision."}</p>
            <div className="stat-row"><span>Model / market Brier</span><strong>{fmt(model.brier)} / {fmt(model.marketBrier)}</strong></div>
            <div className="stat-row"><span>Model / market log loss</span><strong>{fmt(model.logLoss)} / {fmt(model.marketLogLoss)}</strong></div>
            {model.slateDays != null && <p className="meta">{model.slateDays} distinct slate days · {model.brierImprovement95 ? `Exploratory 95% Brier improvement interval: ${fmt(model.brierImprovement95[0])} to ${fmt(model.brierImprovement95[1])}` : 'Not enough slate days for an uncertainty interval.'}</p>}
            {!!model.calibration?.some(b => b.n) && <details><summary>Probability calibration</summary>
              {model.calibration.filter(b => b.n).map(b => <div className="stat-row" key={b.lower}><span>{fmtPct(b.meanProbability)} forecast · {b.n} games</span><strong>{fmtPct(b.observedRate)} observed</strong></div>)}
            </details>}
          </div>)}
          {((league.prospective.invalidGrades || 0) + (league.prospective.duplicateGrades || 0) + (league.prospective.ambiguousRegistrations || 0) > 0 || league.prospective.validationHistoryLimited) &&
            <p className="notice warn">Data audit: {league.prospective.ambiguousRegistrations || 0} ambiguous registrations, {league.prospective.invalidGrades || 0} invalid grades, {league.prospective.duplicateGrades || 0} duplicate grade receipts excluded.{league.prospective.validationHistoryLimited ? ' History limit reached.' : ''}</p>}
          {league.prospective.featureDataset && <details className="coverage-audit"><summary>Pregame data coverage</summary>
            <div className="stat-row"><span>Frozen feature packets</span><strong>{league.prospective.featureDataset.frozenPackets}</strong></div>
            <div className="stat-row"><span>Graded packets / market-only labels</span><strong>{league.prospective.featureDataset.gradedPackets} / {league.prospective.featureDataset.gradedMarketOnlyPackets}</strong></div>
            {Object.entries(league.prospective.featureDataset.factorCoverage).map(([factor,counts])=><div className="stat-row" key={factor}><span>{factor}</span><strong>{counts.available||0} available · {counts.partial||0} partial · {(counts.unavailable||0)+(counts.not_frozen||0)} missing</strong></div>)}
            <p className="meta">Coverage is evidence collection, not a readiness decision.</p>
          </details>}
          {league.prospective.experimentFrozenGames != null && <div className="coverage-audit">
            <h4>Model input experiments</h4>
            <div className="stat-row"><span>Games with frozen alternatives</span><strong>{league.prospective.experimentFrozenGames}</strong></div>
            <p className="meta">Alternatives use identical pregame offers and graded games. Lower Brier is better. These are exploratory comparisons, not proven improvements.</p>
            {!league.prospective.experiments?.length && <p className="muted">Waiting for verified graded alternatives.</p>}
            {league.prospective.experiments?.map(experiment => <div key={experiment.modelFingerprint + experiment.alternative} className="evidence-item">
              <strong>{({team_only: "Team ratings only", market_margin_only: "Market margin only", without_passing: "Without passing input", without_pressure: "Without pressure input"} as Record<string,string>)[experiment.alternative] || experiment.alternative.replaceAll("_", " ")}</strong>
              <p className="meta">{experiment.modelVersion} · {experiment.modelFingerprint.slice(0,8)} · {experiment.games} matched games</p>
              <div className="stat-row"><span>Alternative / main Brier</span><strong>{fmt(experiment.alternativeBrier)} / {fmt(experiment.primaryBrier)}</strong></div>
              <div className="stat-row"><span>Sportsbook Brier</span><strong>{fmt(experiment.sportsbookBrier)}</strong></div>
              <p className="meta">{experiment.slateDays} slate days · {experiment.alternativeImprovement95 ? `Exploratory 95% improvement interval: ${fmt(experiment.alternativeImprovement95[0])} to ${fmt(experiment.alternativeImprovement95[1])}` : 'Not enough slate days for an interval.'}</p>
            </div>)}
          </div>}
          {!!league.prospective.pushDiagnostics?.length && <details><summary>Push probability diagnostics</summary>
            {league.prospective.pushDiagnostics.map(model => <div key={model.modelVersion + (model.modelFingerprint || "-legacy")} className="evidence-item"><p>{model.modelVersion} · {model.samples} grades</p><div className="stat-row"><span>Expected / observed pushes</span><strong>{fmtPct(model.expectedRate)} / {fmtPct(model.observedRate)}</strong></div></div>)}
          </details>}
          {!!Object.keys(league.prospective.abstentionReasons).length && <details><summary>Why forecasts were unavailable</summary><ul>{Object.entries(league.prospective.abstentionReasons).map(([reason, count]) => <li key={reason}>{reason.replaceAll('_', ' ')} · {count}</li>)}</ul></details>}
          <p className="meta">Lower scores are better on matched offers; pushes are reported separately. This is data collection, not a launch decision.</p>
        </> : <p className="muted">Prospective validation data is not available from this server.</p>}
        <details><summary>Historical forecast diagnostics</summary>
          <div className="stat-row"><span>Model Brier score</span><strong>{fmt(league.calibration?.brier)}</strong></div>
          <div className="stat-row"><span>Same-offer market Brier score</span><strong>{fmt(league.calibration?.marketBrier)}</strong></div>
          <p className="meta">{league.calibration?.samples || 0} historical exact-offer samples · Not a prospective holdout.</p>
        </details>
      </section>)}
      </>}
      {diagnostics && <><PushSettings/><DataSettings/></>}
      {diagnostics && <details className="panel admin-panel" open>
        <summary>Model experiments and agent health</summary>
        <p className={data.ops.healthy ? 'muted' : 'warn'}>{data.ops.healthy ? 'Feed and grading receipts are current.' : 'Coverage gaps remain.'} · Worker {data.ops.worker?.status || 'not run'}</p>
        {data.ops.workerHealth && <div className="stat-row"><span>Last completed cycle</span><strong>{data.ops.workerHealth.ageSeconds==null?'Unknown':Math.floor(data.ops.workerHealth.ageSeconds/60)+' minutes ago'}{data.ops.workerHealth.collectionHeld?' · saved-data mode':''}</strong></div>}
        {data.ops.budgetHealth && <section className="coverage-audit">
          <h4>Provider budget</h4>
          <div className="stat-row"><span>Daily Odds API reservations</span><strong>{data.ops.budgetHealth.odds.dailyReservedCredits} / {data.ops.budgetHealth.odds.dailyLimit}</strong></div>
          <div className="stat-row"><span>Reconciled provider-period usage</span><strong>{data.ops.budgetHealth.odds.reconciledUsed==null?'Unverified':data.ops.budgetHealth.odds.reconciledUsed+' / '+data.ops.budgetHealth.odds.reconciledLimit}</strong></div>
          <div className="stat-row"><span>Accounted AI spend</span><strong>{data.ops.budgetHealth.ai.accountedMicros==null?'Unverified':'$'+(data.ops.budgetHealth.ai.accountedMicros/1e6).toFixed(2)+' / $'+((data.ops.budgetHealth.ai.capMicros||0)/1e6).toFixed(2)}</strong></div>
          <div className="stat-row"><span>Unreconciled requests</span><strong>{data.ops.budgetHealth.odds.pendingClaims+data.ops.budgetHealth.ai.pendingClaims}</strong></div>
          <p className="meta">Railway and Supabase invoices are not connected. Reservations are not invoices.</p>
        </section>}
        <ul>{data.ops.alerts.map((alert,index) => <li key={index}>{alert.detail}</li>)}</ul>
        <h3>Current research rules and challenger</h3>
        <p className="muted">Retrospective filter comparisons are not independent model validation.</p>
        <div className="compare"><ModelCard title="Current rules" model={learning.headToHead.champion}/><ModelCard title="Challenger" model={learning.headToHead.challenger}/></div>
        <p className="meta">{learning.headToHead.promotionReason || 'Independent prospective comparison required.'}</p>
        <div className="actions"><button type="button" disabled={!learning.headToHead.promotionEligible} onClick={onPromote}>Promote challenger</button><button type="button" className="chip" onClick={onRollback}>Rollback rules</button></div>{message && <p className="warn">{message}</p>}
      </details>}
      {!diagnostics && <section className="panel">
        <h2>Post-mortem lessons</h2>
        {learning.lessons.length === 0 && <p className="empty">No durable lessons stored yet.</p>}
        <div className="lesson-list">
          {learning.lessons.map((lesson, index) => (
            <article className="lesson-card" key={index}>
              <div className="alert-top">
                <LeaguePill league={lesson.league} />
                <span className="badge pass">{lesson.classification}</span>
              </div>
              <p>{lesson.lesson}</p>
              <p className="meta">{lesson.subtype}</p>
            </article>
          ))}
        </div>
      </section>}
      {diagnostics && bankroll && <details className="panel admin-panel">
        <summary>Private research settings</summary>
        <form onSubmit={onBankroll} className="grid">
          <label>Bankroll<input name="bankroll" type="number" defaultValue={bankroll.settings.bankroll} /></label>
          <label>Unit size<input name="unitSize" type="number" defaultValue={bankroll.settings.unitSize} /></label>
          <label>Kelly fraction<input name="kellyFraction" type="number" step="0.05" defaultValue={bankroll.settings.kellyFraction} /></label>
          <label>Max daily units<input name="maxDailyUnits" type="number" defaultValue={bankroll.settings.maxDailyUnits} /></label>
          <button type="submit">Save bankroll settings</button>
          {bankrollMessage && <p className="muted" role="status">{bankrollMessage}</p>}
        </form>
      </details>}
      {!diagnostics && <section className="panel">
        <h2>Weekly miss review</h2>
        {!data.postmortem && <p className="empty">No weekly post-mortem has been written yet.</p>}
        {data.postmortem && <p>{data.postmortem.note}</p>}
        {data.proposal && (
          <>
            <p className="meta">Proposal {data.proposal.version} · {data.proposal.status} · auto-applied: {String(data.proposal.autoApplied)}</p>
            <ul>{(data.proposal.changes || []).map((change, index) => <li key={index}>{change.league}: {change.proposal}</li>)}</ul>
          </>
        )}
      </section>}
    </section>
  );
}

function ModelCard({ title, model }: { title: string; model: { version: string; samples: number; meanClv: number | null; brier: number | null } }) {
  return (
    <article className="model-card">
      <h3>{title}</h3>
      <div className="stat-row"><span>Version</span><strong>{model.version}</strong></div>
      <div className="stat-row"><span>Samples</span><strong>{model.samples}</strong></div>
      <div className="stat-row"><span>CLV</span><strong className={`clv ${model.meanClv == null ? '' : model.meanClv >= 0 ? 'pos' : 'neg'}`}>{formatClv(model.meanClv)}</strong></div>
      <div className="stat-row"><span>Brier</span><strong>{fmt(model.brier)}</strong></div>
    </article>
  );
}

function Sources({ urls }: { urls: string[] }) {
  const unique = [...new Set(urls.filter(url => { try { const parsed = new URL(url); return parsed.protocol === 'https:' && !parsed.username && !parsed.password; } catch { return false; } }))];
  if (!unique.length) return <p className="muted">No https source is attached.</p>;
  return (
    <p className="source">
      {unique.map((url) => <a key={url} href={url} target="_blank" rel="noreferrer">{new URL(url).hostname}</a>)}
    </p>
  );
}

function fmt(value: number | null | undefined): string {
  return value == null ? 'not recorded' : value.toFixed(3);
}

function fmtPct(value: number | null | undefined): string {
  return value == null ? 'not enough decided grades' : `${(value * 100).toFixed(1)}%`;
}
