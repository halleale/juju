import { memo, createContext, FormEvent, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  askJuju, authStatus, loadBankroll, loadFeed, loadGame, loadLearning, loadPerformance, loadSlate, loadSlateSummary, login,
  promoteChallenger, rollbackChampion, saveBankroll, loadChat, clearChat, requestEmailCode, exchangeEmailLink, logout, passwordLogin, requestPasswordReset, setAccountPassword,
} from './api';
import {
  coverageCaption, formatClv, formatKickoff, formatLine, formatOdds, formatOffer,
  leagueShort, leagueTitle,
} from './format';
import { matchupRead } from './research';
import { ForecastRecord } from './ForecastRecord';
import { MarketPanel } from './MarketPanel';
import { teamLogo } from './teamLogos';
import { TOPICS, watchUpdates, type Topic } from './alerts';
import { usePushAlerts } from './push';
import { seasonSummary, latestBookQuote, quoteLifetime, rankedPicks, sourceLink, bookLabel, forecastExplanation, formRecord, researchTiming, todaySections, feedLabel, gameSignal, hasResearch, hasWebReport, matchupComparisons, parseWatchlist, pickSummary, relativeAge, watchId, WATCH_KEY } from './ux';
import type {
  AskResponse, BankrollResponse, FeedResponse, Game, League, LearningResponse, PerformanceResponse, SlateResponse,
} from './types';

const LEAGUES: (League | 'all')[] = ['all', 'nfl', 'nba', 'ncaab'];
const NAV = [
  { to: '/', label: 'Today', glyph: 'compass', end: true },
  { to: '/games', label: 'Games', glyph: 'home', end: true },
  { to: '/watchlist', label: 'Watchlist', glyph: 'bookmark', end: false },
  { to: '/ask', label: 'Ask', glyph: 'chat', end: false },
  { to: '/performance', label: 'Results', glyph: 'chart', end: false },
];

const PushContext = createContext<ReturnType<typeof usePushAlerts>|null>(null);
type SlateReturn = {path:string; id:string; scroll:number};
const ReturnContext = createContext<{
  remember:(card:SlateReturn)=>void;
  take:(path:string,id:string)=>number|undefined;
} | null>(null);
export const SlateCache = createContext<{data:SlateResponse|null; setData:(data:SlateResponse|null)=>void}>({data:null,setData:()=>{}});
const WatchContext = createContext<{ ids: string[]; toggle: (id: string) => void }>({ids: [], toggle: () => {}});
function Icon({name, filled = false}: {name: string; filled?: boolean}) {
  const paths: Record<string, string> = {
    compass: 'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Zm4 6-2.5 5.5L8 16l2.5-5.5L16 8Z',
    home: 'M3 10 12 3l9 7v10h-6v-6H9v6H3z',
    bell: 'M18 8a6 6 0 0 0-12 0c0 5-3 6-3 8h18c0-2-3-3-3-8M10 20h4',
    chat: 'M21 11a9 9 0 0 1-9 9H4l2-4a9 9 0 1 1 15-5Z',
    chart: 'M3 3v18h18M8 15v-4m5 4V6m5 9V9',
    bookmark: 'M6 3h12v18l-6-4-6 4z',
    settings: 'M4 7h16M4 12h16M4 17h16M8 5v4m8 1v4m-6 1v4',
    refresh: 'M20 8a8 8 0 1 0 0 8M20 3v5h-5',
    search: 'M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0M16 16l6 6',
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
function AppShell({session}:{session:React.ReactNode}) {
  const [ids,setIds] = useState<string[]>(() => {try {return parseWatchlist(localStorage.getItem(WATCH_KEY));} catch {return [];}});
  useEffect(()=>{try {localStorage.setItem(WATCH_KEY,JSON.stringify(ids));} catch {/* private storage unavailable */}},[ids]);
  const toggle = (id:string) => setIds(prev=>prev.includes(id)?prev.filter(x=>x!==id):[...prev,id].slice(-100));
  const push = usePushAlerts(ids);
  const returnTo = useRef<SlateReturn|null>(null);
  const cardNavigation = useMemo(()=>({
    remember(card:SlateReturn) { returnTo.current = card; },
    take(path:string,id:string) {
      const saved = returnTo.current;
      if (!saved || saved.path !== path || saved.id !== id) return;
      returnTo.current = null;
      return saved.scroll;
    },
  }),[]);
  const [slate,setSlate] = useState<SlateResponse|null>(null);
  return (<PushContext.Provider value={push}><WatchContext.Provider value={{ids,toggle}}><SlateCache.Provider value={{data:slate,setData:setSlate}}>
    <div className="shell">
      <header className="topbar">
        <div>
          <h1 className="brand">juju<span>.</span></h1>
          <p className="kicker">Independent sports research</p>
        </div>
        <div className="header-actions">{session}<Link to="/feed" className="icon-button" aria-label="Research updates"><Icon name="bell"/></Link><Link to="/settings" className="icon-button" aria-label="Settings and diagnostics"><Icon name="settings"/></Link></div>
      </header>
      <nav className="desktop-nav" aria-label="Primary">
        {NAV.map((item) => (
          <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => (isActive ? 'active' : '')}>
            {item.label === 'Ask' ? 'Ask Juju' : item.label === 'Results' ? 'Track record' : item.label}
          </NavLink>
        ))}
      </nav>
      <ReturnContext.Provider value={cardNavigation}>
      <Routes>
        <Route path="/" element={<HomePage/>}/>
        <Route path="/games" element={<SlatePage key="games" />} />
        <Route path="/picks" element={<DiscoverPage picks />} />
        <Route path="/discover" element={<HomePage legacyDiscover/>} />
        <Route path="/watchlist" element={<SlatePage key="watchlist" watched />} />
        <Route path="/games/:league/:eventId" element={<GamePage />} />
        <Route path="/feed" element={<FeedPage />} />
        <Route path="/ask" element={<AskPage />} />
        <Route path="/performance" element={<LearningPage />} />
        <Route path="/settings" element={<LearningPage diagnostics />} />
      </Routes>
      </ReturnContext.Provider>
      <nav className="bottom-nav" aria-label="Primary">
        {NAV.map((item) => (
          <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => (isActive ? 'active' : '')}>
            <Icon name={item.glyph}/>
            {item.label}
          </NavLink>
        ))}
      </nav>
    </div></SlateCache.Provider></WatchContext.Provider></PushContext.Provider>
  );
}

