import { FormEvent, useEffect, useMemo, useRef, useState } from 'react';
import { Link, NavLink, Route, Routes, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  askJuju, authStatus, loadBankroll, loadFeed, loadGame, loadLearning, loadPerformance, loadSlate, login,
  promoteChallenger, rollbackChampion, saveBankroll,
} from './api';
import {
  coverageCaption, formatClv, formatKickoff, formatLine, formatOdds, formatOffer, formatUnits,
  leagueShort, leagueTitle, thesisHeadline, verdictKind,
} from './format';
import type {
  AskResponse, BankrollResponse, FeedResponse, Game, League, LearningResponse, PerformanceResponse, SlateResponse,
} from './types';

const LEAGUES: Array<League | 'all'> = ['all', 'nfl', 'nba', 'ncaab'];
const NAV = [
  { to: '/', label: 'Slate', glyph: '◇', end: true },
  { to: '/feed', label: 'Feed', glyph: '◉', end: false },
  { to: '/ask', label: 'Ask', glyph: '✎', end: false },
  { to: '/performance', label: 'Lab', glyph: '↗', end: false },
];

export default function App() {
  return (
    <div className="shell">
      <header className="topbar">
        <div>
          <h1 className="brand">juju<span>.</span></h1>
          <p className="kicker">Pregame research for NFL, NBA, and men's college basketball. Public picks stay gated.</p>
        </div>
        <LoginBox />
      </header>
      <nav className="desktop-nav" aria-label="Primary">
        {NAV.map((item) => (
          <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => (isActive ? 'active' : '')}>
            {item.label === 'Slate' ? "Today's slate" : item.label === 'Feed' ? 'Agent Feed' : item.label === 'Ask' ? 'Ask Juju' : 'Learning Lab'}
          </NavLink>
        ))}
      </nav>
      <Routes>
        <Route path="/" element={<SlatePage />} />
        <Route path="/games/:league/:eventId" element={<GamePage />} />
        <Route path="/feed" element={<FeedPage />} />
        <Route path="/ask" element={<AskPage />} />
        <Route path="/performance" element={<LearningPage />} />
      </Routes>
      <nav className="bottom-nav" aria-label="Primary">
        {NAV.map((item) => (
          <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => (isActive ? 'active' : '')}>
            <span className="glyph" aria-hidden="true">{item.glyph}</span>
            {item.label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}

function LoginBox() {
  const [enabled, setEnabled] = useState(false);
  const [hosted, setHosted] = useState(false);
  const [viewer, setViewer] = useState('');
  const [username, setUsername] = useState('alex');
  const [password, setPassword] = useState('');
  const [message, setMessage] = useState('');
  useEffect(() => {
    authStatus().then((status) => {
      setEnabled(status.loginEnabled);
      setHosted(Boolean(status.hostedSignIn));
      setViewer(status.viewerName || '');
    }).catch(() => setEnabled(false));
  }, []);
  if (viewer) return <p className="session">{`Signed in as ${viewer}`}</p>;
  if (hosted) return <p className="session">Private session</p>;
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

function VerdictBadge({ game }: { game: Pick<Game, 'verdictLabel' | 'researchStance' | 'shadowLeanStatus' | 'pick' | 'scheduleOnly'> }) {
  if (game.scheduleOnly) return <span className="badge pass">Scheduled</span>;
  if (game.pick?.tier === 'NOT_EVALUATED') return <span className="badge pass">Research only</span>;
  const kind = game.pick?.tier === 'PLAY' || game.pick?.tier === 'LEAN' || game.pick?.tier === 'PASS'
    ? game.pick.tier
    : verdictKind(game.verdictLabel, game.researchStance?.label, game.shadowLeanStatus);
  return <span className={`badge ${kind.toLowerCase()}`}>{kind}</span>;
}

function LeaguePill({ league }: { league?: string }) {
  if (!league) return null;
  return <span className="pill league">{leagueShort(league)}</span>;
}

function easternDate(value: string) {
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date(value));
  const get = (key: string) => parts.find((part) => part.type === key)?.value || '';
  return `${get('year')}-${get('month')}-${get('day')}`;
}

function SlatePage() {
  const [params, setParams] = useSearchParams();
  const league = (params.get('league') as League | null) || undefined;
  const playsOnly = params.get('view') === 'plays';
  const selectedDate = params.get('date');
  const [data, setData] = useState<SlateResponse | null>(null);
  const [error, setError] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [refreshNote, setRefreshNote] = useState('');
  useEffect(() => {
    let active = true;
    setError('');
    const load = () => loadSlate(league).then((slate) => {
      if (active) {
        setData(slate);
        setError('');
      }
    }).catch((err: Error) => {
      if (active) setError(err.message);
    });
    void load();
    // Refresh the saved read model only. External collection belongs to the worker.
    const timer = window.setInterval(load, 60_000);
    return () => { active = false; window.clearInterval(timer); };
  }, [league]);
  async function onRefresh() {
    setRefreshing(true);
    setRefreshNote('');
    try {
      setData(await loadSlate(league));
      setError('');
      setRefreshNote('Showing the latest saved slate.');
    } catch (err) {
      setRefreshNote(err instanceof Error ? err.message : 'Refresh failed.');
    } finally {
      setRefreshing(false);
    }
  }
  const dateCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const group of Object.values(data?.leagues || {})) {
      for (const game of group.games) {
        const date = easternDate(game.kickoff);
        counts.set(date, (counts.get(date) || 0) + 1);
      }
    }
    return [...counts].sort(([a], [b]) => a.localeCompare(b));
  }, [data]);
  const activeDate = selectedDate && dateCounts.some(([date]) => date === selectedDate)
    ? selectedDate : dateCounts[0]?.[0];
  const groups = useMemo(() => {
    if (!data) return [];
    return Object.values(data.leagues).map((group) => ({
      ...group,
      games: group.games.filter((game) =>
        (!activeDate || easternDate(game.kickoff) === activeDate) &&
        (!playsOnly || (!game.scheduleOnly && (game.pick?.tier === 'PLAY' || game.pick?.tier === 'LEAN')))),
    }));
  }, [data, playsOnly, activeDate]);
  function setFilter(next: { league?: string; view?: string; date?: string }) {
    const merged = new URLSearchParams(params);
    if (next.league !== undefined) {
      if (next.league === 'all') merged.delete('league');
      else merged.set('league', next.league);
    }
    if (next.view !== undefined) {
      if (next.view === 'all') merged.delete('view');
      else merged.set('view', next.view);
    }
    if (next.date !== undefined) merged.set('date', next.date);
    setParams(merged);
  }
  return (
    <section>
      <h2 className="page-title">Upcoming games</h2>
      <p className="page-copy">Scan the matchup, the best saved price, and the cover read in one glance.</p>
      <div className="refresh-bar">
        <button type="button" onClick={onRefresh} disabled={refreshing}>{refreshing ? 'Refreshing…' : 'Refresh slate'}</button>
        <p className="meta">
          {data?.oddsQuota?.lastUpdatedAt ? `Last updated ${formatKickoff(data.oddsQuota.lastUpdatedAt)}` : 'No live odds snapshot yet.'}
        </p>
      </div>
      {refreshNote && <p className="muted">{refreshNote}</p>}
      <div className="filters">
        {LEAGUES.map((item) => (
          <button key={item} className={`chip ${(!league && item === 'all') || league === item ? 'active' : ''}`}
            onClick={() => setFilter({ league: item })}>
            {item === 'all' ? 'All' : leagueShort(item)}
          </button>
        ))}
        <button className={`chip ${playsOnly ? 'active' : ''}`} onClick={() => setFilter({ view: playsOnly ? 'all' : 'plays' })}>
          Plays
        </button>
      </div>
      {dateCounts.length > 0 && <div className="filters" aria-label="Game dates">
        {dateCounts.map(([date, count]) => <button key={date} className={`chip ${date === activeDate ? 'active' : ''}`} onClick={() => setFilter({ date })}>
          {new Intl.DateTimeFormat('en-US', { weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC' }).format(new Date(`${date}T12:00:00Z`))} · {count}
        </button>)}
      </div>}
      {error && <p className="bad">{error}</p>}
      {!data && !error && <p className="muted">Loading frozen research…</p>}
      {data && <div className={`notice ${data.demoFixtures ? 'warn' : ''}`}>{data.message}</div>}
      {data && <p className="meta">{data.webResearch?.detail || (data.webResearch?.state === 'ready' ? 'Research will appear after the next scheduled update.' : data.webResearch?.state === 'live' ? 'Live web research is saved.' : 'Live web research is unavailable.')}</p>}
      {data && (
        <section className="panel">
          <h3>Validated picks</h3>
          {Object.values(data.leagues).flatMap((group) => group.games).filter((game) => game.pick?.tier === 'PLAY' || game.pick?.tier === 'LEAN').length === 0
            ? <p className="empty">No validated picks for this slate yet.</p>
            : Object.values(data.leagues).flatMap((group) => group.games).filter((game) => game.pick?.tier === 'PLAY' || game.pick?.tier === 'LEAN').map((game) => (
              <p key={game.decisionKey}><Link to={`/games/${game.league}/${game.eventId}`}>{game.pick?.label}</Link> · {game.away} at {game.home}</p>
            ))}
        </section>
      )}
      {data?.exposure?.warnings?.length ? <p className="warn">{data.exposure.warnings.join(' ')}</p> : null}
      {groups.map((group) => (
        <section className="league-block" key={group.league}>
          <div className="league-head">
            <h2>{group.title}</h2>
            <p className="meta">{coverageCaption(group.coverage.marketSnapshotStatus, group.coverage.marketSnapshotAt)}</p>
          </div>
          {group.games.length === 0 && <p className="empty">{playsOnly ? 'No unpublished plays or leans on this filter.' : 'No verified games for this date yet.'}</p>}
          <div className="cards">
            {group.games.map((game) => <GameCard key={game.decisionKey} game={game} />)}
          </div>
        </section>
      ))}
    </section>
  );
}

function GameCard({ game }: { game: Game }) {
  const offer = game.featuredOffer;
  return (
    <Link className="game-card" to={`/games/${game.league}/${game.eventId}`}>
      <div className="card-top">
        <div>
          <p className="eyebrow">{leagueShort(game.league)} · {formatKickoff(game.kickoff)}</p>
          <h3 className="matchup">{game.away} <span className="at">at</span> {game.home}</h3>
        </div>
        <VerdictBadge game={game} />
      </div>
      {game.scheduleOnly ? <p className="meta">Odds and analysis not available yet.</p> : <>
      <div className="card-line">
        <p className="selection">{offer?.selection || 'Saved side'} {formatLine(offer?.line)}</p>
        <p className="quote">{formatOdds(offer?.odds)}</p>
      </div>
      <p className="meta">{offer?.bookKey || 'book unlisted'} · {formatUnits(game.sizing?.units)}</p>
      {game.sharpFair?.state === 'observed' && <p className="meta">Pinnacle market price {game.sharpFair.fairHomeLine ?? 'n/a'} · market-implied {Math.round((game.sharpFair.fairHomeProb || 0) * 100)}%</p>}
      {game.pick && game.pick.tier !== 'NOT_EVALUATED' && <p className="meta">{game.pick.bookKey || 'book unlisted'} {formatLine(game.pick.line)} ({formatOdds(game.pick.odds)}) · research only</p>}
      <p className="thesis-line">{thesisHeadline([game.pick?.why, game.thesis?.bull, game.reasoning?.thesis, game.verdictLabel])}</p></>}
    </Link>
  );
}

function GamePage() {
  const { league, eventId } = useParams();
  const [game, setGame] = useState<Game | null>(null);
  const [error, setError] = useState('');
  const [tab, setTab] = useState<'overview' | 'trace' | 'thesis' | 'market' | 'ask'>('overview');
  useEffect(() => {
    if (!league || !eventId) return;
    loadGame(league as League, eventId).then(setGame).catch((err: Error) => setError(err.message));
  }, [league, eventId]);
  if (error) return <p className="bad">{error}</p>;
  if (!game) return <p className="muted">Loading briefing…</p>;
  if (game.scheduleOnly) return <article>
    <Link className="back" to="/">← Upcoming games</Link>
    <section className="hero">
      <p className="eyebrow">{leagueTitle(game.league)} · {formatKickoff(game.kickoff)}</p>
      <h1>{game.away} <span className="at">at</span> {game.home}</h1>
      <VerdictBadge game={game} />
      <p>{game.scheduleSource ? 'Fixture listed by the market data provider.' : 'Schedule verified.'} Current odds and analysis are not available yet.</p>
      <p className="muted">Schedule checked {formatKickoff(game.savedAt)}.</p>
      {game.sourceUrl && <Sources urls={[game.sourceUrl]} />}
    </section>
  </article>;
  const reasoning = game.reasoning;
  const thesis = game.thesis;
  const market = game.currentMarket?.state === 'observed' ? game.currentMarket : game.marketAnalysis;
  const offer = game.featuredOffer;
  return (
    <article>
      <Link className="back" to="/">← Today's slate</Link>
      <section className="hero">
        <div className="card-top">
          <p className="eyebrow">{leagueTitle(game.league)} · {formatKickoff(game.kickoff)}</p>
          <VerdictBadge game={game} />
        </div>
        <h1>{game.away} <span className="at">at</span> {game.home}</h1>
        <p className="page-copy">{thesisHeadline([game.verdictLabel, thesis?.bull, reasoning?.thesis, thesis?.stanceReason])}</p>
        <div className="hero-metrics">
          <div className="metric"><span>Best saved price</span><strong>{offer?.selection || 'Side'} {formatLine(offer?.line)} ({formatOdds(offer?.odds)})</strong></div>
          <div className="metric"><span>Book</span><strong>{offer?.bookKey || 'unlisted'}</strong></div>
          <div className="metric"><span>Pinnacle market price</span><strong>{game.sharpFair?.state === 'observed' ? `${game.sharpFair.fairHomeLine ?? 'n/a'} · ${Math.round((game.sharpFair.fairHomeProb || 0) * 100)}%` : 'Unavailable'}</strong></div>
          <div className="metric"><span>Suggested size</span><strong>{game.sizing?.units == null ? '—' : `${game.sizing.units.toFixed(2)} units`}</strong></div>
          <div className="metric"><span>Model confidence</span><strong>Not validated</strong></div>
        </div>
        <p className="muted">Saved {formatKickoff(game.savedAt)}. Shadow lean: {game.shadowLeanStatus || 'not_evaluated'} · unpublished.</p>
      </section>
      <div className="tabs" role="tablist">
          {([
          ['overview', 'Overview'],
          ['trace', 'Trace'],
          ['thesis', 'Thesis'],
          ['market', 'Market'],
          ['ask', 'Ask'],
        ] as const).map(([id, label]) => (
          <button key={id} role="tab" className={tab === id ? 'active' : ''} onClick={() => setTab(id)}>{label}</button>
        ))}
      </div>
      {tab === 'overview' && (
        <div className="stack">
          <section className="panel">
            <h3>Why this read</h3>
            <p>{game.pick?.label || game.verdictLabel}</p>
            <p>{game.pick?.why}</p>
            <p className="muted">{game.pick?.countercase}</p>
            <p className="muted">{game.sizing?.detail || game.sizing?.note || 'Uncalibrated edge sizes to 0 units.'}</p>
            {game.sizing?.correlatedWarning && <p className="warn">{game.sizing.correlatedWarning}</p>}
          </section>
          <section className="panel">
            <h3>Live web research</h3>
            <p className="meta">{game.webResearch?.state === 'live' ? 'Live web research' : 'Live web research unavailable'}</p>
            <p>{game.webResearch?.summary || 'Live web research is unavailable.'}</p>
            <Sources urls={game.pick?.sources || game.webResearch?.sources || []} />
          </section>
          <section className="panel">
            <h3>Open follow-up</h3>
            <p>{game.nextCheck?.detail || 'No open next_check is stored.'}</p>
            <p className="meta">Status: {game.nextCheck?.status || 'open'}</p>
            {game.latestReeval?.diff && (
              <p className="pill delta">{game.latestReeval.diff.previousStance} → {game.latestReeval.diff.currentStance}</p>
            )}
          </section>
          <section className="panel">
            <h3>Injuries and lineup notes</h3>
            {(game.evidence || []).length === 0 && <p className="empty">No verified availability rows. Missing reports do not mean healthy.</p>}
            <ul>{(game.evidence || []).map((item, index) => <li key={index}>{String(item.detail || item.kind)}</li>)}</ul>
          </section>
          {(game.lessons || []).length > 0 && (
            <section className="panel">
              <h3>Relevant past lessons</h3>
              <ul>{game.lessons?.map((lesson, index) => <li key={index}>{lesson.classification}: {lesson.lesson}</li>)}</ul>
            </section>
          )}
        </div>
      )}
      {tab === 'trace' && (
        <section className="panel">
          <h3>Research trace</h3>
          <ol className="trace">
            {(game.researchTrace?.steps || []).map((step) => (
              <li key={step.id}><strong>{step.title}</strong> · {step.status}</li>
            ))}
          </ol>
          {(game.matchupDepth?.factors || []).map((factor) => (
            <p key={factor.id}><strong>{factor.id}</strong>: {factor.status}. {factor.detail}</p>
          ))}
        </section>
      )}
      {tab === 'thesis' && (
        <div className="stack">
          {thesis && (
            <>
              <section className="panel"><h3>Bull case</h3><p>{thesis.bull}</p></section>
              <section className="panel"><h3>Bear case</h3><p>{thesis.bear}</p></section>
              <section className="panel"><h3>Devil's advocate</h3><p>{thesis.devilsAdvocate}</p></section>
              <section className="panel">
                <h3>Invalidation triggers</h3>
                <ul>{thesis.invalidationTriggers.map((item) => <li key={item.id}>{item.condition} ({item.flips})</li>)}</ul>
              </section>
            </>
          )}
          {!thesis && reasoning && (
            <>
              <section className="panel"><h3>Thesis</h3><p>{reasoning.thesis}</p></section>
              <section className="panel"><h3>Strongest countercase</h3><p>{reasoning.countercase}</p></section>
              <section className="panel">
                <h3>What would change this read</h3>
                <ul>{reasoning.invalidators.map((item) => <li key={item}>{item}</li>)}</ul>
              </section>
            </>
          )}
          {(game.writeup || []).filter((block) => !['What changed', "What's missing", 'What’s missing'].includes(block.title)).map((block) => (
            <section className="panel" key={block.title}>
              <h3>{block.title}</h3>
              <p>{block.text}</p>
              <Sources urls={block.sources} />
            </section>
          ))}
        </div>
      )}
      {tab === 'market' && (
        <div className="stack">
          <section className="panel">
            <h3>Line movement and books</h3>
            {market?.state === 'observed' ? (
              <>
                <p className="num">First saved consensus {formatLine(market.consensus?.firstSavedLine)} · latest saved {formatLine(market.consensus?.currentLine)}</p>
                <p className="meta">Latest saved quotes can differ from the frozen offer. First saved is not claimed as the true opener.</p>
                <p className="meta">Best saved price: {market.bestPrice?.bookKey} {formatLine(market.bestPrice?.line)} ({formatOdds(market.bestPrice?.odds)})</p>
                <p className="meta">Steam: {market.steam?.detected ? 'detected' : 'not verified'} · Key numbers crossed: {(market.keyNumbers?.crossed || []).join(', ') || 'none'}</p>
                <p className="muted">{market.reverseLineMovement?.detail}</p>
                <ul className="book-list">{Object.entries(market.books || {}).map(([book, info]) => (
                  <li key={book}><span>{book}</span><span>{formatLine(info.firstSaved?.line)} → {formatLine(info.latestSaved?.line)} ({formatOdds(info.latestSaved?.odds)})</span></li>
                ))}</ul>
              </>
            ) : <p className="empty">{market?.detail || 'No verified saved quotes for a book comparison.'}</p>}
          </section>
          <section className="panel">
            <h3>Exact saved offers</h3>
            <ul className="book-list">{game.offers.map((row, index) => <li key={index}><span>{formatOffer(row)}</span></li>)}</ul>
          </section>
          {game.basketballResearch && (
            <section className="panel">
              <h3>Basketball research</h3>
              {Object.entries(game.basketballResearch).map(([key, value]) => (
                <p key={key}><strong>{key}</strong>: {value.status || 'recorded'} {value.detail || ''}</p>
              ))}
            </section>
          )}
          <section className="panel">
            <h3>Sources</h3>
            <Sources urls={[game.sourceUrl, ...(reasoning?.citations.map((c) => c.sourceUrl) || [])].filter(Boolean) as string[]} />
          </section>
        </div>
      )}
      {tab === 'ask' && <AskPanel league={game.league} eventId={game.eventId} />}
    </article>
  );
}

function FeedPage() {
  const [data, setData] = useState<FeedResponse | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    loadFeed().then(setData).catch((err: Error) => setError(err.message));
  }, []);
  if (error) return <p className="bad">{error}</p>;
  if (!data) return <p className="muted">Loading agent feed…</p>;
  return (
    <section>
      <h2 className="page-title">Agent Feed</h2>
      <p className="page-copy">Line moves, injury flips, thesis changes, and scheduled re-checks. Missing events are not a quiet slate.</p>
      {data.events.length === 0 && <p className="empty">No agent-feed events are stored yet. Run the worker to monitor frozen games.</p>}
      <div className="feed-list">
        {data.events.map((event, index) => (
          <article className="alert-card" key={`${event.savedAt}-${index}`}>
            <div className="alert-top">
              <div className="actions" style={{ marginTop: 0 }}>
                <span className="badge pass">{event.kind}</span>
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
  const [question, setQuestion] = useState(eventId ? 'Why did you pass?' : 'How has Juju done on NBA dogs?');
  const [reply, setReply] = useState<AskResponse | null>(null);
  const [error, setError] = useState('');
  const navigate = useNavigate();
  const replyRef = useRef<HTMLDivElement | null>(null);
  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError('');
    try {
      const next = await askJuju(question, league, eventId);
      setReply(next);
      queueMicrotask(() => replyRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ask failed');
    }
  }
  return (
    <form onSubmit={onSubmit} className="panel">
      <h3>Ask Juju</h3>
      {reply && (
        <div className="notice" ref={replyRef}>
          <p>{reply.answer}</p>
          {reply.citations.length > 0 && <Sources urls={reply.citations.map((c) => c.sourceUrl)} />}
        </div>
      )}
      <label>
        Question
        <textarea value={question} onChange={(e) => setQuestion(e.target.value)} />
      </label>
      <div className="actions">
        <button type="submit">Ask</button>
        {eventId && <button type="button" className="chip" onClick={() => setQuestion('What if the spread moves to -5.5?')}>Stress-test -5.5</button>}
        {eventId && <button type="button" className="chip" onClick={() => navigate('/ask')}>Open full Ask Juju</button>}
      </div>
      {error && <p className="bad">{error}</p>}
    </form>
  );
}

function LearningPage() {
  const [data, setData] = useState<PerformanceResponse | null>(null);
  const [learning, setLearning] = useState<LearningResponse | null>(null);
  const [bankroll, setBankroll] = useState<BankrollResponse | null>(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [bankrollMessage, setBankrollMessage] = useState('');
  useEffect(() => {
    Promise.all([loadPerformance(), loadLearning(), loadBankroll()])
      .then(([perf, lab, cash]) => {
        setData(perf);
        setLearning(lab);
        setBankroll(cash);
      })
      .catch((err: Error) => setError(err.message));
  }, []);
  if (error) return <p className="bad">{error}</p>;
  if (!data || !learning || !bankroll) return <p className="muted">Loading graded record…</p>;
  const graded = Object.values(learning.segments).reduce((sum, league) => sum + league.gradedOffers, 0);
  const clvValues = Object.values(learning.segments).map((league) => league.meanClv).filter((value): value is number => value != null);
  const meanClv = clvValues.length ? clvValues.reduce((sum, value) => sum + value, 0) / clvValues.length : null;
  async function onPromote() {
    setMessage('');
    try {
      await promoteChallenger(learning!.headToHead.challenger.version);
      setMessage('Challenger promoted.');
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Promotion blocked by sample-size guardrails.');
    }
  }
  async function onRollback() {
    setMessage('');
    try {
      await rollbackChampion();
      setMessage('Champion rolled back.');
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Rollback unavailable.');
    }
  }
  async function onBankroll(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const saved = await saveBankroll({
      bankroll: Number(form.get('bankroll')),
      unitSize: Number(form.get('unitSize')),
      kellyFraction: Number(form.get('kellyFraction')),
      maxDailyUnits: Number(form.get('maxDailyUnits')),
    });
    setBankroll(saved);
    setBankrollMessage('Bankroll settings saved.');
  }
  return (
    <section>
      <h2 className="page-title">Learning Lab</h2>
      <p className="page-copy">Graded research only. Promotion stays blocked until the challenger beats the champion on enough samples.</p>
      <div className="kpi-strip">
        <div className="kpi"><span>Graded offers</span><strong>{graded}</strong></div>
        <div className="kpi"><span>Mean CLV</span><strong className={`clv ${meanClv == null ? '' : meanClv >= 0 ? 'pos' : 'neg'}`}>{formatClv(meanClv)}</strong></div>
        <div className="kpi"><span>Worker</span><strong>{data.ops.worker?.status || 'not_run'}</strong></div>
        <div className="kpi"><span>Health</span><strong>{data.ops.healthy ? 'Current' : 'Gaps'}</strong></div>
      </div>
      <section className="panel">
        <h2>Agent health</h2>
        <p className={data.ops.healthy ? 'muted' : 'warn'}>{data.ops.healthy ? 'Feed and grading receipts are current.' : 'Coverage gaps are listed below. A failed or unrun worker is not a quiet slate.'}</p>
        <ul>{data.ops.alerts.map((alert, index) => <li key={index}>{alert.detail}</li>)}</ul>
      </section>
      <section className="panel">
        <h2>Champion vs shadow challenger</h2>
        <div className="compare">
          <ModelCard title="Champion" model={learning.headToHead.champion} />
          <ModelCard title="Shadow challenger" model={learning.headToHead.challenger} />
        </div>
        <p className="meta">Promotion eligible: {String(learning.headToHead.promotionEligible)} · minimum samples {learning.headToHead.minSamples}. Guardrails block promotion on noise.</p>
        <div className="actions">
          <button type="button" onClick={onPromote}>Promote challenger</button>
          <button type="button" className="chip" onClick={onRollback}>Rollback champion</button>
        </div>
        {message && <p className="warn">{message}</p>}
      </section>
      {Object.values(learning.segments).map((league) => (
        <section className="panel" key={league.league}>
          <div className="league-head">
            <h2>{leagueTitle(league.league)}</h2>
            <LeaguePill league={league.league} />
          </div>
          <div className="stat-row"><span>Graded offers</span><strong>{league.gradedOffers}</strong></div>
          <div className="stat-row"><span>Win rate</span><strong>{fmtPct(league.winRate)}</strong></div>
          <div className="stat-row"><span>CLV</span><strong className={`clv ${league.meanClv == null ? '' : league.meanClv >= 0 ? 'pos' : 'neg'}`}>{formatClv(league.meanClv)}</strong></div>
          <div className="stat-row"><span>ROI</span><strong>{fmt(league.roi)}</strong></div>
          <p className="meta">Brier {fmt(league.calibration?.brier ?? null)} · calibration samples {league.calibration?.samples ?? 0}</p>
        </section>
      ))}
      <section className="panel">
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
      </section>
      <section className="panel">
        <h2>Bankroll discipline</h2>
        <form onSubmit={onBankroll} className="grid">
          <label>Bankroll<input name="bankroll" type="number" defaultValue={bankroll.settings.bankroll} /></label>
          <label>Unit size<input name="unitSize" type="number" defaultValue={bankroll.settings.unitSize} /></label>
          <label>Kelly fraction<input name="kellyFraction" type="number" step="0.05" defaultValue={bankroll.settings.kellyFraction} /></label>
          <label>Max daily units<input name="maxDailyUnits" type="number" defaultValue={bankroll.settings.maxDailyUnits} /></label>
          <button type="submit">Save bankroll settings</button>
          {bankrollMessage && <p className="muted" role="status">{bankrollMessage}</p>}
        </form>
      </section>
      <section className="panel">
        <h2>Weekly miss review</h2>
        {!data.postmortem && <p className="empty">No weekly post-mortem has been written yet.</p>}
        {data.postmortem && <p>{data.postmortem.note}</p>}
        {data.proposal && (
          <>
            <p className="meta">Proposal {data.proposal.version} · {data.proposal.status} · auto-applied: {String(data.proposal.autoApplied)}</p>
            <ul>{(data.proposal.changes || []).map((change, index) => <li key={index}>{change.league}: {change.proposal}</li>)}</ul>
          </>
        )}
      </section>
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
  const unique = [...new Set(urls.filter((url) => url.startsWith('https://')))];
  if (!unique.length) return <p className="muted">No https source is attached.</p>;
  return (
    <p className="source">
      {unique.map((url) => <a key={url} href={url} target="_blank" rel="noreferrer">{url}</a>)}
    </p>
  );
}

function fmt(value: number | null | undefined): string {
  return value == null ? 'not recorded' : value.toFixed(3);
}

function fmtPct(value: number | null | undefined): string {
  return value == null ? 'not enough decided grades' : `${(value * 100).toFixed(1)}%`;
}