export default function App() {
  const [auth,setAuth]=useState<'loading'|'ready'|'failed'>('loading');
  const [enabled, setEnabled] = useState(false);
  const [hosted, setHosted] = useState(false);
  const [emailEnabled, setEmailEnabled] = useState(false);
  const [googleEnabled,setGoogleEnabled]=useState(false);
  const [passwordEnabled,setPasswordEnabled]=useState(false);
  const [formMode,setFormMode]=useState<'password'|'magiclink'|'recovery'>('magiclink');
  const [recoveryPending,setRecoveryPending]=useState(false);
  const [inviteToken,setInviteToken]=useState('');
  const [confirmPassword,setConfirmPassword]=useState('');
  const [emailRequired, setEmailRequired] = useState(false);
  const [email, setEmail] = useState('');
  const [linkSent, setLinkSent] = useState(false);
  const sessionStarted=useRef(false);
  const [busy, setBusy] = useState(false);
  const [viewer, setViewer] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [message, setMessage] = useState(() => {
    const state=new URLSearchParams(window.location.search).get('signin');
    if(state==='google_failed') return 'Google sign-in did not complete. Try again or use your email.';
    if(state==='password_failed') return 'This password reset link has expired or is invalid. Request a new one in this browser.';
    if(state==='password_changed') return 'Password saved. Sign in with your email and new password.';
    const fragment = new URLSearchParams(window.location.hash.slice(1));
    const token = fragment.get('access_token');
    return (token || fragment.has('error')) && !(token && ['magiclink','invite'].includes(fragment.get('type') || ''))
      ? 'This sign-in link has expired or is invalid. Request a new one.' : '';
  });
  // Email apps can navigate an already-open tab to the same path with only
  // a new auth fragment. Restart the auth boundary in that case, so the
  // fragment is scrubbed and processed even without a document navigation.
  useEffect(()=>{
    const handleAuthFragment=()=>{
      const fragment=new URLSearchParams(window.location.hash.slice(1));
      if(fragment.has('access_token') || fragment.has('error')) window.location.reload();
    };
    window.addEventListener('hashchange',handleAuthFragment);
    return ()=>window.removeEventListener('hashchange',handleAuthFragment);
  },[]);
  useEffect(() => {
    if(sessionStarted.current) return;
    sessionStarted.current=true;
    async function startSession() {
      const query=new URLSearchParams(window.location.search);
      if(['google_failed','password_failed','password_changed','password_reset'].includes(query.get('signin') || '')) {
        query.delete('signin');
        window.history.replaceState(null,'',window.location.pathname+(query.size?'?'+query.toString():'')+window.location.hash);
      }
      const fragment=new URLSearchParams(window.location.hash.slice(1));
      const token=fragment.get('access_token');
      if(token || fragment.has('error')) {
        window.history.replaceState(null,'',window.location.pathname + window.location.search);
        if(token && fragment.get('type')==='magiclink') {
          try {
            await exchangeEmailLink(token);
            // Only the destination page should fetch private data after sign-in.
            window.location.replace('/');
            return;
          } catch {
            setMessage('This sign-in link has expired or is invalid. Request a new one.');
          }
        } else if(token && fragment.get('type')==='invite') {
          // An invitation is not a Juju session. Hold the provider token only
          // in this component until the server verifies the owner and updates the password.
          setInviteToken(token);
        }
      }
      const status=await authStatus();
      setEnabled(status.loginEnabled);
      setEmailEnabled(Boolean(status.emailLoginEnabled));
      setGoogleEnabled(Boolean(status.googleLoginEnabled));
      setPasswordEnabled(Boolean(status.passwordLoginEnabled));
      setRecoveryPending(Boolean(status.passwordRecoveryPending));
      setFormMode(status.passwordLoginEnabled?'password':'magiclink');
      setEmailRequired(Boolean(status.emailLoginRequired));
      setHosted(Boolean(status.hostedSignIn));
      setViewer(status.viewerName || '');
      setAuth('ready');
    }
    startSession().catch(()=>setAuth('failed'));
  }, []);
  if(auth==='loading') return <main className="welcome"><p role="status">Opening Juju…</p></main>;
  if(auth==='failed') return <main className="welcome"><section className="panel">
    <h1>Couldn’t check your session</h1><button className="chip" onClick={()=>window.location.reload()}>Retry</button>
  </section></main>;
  if (hosted) return <AppShell session={<p className="session">{viewer ? `Signed in as ${viewer}` : 'Private session'}</p>}/>;
  if (viewer && !(passwordEnabled && (recoveryPending || inviteToken))) return <AppShell session={<div className="session"><span>Signed in</span> <button type="button" onClick={async () => {
    try { await logout(); window.location.reload(); } catch { setMessage('Could not sign out. Try again.'); }
  }}>Sign out</button>{message && <p role="alert">{message}</p>}</div>}/>;
  if(!enabled && !emailRequired && !emailEnabled) return <AppShell session={<p className="session">Local research session</p>}/>;
  return <main className="welcome"><section className="panel">
    <div className="brand">juju<span>.</span></div>
    <h1>{passwordEnabled && (recoveryPending || inviteToken)?'Set your password':linkSent?'Check your inbox':formMode==='recovery'?'Reset your password':'Sign in to Juju'}</h1>
    {!linkSent && !(passwordEnabled && (recoveryPending || inviteToken)) && formMode!=='recovery' && <p>Follow games, compare lines and read pregame research for the NFL, NBA and college basketball.</p>}
    {signInForm()}
  </section></main>;

  function signInForm() {
    if (emailRequired && !emailEnabled) return <p role="alert" className="session">Email sign-in is temporarily unavailable.</p>;
    if (emailEnabled) {
      const setup=passwordEnabled && Boolean(recoveryPending || inviteToken);
      const switchMode=(mode:'password'|'magiclink'|'recovery')=>{
        setFormMode(mode);setPassword('');setMessage('');setLinkSent(false);
      };
      const passwordField=<input aria-label="Password" placeholder="Password" type="password" autoComplete={setup?'new-password':'current-password'} required
        minLength={setup?12:1} maxLength={128} value={password} onChange={e=>setPassword(e.target.value)} />;
      return <form className="login" onSubmit={async event=>{
        event.preventDefault(); setBusy(true); setMessage('');
        try {
          if(setup) {
            if(password!==confirmPassword) {setMessage('Passwords do not match.');return;}
            await setAccountPassword(password,inviteToken || undefined);
            setPassword('');setConfirmPassword('');setInviteToken('');
            window.location.replace('/?signin=password_changed');
          } else if(passwordEnabled && formMode==='password') {
            await passwordLogin(email,password);
            setPassword('');window.location.replace('/');
          } else if(passwordEnabled && formMode==='recovery') {
            await requestPasswordReset(email);
            setLinkSent(true);setMessage('If this email is registered, a reset link will arrive. Open it in this same browser.');
          } else {
            await requestEmailCode(email);
            setLinkSent(true);setMessage('Check your email for a one-time sign-in link.');
          }
        } catch(error) {
          setMessage(error instanceof Error?error.message:'Sign-in failed. Try again.');
        } finally {setBusy(false);}
      }}>
        {googleEnabled && !setup && !linkSent && formMode!=='recovery' && <>
          <button type="button" className="google-signin" disabled={busy} onClick={()=>window.location.assign('/api/auth/google/start')}>Sign in with Google</button>
          <span className="signin-divider">or continue with email</span>
        </>}
        {!setup && <input aria-label="Email" placeholder="Email address" type="email" autoComplete="email" required value={email}
          readOnly={linkSent} onChange={e=>setEmail(e.target.value)} />}
        {setup && <><p>Choose at least 12 characters. You’ll sign in again after saving your password.</p>{passwordField}
          <input aria-label="Confirm password" placeholder="Confirm password" type="password" autoComplete="new-password" required minLength={12}
            maxLength={128} value={confirmPassword} onChange={e=>setConfirmPassword(e.target.value)} /></>}
        {!setup && passwordEnabled && formMode==='password' && passwordField}
        {!linkSent && <button type="submit" disabled={busy}>{busy?'Please wait…':setup?'Set password':formMode==='password'?'Sign in':formMode==='recovery'?'Send reset link':'Email me a sign-in link'}</button>}
        {linkSent && <button type="button" disabled={busy} onClick={()=>{setLinkSent(false);setMessage('');}}>Change email or resend</button>}
        {passwordEnabled && !setup && !linkSent && <div className="signin-options">
          {formMode!=='password' && <button type="button" className="chip" disabled={busy} onClick={()=>switchMode('password')}>Use password</button>}
          {formMode!=='magiclink' && <button type="button" className="chip" disabled={busy} onClick={()=>switchMode('magiclink')}>Use email link</button>}
          {formMode!=='recovery' && <button type="button" className="chip" disabled={busy} onClick={()=>switchMode('recovery')}>Forgot or need a password?</button>}
        </div>}
        {setup && <button type="button" className="chip" disabled={busy} onClick={async()=>{
          // Clear pending recovery cookies and any previous session.
          try {await logout();window.location.replace('/');} catch {setMessage('Could not cancel. Try again.');}
        }}>Cancel</button>}
        {message && <p className="muted" role="status">{message}</p>}
      </form>;
    }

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
}

function coverageLabel(game: Game) {
  if (game.sample) return 'Sample';
  if (game.scheduleOnly) return 'Scheduled';
  if (hasWebReport(game)) return 'AI research';
  if (game.webResearch?.state==='stale') return 'Earlier report';
  if (game.researchStatus === 'sourced') return 'Sourced context';
  if (game.researchStatus === 'partial') return 'Partial context';
  if (seasonSummary(game)) return 'Season comparison';
  if (game.archiveForm) return 'Team results';
  return 'Market only';
}

function MarketNotice({status}: {status?:SlateResponse['marketUpdates']}) {
  if (!status || status === 'scheduled') return null;
  return <p className="notice warn" role="status">
    <strong>{status==='paused'?'Odds updates are paused.':'Odds updates are unavailable.'}</strong>{' '}
    Saved prices may have changed. Refresh only reloads saved data.
  </p>;
}

function VerdictBadge({ game }: { game: Game }) {
  const signal = gameSignal(game);
  return <span className={`badge signal-${signal.tone}`}>{signal.label}</span>;
}

// Recheck when a quote expires, including after a background tab resumes.
function useExpiry(deadline:number) {
  const [,tick]=useState(0);
  useEffect(()=>{
    if(!Number.isFinite(deadline)) return;
    const refresh=()=>tick(n=>n+1);
    const timer=window.setTimeout(refresh,Math.max(0,deadline-Date.now()));
    document.addEventListener('visibilitychange',refresh);
    return ()=>{window.clearTimeout(timer);document.removeEventListener('visibilitychange',refresh);};
  },[deadline]);
}

function OwnerForecast({game}: {game:Game}) {
  const status=game.forecastStatus;
  const review=status?.state==='recorded' ? status.review : undefined;
  const expiry=review ? Math.min(Date.parse(review.expiresAt),Date.parse(game.kickoff)) : NaN;
  useExpiry(expiry);
  const now=Date.now();
  if (!review || status?.state!=='recorded' || game.sample || game.scheduleOnly || game.scheduleChanged ||
      game.publishPicks || game.recommendationsEnabled || !(now<expiry) ||
      !(Date.parse(review.capturedAt)<=Date.parse(status.recordedAt) && Date.parse(status.recordedAt)<=now) ||
      ![game.home,game.away].includes(review.selection) || !['lean','pass'].includes(review.verdict)) {
    return <PickPanel game={game} enabled={game.marketUpdates==='scheduled'} compact={pickSummary(game,game.marketUpdates==='scheduled').status === 'unpublished'}/>;
  }
  const pct=(p:number)=>(p*100).toFixed(1)+'%';
  const lean=review.verdict==='lean';
  return <section className="owner-review" aria-label="Private forecast review">
    <p className="eyebrow">Owner only · Experimental spread</p>
    <h2>{lean ? 'Saved lean' : 'Pass'} · {review.selection} {formatLine(review.line)}</h2>
    <p className="meta">{bookLabel(review.bookKey)} · {formatOdds(review.odds)} · Saved {formatKickoff(review.capturedAt)}</p>
    {review.changed && <p className="warn">The line or price changed. This result applies only to the original quote.</p>}
    <dl>
      <div><dt>Model cover</dt><dd>{pct(review.cover)}</dd></div>
      <div><dt>Market</dt><dd>{pct(review.market)}</dd></div>
      <div><dt>Break-even</dt><dd>{pct(review.breakEven)}</dd></div>
    </dl>
    <p>{lean ? 'The model cleared' : 'The model fell short of'} the test threshold of {(review.threshold*100).toFixed(0)} percentage points above break-even.</p>
    <p className="meta">Market excludes the bookmaker margin. {review.push>0 && <>Cover rates exclude pushes. Estimated push chance {pct(review.push)}. </>}Saved for accuracy testing only. No live recommendation.</p>
  </section>;
}

function PickPanel({game, compact=false, enabled=true}: {game:Game;compact?:boolean;enabled?:boolean}) {
  const summary=pickSummary(game,enabled);
  useExpiry(summary.captured===undefined ? NaN : Math.min(Date.parse(game.kickoff),summary.captured+quoteLifetime+1));
  const explanation=summary.status==='unpublished' && forecastExplanation(game);
  return <div className={`pick-panel pick-${summary.status} ${compact?'pick-compact':''}`} aria-label="Juju pick">
    <span className="pick-label">{summary.status==='pending'?'Awaiting odds':
      summary.status==='unpublished'?(hasResearch(game)?'Research only':'Awaiting research'):'Juju pick'}</span>
    <strong className="pick-title">{summary.title}</strong>
    {summary.price && <span className="pick-price">{summary.price}</span>}
    {summary.captured!==undefined && <span className="meta">{(game.pick!.coverProbability!*100).toFixed(1)}% to cover · Saved {relativeAge(new Date(summary.captured).toISOString())}</span>}
    {explanation ? <p>{explanation}</p> : (!compact || summary.status==='unpublished' && game.publishPicks && game.pick?.modelValidated) && <p>{summary.detail}</p>}
    {!compact && summary.price && <p>Risk · {game.pick?.countercase}</p>}
  </div>;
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

const easternDay = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' });
function dateKey(value: string) {
  const parts = easternDay.formatToParts(new Date(value));
  const get = (key: string) => parts.find(part => part.type === key)?.value || '';
  return `${get('year')}-${get('month')}-${get('day')}`;
}

export function SlatePage({watched=false}: {watched?:boolean}) {
  const [params,setParams] = useSearchParams();
  const rawLeague = params.get('league');
  const league = rawLeague && rawLeague!=='all' && LEAGUES.includes(rawLeague as League) ? rawLeague as League : undefined;
  const {data,setData} = useContext(SlateCache);
  const {ids} = useContext(WatchContext);
  const [error,setError] = useState('');
  const [refreshing,setRefreshing] = useState(false);
  const [verified,setVerified]=useState(false);
  const search = params.get('q') || '';
  const active = useRef(false);
  const inFlight = useRef(false);
  const watchOnly = watched || params.get('watch') === '1';
  const [searchOpen,setSearchOpen] = useState(!!search);
  const searchInput = useRef<HTMLInputElement>(null);
  const showSearch = searchOpen || !!search;
  const onlyResearch = params.get('research') === '1';
  const today = dateKey(new Date().toISOString());
  const requestedDate = params.get('date') || '';
  const selectedDate = /^\d{4}-\d{2}-\d{2}$/.test(requestedDate)&&Number.isFinite(Date.parse(requestedDate)) ? requestedDate : (params.get('when')==='upcoming' || watchOnly ? '' : today);
  function filter(changes:Record<string,string|undefined>) {
    // Browser history already contains the last write, even for two inputs in one turn.
    const next = new URLSearchParams(window.location.search);
    for (const [key,value] of Object.entries(changes)) {
      if (value) next.set(key,value); else next.delete(key);
    }
    setParams(next,{replace:true});
  }
  const reload = useCallback(async () => {
    if(inFlight.current)return;
    inFlight.current=true;setRefreshing(true);setError('');
    try {const result=await loadSlateSummary();if(active.current){setData(result);setVerified(true);}}
    catch(e){if(active.current){setVerified(false);if((e as {status?:number}).status===401||(e as {status?:number}).status===403)setData(null);setError(e instanceof Error?e.message:'Unable to load games.');}}
    finally{inFlight.current=false;if(active.current)setRefreshing(false);}
  },[setData]);
  useEffect(()=>{
    active.current=true;
    const timer=window.setTimeout(reload,0);
    const poll=window.setInterval(()=>{if(!document.hidden)void reload();},60_000);
    return()=>{active.current=false;window.clearTimeout(timer);window.clearInterval(poll);};
  },[reload]);
  // Index each saved slate once. Changing filters only scans the selected groups.
  const {indexed,duplicates}=useMemo(()=>{
    const seen=new Set<string>();
    const duplicates=new Set<string>();
    const indexed=Object.values(data?.leagues||{}).map(group=>{
      const rows=group.games.map(game=>{
        const id=watchId(game.league,game.eventId);
        if(seen.has(id)) duplicates.add(id);
        seen.add(id);
        return {game,id,day:dateKey(game.kickoff),time:Date.parse(game.kickoff),
          teams:(game.away+' '+game.home).toLowerCase()};
      }).sort((a,b)=>a.time-b.time);
      return {group,rows};
    });
    return {indexed,duplicates};
  },[data]);
  const selected=useMemo(()=>indexed.filter(({group})=>!league||group.league===league),[indexed,league]);
  const dates=useMemo(()=>{
    const values=new Set<string>([today]);
    for(const {rows} of selected) for(const row of rows) values.add(row.day);
    return [...values].sort();
  },[selected,today]);
  const query=search.trim().toLowerCase();
  const groups=useMemo(()=>{
    const followed=watchOnly ? new Set(ids) : null;
    return selected.map(({group,rows})=>({
      ...group,
      games:rows.filter(({game,id,day,teams})=>(!selectedDate||day===selectedDate) &&
        (!followed||followed.has(id)) && (!onlyResearch||hasWebReport(game)) &&
        (!query||teams.includes(query))).map(row=>row.game),
    }));
  },[selected,selectedDate,watchOnly,onlyResearch,ids,query]);
  const games=groups.flatMap(g=>g.games);
  const visibleGroups=groups.filter(group=>group.games.length);
  const dayChoices = ['', ...[...new Set([...dates, ...(selectedDate ? [selectedDate] : [])])].sort()];
  const activeDayIndex = dayChoices.indexOf(selectedDate);
  const selectedDay = useRef<HTMLButtonElement>(null);
  useLayoutEffect(()=>{
    const button = selectedDay.current;
    const strip = button?.parentElement;
    if (button && strip) strip.scrollLeft = button.offsetLeft - (strip.clientWidth-button.offsetWidth)/2;
  },[selectedDate,activeDayIndex,dayChoices.length,watchOnly,ids.length]);
  const emptyWatchlist = watchOnly && !ids.length;
  const resetFilters = () => { setSearchOpen(false); setParams({}, {replace:true}); };

  return <section>
    <div className="page-heading games-heading" aria-busy={refreshing}>
      <h2 className="page-title">{watchOnly?'Watchlist':'Games'}</h2>
      {!emptyWatchlist && <button className="icon-button" aria-label={showSearch ? 'Close and clear team search' : 'Find a team'} aria-expanded={showSearch} aria-controls="game-search"
        onClick={()=>{
          if (showSearch) { filter({q:undefined}); setSearchOpen(false); }
          else { setSearchOpen(true); requestAnimationFrame(()=>searchInput.current?.focus()); }
        }}><Icon name="search"/></button>}
      <button className="icon-button" aria-label={refreshing ? "Refreshing…" : "Refresh"} title="Reload saved games" onClick={reload} disabled={refreshing}><Icon name="refresh"/></button>
    </div>
    {watchOnly && <div className="watch-tools">
      <Link to="/feed?watch=1"><Icon name="bell"/> My updates</Link>
      <details><summary>Manage alerts</summary><PushSettings/></details>
    </div>}
    {!emptyWatchlist && <>
      <input id="game-search" ref={searchInput} hidden={!showSearch} type="search" placeholder="Find a team" aria-label="Find a team"
        value={search} onChange={e=>filter({q:e.target.value})}/>
      <div className="sport-tabs" aria-label="Filter by sport">{LEAGUES.map(item=><button key={item} className={'chip '+((!league&&item==='all')||league===item?'active':'')} aria-pressed={(!league&&item==='all')||league===item} onClick={()=>filter({league:item==='all'?undefined:item})}>{item==='all'?'All sports':leagueShort(item)}</button>)}</div>
      <div className="day-strip" role="group" aria-label="Game date (ET)">
        {dayChoices.map(date=>{
          const active = date===selectedDate;
          const label = !date ? 'All upcoming' : date===today ? 'Today' :
            new Intl.DateTimeFormat('en-US',{weekday:'short',month:'short',day:'numeric',timeZone:'UTC'}).format(new Date(date+'T12:00:00Z'));
          return <button key={date || 'all'} data-date={date} ref={active ? selectedDay : undefined} aria-pressed={active}
            onClick={()=>filter({date:date||undefined,when:date?undefined:'upcoming'})}>{label}</button>;
        })}
      </div>
      <div className="slate-tools">
        <label><input type="checkbox" checked={onlyResearch} onChange={()=>filter({research:onlyResearch?undefined:'1'})}/>Web reports only</label>
        <Link to="/picks">Picks →</Link>
      </div>
    </>}
    {error&&<div className="notice warn" role="alert">{data?'Showing previously loaded games. ':''}{error} <button className="chip" onClick={reload}>Retry</button></div>}
    {!data&&!error&&<Skeleton/>}
    {data&&<>
      {!data.demoFixtures&&<MarketNotice status={data.marketUpdates}/>}
      {data.demoFixtures&&<div className="notice warn">Sample data — not real games or offers.</div>}
      {emptyWatchlist ? <div className="panel"><h3>Follow a matchup</h3><p>Tap the bookmark on any game to keep it here.</p><Link to="/games">Browse games →</Link></div>
        : !games.length && <div className="panel" role="status">
          <p>{search || onlyResearch ? 'No games match these filters.' : watchOnly ? 'No upcoming followed games match this view.' :
            groups.length && groups.every(g=>g.scheduleCoverage?.officialComplete) ? 'No games listed for this date.' : 'No saved games in this view. The schedule may be incomplete.'}</p>
          <button className="chip" onClick={resetFilters}>Reset filters</button>{' '}
          <Link to="/games?when=upcoming">All upcoming games →</Link>
        </div>}


      {visibleGroups.map(group=><section className="league-block" key={group.league}>
        <div className="league-head"><h2>{group.title} <span className="count-label">{group.games.length}</span></h2></div>
        {['stale','refresh_failed'].includes(group.coverage.marketSnapshotStatus) &&
          <p className="meta warn market-warning">{coverageCaption(group.coverage.marketSnapshotStatus,group.coverage.marketSnapshotAt)}</p>}
        {group.scheduleCoverage && group.scheduleCoverage.state!=='fresh' && <p className="meta warn">Schedule {group.scheduleCoverage.state.replaceAll('_',' ')} · games may be missing</p>}

        <div className="cards">{group.games.map(game=><GameCard key={game.decisionKey} game={game} enabled={verified && data.recommendationsEnabled && data.marketUpdates==='scheduled' && !data.demoFixtures &&
          !duplicates.has(watchId(game.league,game.eventId)) &&
          group.marketSnapshotStatus==='saved' && group.coverage.marketSnapshotStatus==='saved'}/>)}</div>
      </section>)}
      {!emptyWatchlist && <details className="coverage-details">
        <summary>Schedule and odds coverage · Dates ET</summary>
        <p>Reload shows saved data. Prices may have changed.</p>
        {groups.map(g=><p key={g.league}><strong>{g.title}</strong> · {coverageCaption(g.coverage.marketSnapshotStatus,g.coverage.marketSnapshotAt)}<br/>
          {g.scheduleCoverage?.officialComplete ? 'Schedule confirmed' : 'Schedule may be incomplete'}
          {g.scheduleCoverage?.observedDays?.length ? ' · '+g.scheduleCoverage.observedDays.length+'/7 days checked' : ''}
        </p>)}
      </details>}
    </>}
  </section>;
}


function PicksBoard({games,enabled,now,league,filter}: {
  games:Game[]; enabled:boolean; now:number; league:string; filter:(value:string)=>void;
}) {
  const picks=rankedPicks(games,enabled,Date.now());
  useExpiry(Math.min(...picks.map(p=>Math.min(p.captured+quoteLifetime+1,Date.parse(p.game.kickoff)))));
  const listed=new Set(picks.map(p=>watchId(p.game.league,p.game.eventId)));
  const upcoming=games.filter(g=>!g.sample&&!g.scheduleOnly&&!g.scheduleChanged&&!listed.has(watchId(g.league,g.eventId)))
    .sort((a,b)=>Date.parse(a.kickoff)-Date.parse(b.kickoff));
  const list=league==='all'?'/games':'/games?league='+league;
  const state={slatePath:'/picks',slateSearch:league==='all'?'':'?league='+league};
  return <div className="stack picks-board">
    <div className="sport-tabs" aria-label="Filter picks by sport">{LEAGUES.map(item=>
      <button key={item} className={'chip '+(league===item?'active':'')} aria-pressed={league===item}
        onClick={()=>filter(item)}>{item==='all'?'All sports':leagueShort(item)}</button>)}</div>
    {picks.length>0 ? <>
      <p className="meta">Plays first, then leans. Each group is sorted by estimated cover probability.</p>
      {picks.map(({game,summary,confidence,captured,risk})=><article className="panel" key={watchId(game.league,game.eventId)}>
        <div className="card-top"><span className="eyebrow">{leagueShort(game.league)} · {formatKickoff(game.kickoff)}</span>
          <WatchButton league={game.league} eventId={game.eventId}/></div>
        <p>{game.away} at {game.home}</p>
        <div className={'pick-panel pick-'+summary.status}><strong className="pick-title">{summary.title}</strong>
          <span className="pick-price">{summary.price} · {relativeAge(new Date(captured).toISOString(),now)}</span>
          <span>Estimated cover probability · {(confidence*100).toFixed(1)}%</span></div>
        <h3>Why this side</h3><p>{summary.detail}</p>
        <h3>What could change it</h3><p>{risk}</p>
        <Link className="card-cta" to={'/games/'+game.league+'/'+encodeURIComponent(game.eventId)} state={state}>View matchup →</Link>
      </article>)}
    </> : <section className="panel picks-empty">
      <p className="eyebrow">Today · Eastern time</p>
      <h3>No published picks</h3>
      <p>{!games.length?'No upcoming games listed for this filter today.':enabled?
        'No upcoming game has a qualifying recommendation at a current price.':
        'Juju is testing forecasts against actual results. Picks stay private until each league and market passes review.'}</p>
      <Link className="chip" to="/performance">View results →</Link>
    </section>}
    <div className="slate-caption"><h3>Upcoming research</h3><Link to={list}>All games →</Link></div>
    {upcoming.length>0 && <section className="panel research-queue">
      <p className="meta">By start time · Research only</p>
      {upcoming.map(g=><Link key={watchId(g.league,g.eventId)} to={'/games/'+g.league+'/'+encodeURIComponent(g.eventId)} state={state}>
        <span className="eyebrow">{leagueShort(g.league)} · {formatKickoff(g.kickoff)}</span>
        <strong>{g.away} at {g.home}</strong>
        {hasWebReport(g) || g.brief?.move?.detail ?
          <span>{hasWebReport(g)?g.brief?.web?.detail:g.brief?.move?.detail}</span> :
          <span className="meta">{seasonSummary(g) || coverageLabel(g)}</span>}
        {researchTiming(g,now)&&<small>{researchTiming(g,now)}</small>}
      </Link>)}
    </section>}
  </div>;
}

// Preserve saved schedule filters from before Today became the landing page.
function HomePage({legacyDiscover=false}:{legacyDiscover?:boolean}) {
  const [params] = useSearchParams();
  if (legacyDiscover) {
    const sport = params.get('league');
    return <Navigate replace to={sport && LEAGUES.includes(sport as League) ? '/?sport='+sport : '/'}/>;
  }
  if (['league','when','date','q','watch','research'].some(key=>params.has(key))) {
    return <Navigate replace to={'/games?'+params.toString()}/>;
  }
  return <DiscoverPage/>;
}

function DiscoverPage({picks=false}:{picks?:boolean}) {
  const {data,setData}=useContext(SlateCache);
  const {ids}=useContext(WatchContext);
  const [params,setParams]=useSearchParams();
  const raw=params.get(picks?'league':'sport');
  const league=LEAGUES.includes(raw as League)?raw:'all';
  const [error,setError]=useState('');
  const [now,setNow]=useState(Date.now);
  const [refreshing,setRefreshing]=useState(false);
  const [verified,setVerified]=useState(false);
  const active=useRef(false);
  const pending=useRef(false);
  const reload=useCallback(async()=>{
    if(pending.current)return;
    pending.current=true;setRefreshing(true);setError('');
    try {const result=await loadSlateSummary();if(active.current){setData(result);setNow(Date.now());setVerified(true);}}
    catch(e){if(active.current){setVerified(false);if([401,403].includes((e as {status?:number}).status || 0))setData(null);setError(e instanceof Error?e.message:'Unable to load saved research.');}}
    finally{pending.current=false;if(active.current)setRefreshing(false);}
  },[setData]);
  useEffect(()=>{
    active.current=true;
    const timer=window.setTimeout(reload,0);
    const poll=window.setInterval(()=>{if(!document.hidden)void reload();},60_000);
    return()=>{active.current=false;window.clearTimeout(timer);window.clearInterval(poll);};
  },[reload]);
  useEffect(()=>{
    const timer=window.setInterval(()=>setNow(Date.now()), 30_000);
    return ()=>window.clearInterval(timer);
  },[]);
  const today=dateKey(new Date(now).toISOString());
  const groups=Object.values(data?.leagues || {}).filter(g=>league==='all'||g.league===league);
  const todayGames=groups.flatMap(g=>g.games).filter(g=>!g.sample&&Number.isFinite(Date.parse(g.kickoff))&&Date.parse(g.kickoff)>now&&dateKey(g.kickoff)===today);
  const stale=groups.some(g=>g.games.length && (g.marketSnapshotStatus!=='saved'||g.coverage.marketSnapshotStatus!=='saved'));
  const enabled=verified && data?.recommendationsEnabled===true && data.marketUpdates==='scheduled' && !data.demoFixtures && !stale;
  const asOf=Date.now();
  const ranked=rankedPicks(todayGames,enabled && !picks,asOf);
  useExpiry(Math.min(...ranked.map(p=>Math.min(p.captured+quoteLifetime+1,Date.parse(p.game.kickoff)))));
  if (picks) return <section>
    <div className="page-heading"><h2 className="page-title">Picks</h2>
      <button className="chip refresh-button" onClick={reload} disabled={refreshing}>{refreshing?'Refreshing…':'Refresh'}</button></div>
    {error?<p className="notice warn" role="alert">Could not verify current picks. Refresh to try again.</p>:
      !data||!verified?<Skeleton/>:<>
        <MarketNotice status={data.marketUpdates}/>
        <PicksBoard games={todayGames} enabled={enabled}
          now={now} league={league || 'all'} filter={item=>setParams(item==='all'?{}:{league:item},{replace:true})}/>
      </>}
  </section>;
  const suffix=league==='all'?'':'?league='+league;
  const sections=todaySections(todayGames,ids,asOf,today,enabled,ranked);
  const count=sections.reduce((total,section)=>total+section.games.length,0);
  const date=new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',weekday:'short',month:'short',day:'numeric'}).format(now);
  return <section className="discover-page with-briefs">
    <div className="page-heading games-heading">
      <h2 className="page-title">Today</h2>
      <span className="meta">{date} · ET</span>
      <button className="icon-button" aria-label={refreshing?'Refreshing…':'Refresh'} title="Reload saved games" onClick={reload} disabled={refreshing}><Icon name="refresh"/></button>
    </div>
    <div className="sport-tabs" aria-label="Filter today by sport">{LEAGUES.map(item=>
      <button key={item} className={'chip '+(league===item?'active':'')} aria-pressed={league===item}
        onClick={()=>setParams(item==='all'?{}:{sport:item},{replace:true})}>{item==='all'?'All sports':leagueShort(item)}</button>)}</div>
    {error&&<div className="notice warn" role="alert">{data?'Showing previously loaded research. ':''}{error} <button className="chip" onClick={reload}>Retry</button></div>}
    {!data&&!error&&<Skeleton/>}
    {data&&<>
      <div className="today-summary today-index">
        <Link to={'/games'+suffix}>{todayGames.length} upcoming {todayGames.length===1?'game':'games'} →</Link>
        <Link to={'/picks'+suffix}>{ranked.length ? 'View all picks ('+ranked.length+')' :
          !verified ? 'Picks' : enabled ? 'No qualifying picks' : 'No published picks'} →</Link>
      </div>
      {data.demoFixtures&&<p className="notice warn">Sample games are excluded from Today.</p>}
      <MarketNotice status={data.marketUpdates}/>
      {stale&&<p className="notice warn">Some saved prices are out of date. Check current odds before relying on them.</p>}
      {!count && <div className="panel">
        <h3>No upcoming games listed for today</h3>
        <p>{league==='all'?'The schedule may be incomplete. Check the next dates for more games.':'Try another sport or check the next dates.'}</p>
        <Link to={'/games?when=upcoming'+(league==='all'?'':'&league='+league)}>Browse upcoming games →</Link>
      </div>}
      {sections.map(({title,games,published})=><section key={title} className={'today-group'+(published?' today-ranked':'')}>
        <h3>{title}<span className="group-count">{games.length}</span></h3>
        <div className="cards discover-cards">{games.map(game=>
          <div key={watchId(game.league,game.eventId)} className="discover-result">
            <GameCard game={game} enabled={published} today/>
          </div>)}</div>
      </section>)}
      <div className="today-summary"><Link to="/feed">Research updates →</Link><Link to="/watchlist">Watchlist →</Link></div>
    </>}
  </section>;
}

function MetricValue({value,scale,decimals,suffix}: {value:number;scale:number;decimals:number;suffix?:string}) {
  const width=scale>0?Math.min(50,Math.abs(value)/scale*50):0;
  return <div role="cell" className="comparison-value"><strong>{value.toFixed(decimals)}{suffix}</strong><span className="metric-track" aria-hidden="true"><span className="metric-fill" style={{left:`${value<0?50-width:50}%`,width:`${width}%`}}/></span></div>;
}
function MatchupComparison({game}: {game:Game}) {
  const rows=matchupComparisons(game);
  if (!rows.length) return null;
  return <section className="panel matchup-comparison">
    <h3>Team comparison</h3>
      <p className="meta">Saved source metrics · shared zero baseline per row. Not predicted outcomes.</p>
      <div className="comparison-table" role="table" aria-label="Saved team statistics">
        <div className="comparison-row comparison-head" role="row"><span role="columnheader">{game.away}</span><span role="columnheader">Metric</span><span role="columnheader">{game.home}</span></div>
        {rows.map(r=><div key={r.label} className="comparison-row" role="row">
          <MetricValue value={r.away} scale={Math.max(Math.abs(r.away),Math.abs(r.home))} decimals={r.decimals} suffix={r.suffix}/>
          <span role="cell">{r.label}<small title={formatKickoff(r.observedAt)}>{relativeAge(r.observedAt)} · <a href={r.sourceUrl} target="_blank" rel="noreferrer">Source</a></small></span>
          <MetricValue value={r.home} scale={Math.max(Math.abs(r.away),Math.abs(r.home))} decimals={r.decimals} suffix={r.suffix}/>
        </div>)}
      </div>
  </section>;
}


function TeamHistoryPanel({game}: {game:Game}) {
  const [period,setPeriod]=useState<'5'|'10'|'season'>('5');
  const [latest,setLatest]=useState(false);
  const both=game.archiveHistory && game.teamHistory?.state==='available';
  const history=latest && both ? game.teamHistory : game.archiveHistory || game.teamHistory;
  if(game.sample)return null;
  const groups=history?.teams;
  const getRows=(side:'away'|'home')=>(groups?.[side]?.games || []).filter(r=>Number.isFinite(r.points)&&Number.isFinite(r.allowed)&&r.points>=0&&r.allowed>=0);
  const filtered=(side:'away'|'home')=>getRows(side).slice(0,period==='season'?undefined:Number(period));
  if (!getRows('away').length && !getRows('home').length && !both) return null;
  const away=filtered('away'),home=filtered('home');
  const max=Math.max(1,...[...away,...home].flatMap(r=>[r.points,r.allowed]));
  const record=(rows:typeof away,key:'ats'|'totalResult',first:string,second:string)=>{
    const counts=[first,second,'push'].map(value=>rows.filter(r=>r[key]===value).length);
    const known=counts.reduce((sum,n)=>sum+n,0);
    return known?counts.join('–')+' ('+known+'/'+rows.length+')':'—';
  };
  const wins=(rows:typeof away)=>rows.length?rows.filter(r=>r.points>r.allowed).length+'–'+rows.filter(r=>r.points<r.allowed).length:'—';
  const hasSpread=[...away,...home].some(r=>r.ats);
  const hasTotal=[...away,...home].some(r=>r.totalResult);
  const formatAverage=(rows:typeof away,key:'points'|'allowed')=>rows.length?(rows.reduce((total,r)=>total+r[key],0)/rows.length).toFixed(1):'—';
  return <section className="panel history-panel" aria-label="Recent team results">
    <h3>Recent team results</h3>
    {both&&<div className="history-period" aria-label="Results source">
      <button type="button" className={'chip '+(!latest?'active':'')} aria-pressed={!latest} onClick={()=>setLatest(false)}>Season archive</button>
      <button type="button" className={'chip '+(latest?'active':'')} aria-pressed={latest} onClick={()=>setLatest(true)}>Other saved finals</button>
    </div>}
    {history?.state!=='available'||!groups?<p className="empty">No verified saved results are available for these teams. Historical coverage is still being built.</p>:<>
      <p className="meta">{game.league==='nfl'?history.season:`${history.season}–${(history.season||0)+1}`} season · {history.source} · {history.observedAt?relativeAge(history.observedAt):'Observation time unavailable'}. Saved results only; schedule completeness is unconfirmed.</p>
      <div className="history-period" aria-label="History timeframe">{(['5','10','season'] as const).map(p=><button key={p} type="button" className={'chip '+(p===period?'active':'')} aria-pressed={period===p} onClick={()=>setPeriod(p)}>{p==='season'?'Season saved':'Last '+p+' saved'}</button>)}</div>
      <div className="comparison-table history-summary" role="table" aria-label="Saved scoring averages">
        <div className="comparison-row comparison-head" role="row"><span role="columnheader">{game.away}</span><span role="columnheader">Metric</span><span role="columnheader">{game.home}</span></div>
        {game.league!=='nfl'&&<div className="comparison-row" role="row"><strong role="cell">{wins(away)}</strong><span role="cell">Wins–losses</span><strong role="cell">{wins(home)}</strong></div>}
        <div className="comparison-row" role="row"><strong role="cell">{away.length}</strong><span role="cell">Games shown</span><strong role="cell">{home.length}</strong></div>
        <div className="comparison-row" role="row"><strong role="cell">{formatAverage(away,'points')}</strong><span role="cell">Points scored / game</span><strong role="cell">{formatAverage(home,'points')}</strong></div>
        <div className="comparison-row" role="row"><strong role="cell">{formatAverage(away,'allowed')}</strong><span role="cell">Points allowed / game</span><strong role="cell">{formatAverage(home,'allowed')}</strong></div>
        {hasSpread&&<div className="comparison-row" role="row"><strong role="cell">{record(away,'ats','cover','loss')}</strong><span role="cell">ATS (W–L–P)</span><strong role="cell">{record(home,'ats','cover','loss')}</strong></div>}
        {hasTotal&&<div className="comparison-row" role="row"><strong role="cell">{record(away,'totalResult','over','under')}</strong><span role="cell">Totals (O–U–P)</span><strong role="cell">{record(home,'totalResult','over','under')}</strong></div>}
      </div>
      <p className="meta">Descriptive score history, not cover probability. {(hasSpread||hasTotal)?'Records use historical source lines only; parentheses show games with lines / saved games. Quote timing and sportsbook are unverified.':'Historical market lines are unavailable for this sample.'} {period==='season'?'Chart shows the latest 10 saved games; averages use all returned season results.':''}</p>
      <div className="history-legend"><span><i className="history-scored"/> Scored</span><span><i className="history-allowed"/> Allowed</span></div>
      <div className="history-grid">{(['away','home'] as const).map(side=>{
        const rows=side==='away'?away:home;
        return <section key={side} className="history-team"><h4>{game[side]}</h4>{!rows.length?<p className="empty">No matching saved results.</p>:<ul className="history-games">{rows.slice(0,10).map(r=><li key={r.eventId}>
          <div className="history-opponent"><span>{r.opponent}</span><small>{new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',timeZone:'America/New_York'}).format(new Date(r.kickoff))}</small></div>
          <div className="history-bar-row"><span>Scored</span><div className="history-track" aria-hidden="true"><i className="history-scored" style={{width:`${r.points/max*100}%`}}/></div><strong>{r.points}</strong></div>
          <div className="history-bar-row"><span>Allowed</span><div className="history-track" aria-hidden="true"><i className="history-allowed" style={{width:`${r.allowed/max*100}%`}}/></div><strong>{r.allowed}</strong></div>
          {(r.ats||r.totalResult)&&<p className="meta">{r.ats&&`ATS ${formatLine(r.historicalSpread)} · ${r.ats}`}{r.ats&&r.totalResult?' | ':''}{r.totalResult&&`Total ${r.historicalTotal} · ${r.totalResult}`}</p>}
        </li>)}</ul>}</section>;
      })}</div>
      {history.sourceUrl?.startsWith('https://')&&<Sources urls={[history.sourceUrl]}/>}
    </>}
  </section>;
}

const resultDate = new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',timeZone:'America/New_York'});
const todayTime=new Intl.DateTimeFormat('en-US',{hour:'numeric',minute:'2-digit',timeZone:'America/New_York'});

function MatchupLink({game,children}:{game:Game;children:React.ReactNode}) {
  const location = useLocation();
  const returnTo = useContext(ReturnContext);
  const link = useRef<HTMLAnchorElement>(null);
  const id = watchId(game.league, game.eventId);
  const path = location.pathname + location.search;
  useLayoutEffect(()=>{
    const scroll = returnTo?.take(path,id);
    if (scroll === undefined) return;
    link.current?.focus({preventScroll:true});
    window.scrollTo(0,scroll);
  },[returnTo,path,id]);
  return <Link className="game-card-link" ref={link} onClick={event=>{
      if (returnTo && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey)
        returnTo.remember({path, id, scroll:window.scrollY});
    }} to={`/games/${game.league}/${game.eventId}`} state={{slateSearch:location.search,slatePath:location.pathname}}>{children}</Link>;
}

// Keep the return URL reactive without rebuilding team rows on every search keystroke.
const GameCard=memo(function GameCard({ game, enabled, today=false }: { game: Game; enabled: boolean; today?:boolean }) {
  const timing = researchTiming(game);
  const highlight = game.scheduleOnly || game.scheduleChanged ? null : hasWebReport(game) ? game.brief?.web : game.brief?.move;
  const season = seasonSummary(game);
  const showForm = !season && !game.scheduleChanged && !game.scheduleOnly && !highlight && !game.publishPicks && !!formRecord(game,'away') && !!formRecord(game,'home');
  const decision = pickSummary(game,enabled);
  useExpiry(decision.captured===undefined ? NaN : Math.min(Date.parse(game.kickoff),decision.captured+quoteLifetime+1));
  const movedBook=game.brief?.move?.observed?.bookKey;
  const book=decision.price ? game.pick?.bookKey :
    latestBookQuote(game,movedBook) ? movedBook : game.featuredOffer?.bookKey;
  const original=game.scheduleChanged ? [] : (game.offers || []).filter(o=>o.bookKey===book);
  const latest=latestBookQuote(game,book);
  const baseline=game.brief?.move?.original;
  const prior=original.find(o=>o.selection===latest?.selection) ??
    (baseline?.bookKey===book && baseline?.selection===latest?.selection ? baseline : undefined);
  const updated=latest && (!prior || latest.time>Date.parse(prior.capturedAt || game.savedAt)) ? latest : undefined;
  const offers=updated ? [updated] : original;
  const saved=updated?.capturedAt || original.find(o=>o.selection===game.pick?.selection && decision.price)?.capturedAt || game.featuredOffer?.capturedAt || game.savedAt;
  const market = game.currentMarket?.state==='observed' ? game.currentMarket : game.marketAnalysis;
  const line = today && !updated && !game.scheduleOnly && !highlight && !showForm && market?.state==='observed' ? market.consensus : null;
  const move = today && !game.scheduleChanged && !game.scheduleOnly ? game.brief?.move : null;
  return <article className="game-card">
    <div className="card-top"><p className="eyebrow">{leagueShort(game.league)} · {today ? todayTime.format(new Date(game.kickoff))+' ET' : formatKickoff(game.kickoff)}</p><WatchButton league={game.league} eventId={game.eventId}/></div>
    <MatchupLink game={game}>

    {showForm && <small className="form-label">Last 5 archived games · W–L through date shown</small>}
    {([ 'away', 'home' ] as const).map(side => { const team=game[side]; const offer = offers.find(o => o.selection === team); return <div key={team} className="team-row"><Team name={team} league={game.league}/>{showForm&&<span className="form-record">{formRecord(game,side)}<small>{game.archiveForm&&resultDate.format(new Date(game.archiveForm[side].through))}</small></span>}{!game.scheduleOnly&&!game.scheduleChanged&&<span className="team-price">{formatLine(offer?.line)} <small>{formatOdds(offer?.odds)}</small></span>}</div>; })}
    {updated && prior && !game.brief?.move && (prior.line!==updated.line || prior.odds!==updated.odds) &&
      <p className="meta">{updated.selection} · Was {formatLine(prior.line)} ({formatOdds(prior.odds)}) → {formatLine(updated.line)} ({formatOdds(updated.odds)})</p>}
    {decision.status==='play' || decision.status==='lean' || decision.status==='pass' ?
      <PickPanel game={game} enabled={enabled} compact={!today}/> : highlight ? <div className="card-highlight">
      <span className="thesis-line">{highlight.detail}</span>
      {move && highlight.kind==='web' && <span className="today-move">{move.detail} · {relativeAge(move.observedAt)}</span>}
      <small>{highlight.kind==='web'?'AI summary':'Market observation'} · {relativeAge(highlight.observedAt)} · No published pick</small>
    </div> : season ? <div className="card-highlight">
      <span className="thesis-line">{season}</span>
      <small>hoopR · Season stats only</small>
    </div> : showForm ? <small className="meta">hoopR · No published pick</small> :
      <div className="game-status"><VerdictBadge game={game}/><span>{game.scheduleOnly ? 'Not evaluated · Awaiting odds' : decision.title}</span></div>}
    {line && !enabled && Number.isFinite(line.firstSavedLine) && Number.isFinite(line.currentLine) && line.firstSavedLine!==line.currentLine &&
      <span className="today-move">{market?.selection || game.home} spread · {formatLine(line.firstSavedLine)} → {formatLine(line.currentLine)}</span>}
    {timing && (!highlight || game.researchGap) && <p className="meta card-timing">{timing}</p>}
    <div className="quote-row">
      <p className="meta saved-label" title={formatKickoff(saved)}>{game.scheduleChanged ? 'Schedule updated' : game.scheduleOnly ? game.scheduleSource || 'Schedule saved' : bookLabel(book)+(updated?' · Latest saved':' · Original quote')} · {relativeAge(saved)}</p>
      <span className="card-cta"><span className="sr-only">View </span>{hasResearch(game)?'Research':'Matchup'} →</span>
    </div>
    </MatchupLink></article>;
});

function BriefDetail({read, onMarket}: {read:ReturnType<typeof matchupRead>;onMarket?:(book:string)=>void}) {
  const {lead,move,takeaway,risk,next,nextSource}=read;
  const book=move?.observed.bookKey;
  if(!takeaway && !risk && !next) return null;
  return <section className="brief-detail" aria-label="Saved matchup findings">
    {takeaway && <header>
      <p className="read-label">Key takeaway</p>
      <h1>{takeaway}</h1>
      {lead && <>
        <p className="meta">AI summary{lead.at?' · '+relativeAge(lead.at):''} · Not independently verified</p>
        <Sources urls={lead.urls}/>
      </>}
    </header>}
    {(risk || next) && <dl className="read-checks">
      {risk && <div className="read-risk"><dt>Key risk</dt><dd>{risk}</dd></div>}
      {next && <div><dt>What to watch</dt><dd>{next}{nextSource && <Sources urls={[nextSource]}/>}</dd></div>}
    </dl>}
    {move && <div className="read-move">
      <p className="read-label">{move.kind==='spread'?'Spread change':'Price change'} · {relativeAge(move.observedAt)}</p>
      {move.detail!==takeaway && <p>{move.detail}</p>}
      <strong>{bookLabel(book)} · {formatLine(move.original.line)} ({formatOdds(move.original.odds)}) → {formatLine(move.observed.line)} ({formatOdds(move.observed.odds)})</strong>
      {move.meaning && <p className="meta">{move.meaning}</p>}
      <div className="brief-actions">
        {onMarket && book
          ? <button className="chip" onClick={()=>onMarket(book)}>Line history</button>
          : <span className="meta">No saved history for this sportsbook.</span>}
        <Sources urls={[move.sourceUrl]}/>
      </div>
    </div>}
  </section>;
}

function ResearchContext({read,game}:{read:ReturnType<typeof matchupRead>;game:Game}) {
  const citations=game.reasoning?.citations || [];
  const links=citations.filter(item=>sourceLink(item.sourceUrl)).filter(item=>
    !read.lead?.urls.includes(item.sourceUrl) && item.sourceUrl!==read.move?.sourceUrl);
  const items=(facts:typeof read.more)=>facts.map(item=><div className="read-fact" key={item.detail}>
    <strong>{item.label}</strong>
    <p>{item.detail}</p>
    {item.at && <small>{formatKickoff(item.at)}</small>}
    <Sources urls={item.urls}/>
  </div>);
  return <>
    {(read.more.length>0 || read.context || links.length>0) && <section className="panel read-evidence">
      <h3>Supporting evidence</h3>
      {!!read.more.length && <><p className="meta">AI summaries · Not independently verified</p>{items(read.more)}</>}
      {read.context && <p>{read.context}</p>}
      {links.map((citation,index)=><div className="read-fact" key={index}>
        {citation.claim!==read.context && citation.claim!==read.takeaway && <p>{citation.claim}</p>}
        {citation.observedAt && <small>{formatKickoff(citation.observedAt)}</small>}
        <Sources urls={[citation.sourceUrl]}/>
      </div>)}
    </section>}
    {!!read.earlier.length && <details className="panel read-evidence">
      <summary>Earlier report · Out of date</summary>
      <p className="meta">These AI summaries may no longer apply. Check the linked sources for updates.</p>
      {items(read.earlier)}
    </details>}
  </>;
}

function GamePage() {
  useLayoutEffect(()=>{ window.scrollTo(0,0); },[]);
  const { league, eventId } = useParams();
  return <GameDetail key={`${league}:${eventId}`} league={league} eventId={eventId}/>;
}

const researchTabs = ['overview', 'market', 'evidence'] as const;
type ResearchTab = typeof researchTabs[number];

function GameDetail({league, eventId}: {league?: string; eventId?: string}) {
  const location = useLocation();
  const backLabel = location.state?.slatePath === '/feed' ? 'Updates' : location.state?.slatePath === '/watchlist' ? 'Watchlist' :
    location.state?.slatePath === '/' ? 'Today' : location.state?.slatePath === '/picks' ? 'Picks' : 'Games';
  const backTo = (location.state?.slatePath === "/feed" ? "/feed" : location.state?.slatePath === "/picks" ? "/picks" : location.state?.slatePath === "/watchlist" ? "/watchlist" : location.state?.slatePath === "/" ? "/" : "/games") + (typeof location.state?.slateSearch === "string" && location.state.slateSearch.startsWith("?") ? location.state.slateSearch : location.state?.slatePath ? "" : `?league=${league || "all"}`);
  const [game, setGame] = useState<Game | null>(null);
  const [error, setError] = useState('');
  const [retry,setRetry] = useState(0);
  useEffect(() => {
    let active = true;
    if (league && eventId) loadGame(league as League, eventId).then(data => { if (active) setGame(data); }).catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [league, eventId,retry]);
  if (error) return <><Link className="back" to={backTo}>← {backLabel}</Link><p className="bad" role="alert">{error}</p><button className="chip" onClick={()=>{setError('');setRetry(n=>n+1);}}>Retry</button></>;
  if (!game) return <Skeleton count={2}/>;
  return <MatchupDetails game={game} backTo={backTo} backLabel={backLabel}/>;
}

export function MatchupDetails({game,backTo,backLabel}: {game:Game;backTo:string;backLabel:string}) {
  const [tab, setTab] = useState<ResearchTab>('overview');
  const [selectedBook, setSelectedBook] = useState<string>();
  const focusTab = (id:ResearchTab) => {
    setTab(id);
    requestAnimationFrame(() => document.getElementById('tab-' + id)?.focus());
  };
  const [askOpen, setAskOpen] = useState(false);
  if (game.scheduleOnly) return <article>
    <Link className="back" to={backTo}>← {backLabel}</Link>
    {!game.sample&&<MarketNotice status={game.marketUpdates}/>}
    <section className="hero">
      <p className="eyebrow">{leagueTitle(game.league)} · {formatKickoff(game.kickoff)}</p>
      <div className="matchup-hero"><Team name={game.away} league={game.league}/><span className="muted">AT</span><Team name={game.home} league={game.league}/></div><WatchButton league={game.league} eventId={game.eventId}/>
      <PickPanel game={game} compact/>
      {game.scheduleChanged && <p role="status">The matchup listing changed. Earlier prices and research are hidden until the new listing is verified.</p>}
      <p>{game.scheduleSource ? `Fixture listed by ${game.scheduleSource}.` : 'Schedule verified.'} No verified matchup briefing or current quote is shown yet.</p>
      <p className="muted">Schedule checked {formatKickoff(game.savedAt)}.</p>
      {game.sourceUrl && <Sources urls={[game.sourceUrl]}/>}
    </section>
    {game.scheduleContext && <section className="hero">
      <h2>Season form</h2>
      {game.scheduleContext.teams.map(t => <div key={t.team}>
        <h3>{t.team}</h3>
        <p>{t.netRating > 0 ? '+' : ''}{t.netRating.toFixed(1)} points per 100 possessions vs. opponents · {t.pace.toFixed(1)} estimated possessions per game</p>
        <p className="muted">{t.games} games through {formatKickoff(t.lastStart)}</p>
      </div>)}
      {game.scheduleContext.teams.length === 1 && <p>Comparable data for the other team is unavailable.</p>}
      <p className="muted">Includes overtime. These averages do not adjust for opponent strength.</p>
      <Sources urls={[game.scheduleContext.sourceUrl]}/>
    </section>}
    <TeamHistoryPanel game={game}/>
  </article>;
  const market = game.currentMarket?.state === 'observed' ? game.currentMarket : game.marketAnalysis;
  const citedBook = game.brief?.move?.observed.bookKey;
  const hasHistory = market?.state === 'observed' && citedBook && market.books?.[citedBook];
  const availability = (game.evidence || []).filter(e => e.kind === 'availability');
  const timing = researchTiming(game);
  const read = matchupRead(game);
  const latest=latestBookQuote(game,game.brief?.move?.observed?.bookKey) ?? latestBookQuote(game,game.featuredOffer?.bookKey);
  const original=game.offers?.find(o=>o.bookKey===latest?.bookKey && o.selection===latest?.selection);
  return <article>
    <Link className="back" to={backTo}>← {backLabel}</Link>
    {!game.sample&&<MarketNotice status={game.marketUpdates}/>}
    <section className="hero">
      <div className="card-top"><p className="eyebrow">{leagueTitle(game.league)} · {formatKickoff(game.kickoff)}</p><WatchButton league={game.league} eventId={game.eventId}/></div>
      <div className="matchup-hero"><Team name={game.away} league={game.league}/><span className="muted">AT</span><Team name={game.home} league={game.league}/></div>
      <OwnerForecast game={game}/>
      {latest && <p className="line-summary">
        <strong>{latest.selection} {formatLine(latest.line)} ({formatOdds(latest.odds)})</strong>
        {' · '}{bookLabel(latest.bookKey)} · Latest saved {relativeAge(latest.capturedAt)}
        {original && latest.time>Date.parse(original.capturedAt || game.savedAt) &&
          (original.line!==latest.line || original.odds!==latest.odds) &&
          <> · Was {formatLine(original.line)} ({formatOdds(original.odds)})</>}
      </p>}
      <BriefDetail read={read} onMarket={hasHistory ? book=>{
        setSelectedBook(book);
        focusTab('market');
      } : undefined}/>
      {game.seasonComparison && seasonSummary(game) && <section className="season-pair">
        <h3>Season comparison</h3>
        <p>{seasonSummary(game)}</p>
        {(['away','home'] as const).map(side=>{
          const t=game.seasonComparison![side];
          return <div key={side} className="stat-row">
            <div><strong>{game[side]}</strong><p className="meta">{t.games} games through {formatKickoff(t.through)}</p></div>
            <div>{t.adjustedNet>0?'+':''}{t.adjustedNet.toFixed(1)} margin<p className="meta">{t.pace.toFixed(1)} possessions/game</p></div>
          </div>;
        })}
        <p className="meta">Margin adjusts for opponent strength and uses 100 possessions. Pace includes overtime. These stats exclude lineup updates.</p>
        <Sources urls={[game.seasonComparison.sourceUrl]}/>
      </section>}
      {timing && <p className="meta">{timing}</p>}
      {!!read.earlier.length && <p className="meta">The previous web report is out of date. See Overview for the earlier sources.</p>}
      {!timing && !read.takeaway && !read.earlier.length && <p className="meta">No web report available for this matchup.</p>}
      {!read.move && market?.state==='observed' && market.consensus && <p className="line-summary">
        {market?.selection || game.home} spread · First saved {formatLine(market.consensus.firstSavedLine)} → Latest saved {formatLine(market.consensus.currentLine)}
      </p>}
      <button className="chip ask-toggle" type="button" aria-expanded={askOpen} onClick={() => setAskOpen(!askOpen)}>{askOpen ? 'Close Ask Juju' : 'Ask Juju about this game'}</button>
    </section>
    {askOpen && <AskPanel key={game.decisionKey} league={game.league} eventId={game.eventId}/>}
    <div className="tabs" role="tablist" aria-label="Matchup research">
      {researchTabs.map((id, index) => <button key={id} role="tab" aria-selected={tab===id}
        aria-controls={`panel-${id}`} id={`tab-${id}`} tabIndex={tab===id ? 0 : -1}
        className={tab===id ? 'active' : ''} onClick={() => setTab(id)}
        onKeyDown={event=>{
          const count = researchTabs.length;
          const next = event.key === 'ArrowRight' ? (index+1)%count
            : event.key === 'ArrowLeft' ? (index+count-1)%count
            : event.key === 'Home' ? 0 : event.key === 'End' ? count-1 : null;
          if (next !== null) {
            event.preventDefault();
            focusTab(researchTabs[next]);
          }
        }}>{id[0].toUpperCase()+id.slice(1)}</button>)}
    </div>
    <div role="tabpanel" id="panel-overview" hidden={tab!=='overview'} tabIndex={0} aria-labelledby="tab-overview">
      {tab === 'overview' && <div className="stack">
        <ResearchContext game={game} read={read}/>
        {(!!availability.length || (game.league!=='nba' && !!game.latestReeval?.availability?.length)) && <section className="panel"><h3>Player availability</h3>
          {game.league==='nba' && typeof availability[0]?.observedAt==='string' && <p className="meta">Official NBA report · {formatKickoff(availability[0].observedAt)}</p>}
          {availability.length ? <ul className="evidence-list">{availability.map((item,i) => <li key={i}>{String(item.detail || item.kind)}<Sources urls={typeof item.sourceUrl === 'string' ? [item.sourceUrl] : []}/></li>)}</ul> : <p className="empty">No verified player availability to show. Missing reports do not mean healthy.</p>}{game.league!=='nba' && !!game.latestReeval?.availability?.length && <><h4>At last recheck</h4><p className="meta">Saved update, not a current status guarantee.</p><ul className="evidence-list">{game.latestReeval.availability.map((item,i) => <li key={i}>{item.detail}<Sources urls={item.sourceUrl ? [item.sourceUrl] : []}/></li>)}</ul></>}</section>}
        <MatchupComparison game={game}/>
        <TeamHistoryPanel game={game}/>
        <details className="panel"><summary>Research activity</summary><ol className="activity-list"><li><strong>Snapshot saved</strong><small>{formatKickoff(game.savedAt)} · {coverageLabel(game)}</small></li>{game.latestReeval?.at && <li><strong>Research rechecked</strong><small>{formatKickoff(game.latestReeval.at)} · {game.latestReeval.trigger?.replaceAll('_',' ') || 'Saved recheck'}</small></li>}{game.nextCheck?.detail && <li><strong>{game.nextCheck.status === 'resolved' ? 'Follow-up resolved' : game.nextCheck.status==='closed' ? 'Follow-up closed' : 'Research follow-up'}</strong><small>{game.nextCheck.detail}</small></li>}</ol></details>
      </div>}
    </div>
    <div role="tabpanel" id="panel-market" hidden={tab!=='market'} tabIndex={0} aria-labelledby="tab-market">
      {tab === 'market' && <div className="stack">
        <MarketPanel market={market} team={market?.selection || game.home} selected={selectedBook ?? citedBook} setSelected={setSelectedBook}/>
        <section className="panel"><h3>Original saved offers</h3><p className="meta">These quotes are preserved for evaluation; they may no longer be available.</p><ul className="book-list">{game.offers.map((offer,i) => <li key={i}>{formatOffer(offer)}</li>)}</ul></section>
      </div>}
    </div>
    <div role="tabpanel" id="panel-evidence" hidden={tab!=='evidence'} tabIndex={0} aria-labelledby="tab-evidence">
      {tab === 'evidence' && <div className="stack">
        <section className="panel"><h3>Research coverage</h3>{(game.matchupDepth?.factors || []).map(f => <div className="stat-row" key={f.id}><span>{f.id.replaceAll('_',' ')}<small className="factor-detail">{f.detail}</small></span><strong>{f.status}</strong></div>)}{(game.gaps || []).length > 0 && <ul>{game.gaps?.map((gap,i) => <li key={i}>{gap}</li>)}</ul>}</section>
        <section className="panel"><h3>Sources linked to the briefing</h3>{(game.reasoning?.citations || []).map((cite,i) => <div key={i} className="evidence-item"><p>{cite.claim}</p>{cite.observedAt&&<p className="meta">Observed {formatKickoff(cite.observedAt)}</p>}<Sources urls={[cite.sourceUrl]}/></div>)}{(game.writeup || []).map(block => <div className="evidence-item" key={block.title}><strong>{block.title}</strong><p>{block.text}</p><Sources urls={block.sources}/></div>)}</section>
        <details className="panel"><summary>Research process</summary><ol className="trace">{game.researchTrace?.steps.map(step => <li key={step.id}>{step.title} · {step.status}</li>)}</ol>{game.lessons?.map((lesson,i) => <p key={i}>{lesson.lesson}</p>)}</details>
      </div>}
    </div>
  </article>;
}

function FeedPage() {
  const [filter,setFilter] = useState('all');
  const [attempt,setAttempt] = useState(0);
  const [params,setParams]=useSearchParams();
  const watched=params.get('watch')==='1';
  const [slate,setSlate]=useState<SlateResponse|null>(null);
  const [partial,setPartial]=useState(false);
  const [now,setNow]=useState(Date.now);
  useEffect(()=>{
    if(!watched){setSlate(null);return;}
    let active=true;
    const refresh=()=>loadSlateSummary().then(value=>{
      if(active){setSlate(value);setPartial(false);setNow(Date.now());}
    }).catch(()=>{if(active){setSlate(null);setPartial(true);}});
    void refresh();
    const poll=setInterval(()=>{if(!document.hidden)void refresh();},60000);
    const clock=setInterval(()=>setNow(Date.now()),15000);
    return ()=>{active=false;clearInterval(poll);clearInterval(clock);};
  },[watched,attempt]);
  const {ids} = useContext(WatchContext);
  const [data, setData] = useState<FeedResponse | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active=true;
    const refresh=()=>loadFeed().then(result=>{
      if(active){setData(result);setError('');}
    }).catch((err:Error)=>{if(active){setData(null);setError(err.message);}});
    void refresh();
    const poll=setInterval(()=>{if(!document.hidden)void refresh();},60000);
    return()=>{active=false;clearInterval(poll);};
  }, [attempt]);
  if (error) return <div role="alert"><p className="bad">{error}</p><button className="chip" onClick={()=>{setError('');setAttempt(n=>n+1);}}>Retry</button></div>;
  if (!data) return <Skeleton/>;
  const events=(watched?watchUpdates(data.events,slate,ids,now):data.events).filter(e=>filter==='all'||e.league===filter);
  return (
    <section>
      <h2 className="page-title">Updates</h2>
      <p className="page-copy">{watched?'Saved updates for games you follow.':'Saved market changes, player availability and research rechecks.'}</p>
      {watched && partial && <p role="status">Could not check current reports and picks. <button className="chip" onClick={()=>setAttempt(n=>n+1)}>Retry</button></p>}
      <div className="filters">{LEAGUES.map(item=><button key={item} className={`chip ${filter===item?'active':''}`} aria-pressed={filter===item} onClick={()=>setFilter(item)}>{item==='all'?'All sports':leagueShort(item)}</button>)}<button className={`chip ${watched?'active':''}`} aria-pressed={watched} onClick={()=>setParams(watched?{}:{watch:"1"},{replace:true})}>Watchlist only</button></div>
      {watched && !ids.length ? <p className="panel">Bookmark a matchup to see its updates here. <Link to="/games">Browse games →</Link></p> :
        events.length===0 && <p className="empty">No saved updates match this view.</p>}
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
            {event.league && event.eventId && <Link to={`/games/${event.league}/${event.eventId}`} state={{slatePath:"/feed",slateSearch:watched?"?watch=1":""}}>Open briefing</Link>}
          </article>
        ))}
      </div>
    </section>
  );
}

function AskPage() {
  const [params] = useSearchParams();
  const league = params.get('league');
  const eventId = params.get('event');
  const scoped = (league==='nfl'||league==='nba'||league==='ncaab')&&eventId;
  return (
    <section>
      <h2 className="page-title">Ask Juju</h2>
      <p className="page-copy">Ask about saved matchup research, line history and graded results. Demo picks are never used.</p>{scoped&&<p className="meta">Matchup conversation · <Link to={`/games/${league}/${encodeURIComponent(eventId!)}`}>View matchup</Link> · <Link to="/ask">All research</Link></p>}
      <AskPanel key={scoped?league+':'+eventId:'all'} league={scoped?league as League:undefined} eventId={scoped?eventId:undefined}/>
    </section>
  );
}

function AskPanel({ league, eventId }: { league?: League; eventId?: string }) {
  const [question, setQuestion] = useState('');
  const [asking, setAsking] = useState(false);
  const [turns, setTurns] = useState<{question:string; reply:AskResponse}[]>([]);
  const [memory,setMemory] = useState(false);
  const [loadedScope,setLoadedScope] = useState<string|null>(null);
  const [error, setError] = useState('');
  const navigate = useNavigate();
  const location = useLocation();
  const replyRef = useRef<HTMLDivElement | null>(null);
  const [slate,setSlate] = useState<SlateResponse|null>(null);
  const [context,setContext] = useState('');
  const [gameSearch,setGameSearch] = useState('');
  useEffect(()=>{if(!eventId)loadSlateSummary().then(setSlate).catch(()=>{});},[eventId]);
  const games = Object.values(slate?.leagues || {}).flatMap(g=>g.games).filter(g=>!g.sample);
  const filteredGames = games.filter(g=>!g.scheduleOnly&&(!gameSearch.trim()||(g.away+' '+g.home).toLowerCase().includes(gameSearch.toLowerCase())||watchId(g.league,g.eventId)===context));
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
    {!eventId && <><label className="context-select">Find a matchup<input type="search" value={gameSearch} onChange={e=>setGameSearch(e.target.value)} placeholder="Search teams"/></label><label className="context-select">Research context<select value={context} disabled={asking} onChange={e=>{setContext(e.target.value);setTurns([]);setError('');}}><option value="">All saved research</option>{filteredGames.map(g=><option key={watchId(g.league,g.eventId)} value={watchId(g.league,g.eventId)}>{g.away} at {g.home}</option>)}</select></label></>}
    <p className="meta">{memory&&!historyLoading?'Conversation saved to your account. Follow-up questions reuse matchup context, but answers rely on saved research.':'Each answer uses saved research. Conversation memory is unavailable for this session.'}</p>
    {historyLoading && <p role="status" className="muted">Loading conversation…</p>}
    {!historyLoading&&!visibleTurns.length && <div className="chat-intro"><h3>What would you like to explore?</h3><div className="prompt-grid">{prompts.map(q=><button key={q} className="prompt" disabled={asking} onClick={()=>submit(q)}>{q}<span aria-hidden="true">→</span></button>)}</div></div>}
    <div className="chat-turns" aria-live="polite">{visibleTurns.map((turn,i)=><div key={i} className="chat-turn"><p className="chat-question">{turn.question}</p><div className="chat-answer"><strong>Juju</strong><p>{turn.reply.answer}</p>{turn.reply.citations.length>0&&<div className="citation-list">{turn.reply.citations.map((c,j)=><div key={j}><span>{c.claim}</span>{c.observedAt&&<small>Observed {formatKickoff(c.observedAt)}</small>}<Sources urls={[c.sourceUrl]}/></div>)}</div>}</div></div>)}{asking&&<p role="status" className="muted">Checking saved research…</p>}<div ref={replyRef}/></div>
    <form onSubmit={e=>{e.preventDefault();submit(question);}} className="chat-form">
      <label><span className="sr-only">Question</span><textarea placeholder="Ask about saved research…" value={question} onChange={e=>setQuestion(e.target.value)} maxLength={2000}/></label>
      <div className="actions"><button type="submit" disabled={asking||historyLoading||!question.trim()}>{asking?'Researching…':'Send'}</button>{visibleTurns.length>0&&<button className="chip" type="button" disabled={asking||historyLoading} onClick={clear}>Clear conversation</button>}{eventId&&location.pathname!=='/ask'&&<button className="chip" type="button" onClick={()=>navigate('/ask?'+new URLSearchParams({league:league||'',event:eventId||''}))}>Open full Ask Juju</button>}</div>
      {error&&<p role="alert" className="bad">{error}</p>}
    </form>
  </section>;
}

function PushSettings() {
  const push=useContext(PushContext);
  const {ids}=useContext(WatchContext);
  if(!push)return null;
  return <section className="panel alert-prefs"><h3>Watchlist notifications</h3>
    <p>{ids.length ? 'Choose alerts for the '+ids.length+(ids.length===1?' game':' games')+' you follow on this device.' : 'Bookmark a game to receive updates on this device.'}</p>
    <fieldset disabled={push.busy}><legend>Alert types</legend>
      {(Object.keys(TOPICS) as Topic[]).map(topic=><label key={topic}>
        <input type="checkbox" checked={push.topics.includes(topic)} onChange={()=>push.toggleTopic(topic)}/>
        {TOPICS[topic]}
      </label>)}
    </fieldset>
    <p className="meta">Pick alerts require a published recommendation and a recent matching price. Private forecasts stay silent.</p>
    {push.syncFailed && <p role="alert">Changes haven’t synced. Previous alerts may still arrive. <button className="chip" onClick={push.retrySync}>Retry</button></p>}
    <p className="meta">{!push.supported?'Browser push is unavailable. On iPhone, add Juju to your Home Screen and open it there.':!push.loaded?'Checking push availability…':push.setupError?push.setupError:!push.configured?'Device notifications are unavailable. You can still view updates in your Watchlist.':push.enabled?(push.syncFailed?'Sync pending.':push.syncing?'Saving changes…':!push.topics.length?'Alerts muted.':'Enabled for this device.'):'Notifications are off.'}</p>
    <div className="actions">{push.enabled?<button className="chip" disabled={push.busy} onClick={push.disable}>Disable notifications</button>:<button disabled={!!push.setupError||!push.ready||push.busy||!push.configured||!push.topics.length} onClick={push.enable}>Enable notifications</button>}</div>
    {push.message&&<p className="muted" role="status">{push.message}</p>}
    <Link to="/feed?watch=1">View watchlist updates →</Link>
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
    let active=true;
    const failed=(err:Error)=>{if(active)setError(err.message);};
    loadPerformance().then(perf=>{if(active)setData(perf);}).catch(failed);
    loadLearning().then(lab=>{if(active)setLearning(lab);}).catch(failed);
    if(diagnostics)loadBankroll().then(cash=>{if(active)setBankroll(cash);}).catch(failed);
    return()=>{active=false;};
  }, [diagnostics]);
  if (!data || !learning || (diagnostics && !bankroll)) return <section>
    <h2 className="page-title">{diagnostics?'Settings and diagnostics':'Track record'}</h2>
    {diagnostics?<><PushSettings/><DataSettings/></>:data?<div className="slate-stats"><div><span>Graded matchups</span><strong>{Object.values(data.leagues).reduce((sum,l)=>sum+l.gradedDecisions,0)}</strong></div></div>:null}
    {!diagnostics && data?.forecastHistory && <ForecastRecord history={data.forecastHistory}/>}
    {error?<p className="bad" role="alert">Some diagnostics could not load. {error}</p>:<Skeleton/>}
  </section>;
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
      {data.forecastHistory ? <ForecastRecord history={data.forecastHistory}/> : <section className="panel"><div className="slate-caption"><h3>Private forecasts</h3><Link to="/picks">Picks →</Link></div>
        <p className="meta">Last 28 days · A game can have many quotes but only one forecast. Pick win rate and ROI require published picks.</p>
        {Object.values(learning.segments).map(({league,prospective:p})=><div key={league} className="stat-row">
          <span>{leagueShort(league)}</span><strong>{p ? (p.forecastedGames-p.pendingGrades)+' graded · '+p.pendingGrades+' pending · '+p.abstainedGames+' skipped' : 'Unavailable'}</strong>
        </div>)}
      </section>}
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
  const unique = [...new Set(urls.filter(sourceLink))];
  if (!unique.length) return <p className="muted">Source link unavailable.</p>;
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

