import { FormEvent, useEffect, useMemo, useRef, useState } from 'react';
import { Link, NavLink, Route, Routes, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  askJuju, authStatus, loadBankroll, loadFeed, loadGame, loadLearning, loadPerformance, loadSlate, login,
  promoteChallenger, rollbackChampion, saveBankroll,
} from './api';
import { coverageCaption, formatKickoff, formatOffer, formatOfferPair, formatUnits, leagueTitle, stanceCaption } from './format';
import type {
  AskResponse, BankrollResponse, FeedResponse, Game, League, LearningResponse, PerformanceResponse, SlateResponse,
} from './types';

const LEAGUES: Array<League | 'all'> = ['all', 'nfl', 'nba', 'ncaab'];

export default function App() {
  return (
    <div className="shell">
      <header className="top">
        <div>
          <h1 className="brand">Juju</h1>
          <p className="kicker">Autonomous three-league research for NFL, NBA, and men's college basketball. Public picks stay gated.</p>
        </div>
        <LoginBox />
      </header>
      <nav>
        <NavLink to="/" end className={({ isActive }) => (isActive ? 'active' : '')}>Today's slate</NavLink>
        <NavLink to="/feed" className={({ isActive }) => (isActive ? 'active' : '')}>Agent Feed</NavLink>
        <NavLink to="/ask" className={({ isActive }) => (isActive ? 'active' : '')}>Ask Juju</NavLink>
        <NavLink to="/performance" className={({ isActive }) => (isActive ? 'active' : '')}>Learning Lab</NavLink>
      </nav>
      <Routes>
        <Route path="/" element={<SlatePage />} />
        <Route path="/games/:league/:eventId" element={<GamePage />} />
        <Route path="/feed" element={<FeedPage />} />
        <Route path="/ask" element={<AskPage />} />
        <Route path="/performance" element={<LearningPage />} />
      </Routes>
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
  if (hosted) return <p className="muted">{viewer ? `Signed in as ${viewer}` : 'Private Grok Build session'}</p>;
  if (!enabled) return <p className="muted">Local research session</p>;
  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    try {
      await login(username, password);
      setMessage('Signed in');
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

function SlatePage() {
  const [params, setParams] = useSearchParams();
  const league = (params.get('league') as League | null) || undefined;
  const [data, setData] = useState<SlateResponse | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    setError('');
    loadSlate(league).then(setData).catch((err: Error) => setError(err.message));
  }, [league]);
  const groups = useMemo(() => data ? Object.values(data.leagues) : [], [data]);
  return (
    <section>
      <div className="actions">
        {LEAGUES.map((item) => (
          <button key={item} className={`chip ${(!league && item === 'all') || league === item ? 'active' : ''}`}
            onClick={() => setParams(item === 'all' ? {} : { league: item })}>
            {item === 'all' ? 'All leagues' : leagueTitle(item)}
          </button>
        ))}
      </div>
      {error && <p className="bad">{error}</p>}
      {!data && !error && <p className="muted">Loading frozen research…</p>}
      {data && <p className={data.demoFixtures ? 'warn' : 'muted'}>{data.message}</p>}
      {data?.exposure?.warnings?.length ? <p className="warn">{data.exposure.warnings.join(' ')}</p> : null}
      {groups.map((group) => (
        <section className="panel" key={group.league}>
          <h2>{group.title}</h2>
          <p className="meta">{coverageCaption(group.coverage.marketSnapshotStatus, group.coverage.marketSnapshotAt)}</p>
          <p className="meta">{group.coverage.withVerifiedContext} sourced · {group.coverage.marketOnly} market-only</p>
          {group.games.length === 0 && <p className="empty">No frozen upcoming decisions. Missing coverage is not a pass.</p>}
          <div className="grid cards">
            {group.games.map((game) => (
              <Link className="card" key={game.decisionKey} to={`/games/${game.league}/${game.eventId}`}>
                <h3>{game.away} at {game.home}</h3>
                <p className="meta">{formatKickoff(game.kickoff)}</p>
                <p className="offer">{formatOfferPair(game.offers || [], game.featuredOffer).split('  ·  ').map((line) => <span key={line} style={{ display: 'block' }}>{line}</span>)}</p>
                <p className="verdict">{game.verdictLabel}</p>
                <p className="meta">{stanceCaption(game.researchStance?.label, game.sizing?.units)}</p>
                <p className="meta">Research: {game.researchStatus} · Shadow: {game.shadowLeanStatus || 'not_evaluated'}</p>
                <p className="meta">{(game.moves || []).length ? `${game.moves?.length} verified line/price change(s)` : 'No verified movement in the saved comparison. That is not proof the market was quiet.'}</p>
              </Link>
            ))}
          </div>
        </section>
      ))}
    </section>
  );
}

function GamePage() {
  const { league, eventId } = useParams();
  const [game, setGame] = useState<Game | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!league || !eventId) return;
    loadGame(league as League, eventId).then(setGame).catch((err: Error) => setError(err.message));
  }, [league, eventId]);
  if (error) return <p className="bad">{error}</p>;
  if (!game) return <p className="muted">Loading briefing…</p>;
  const reasoning = game.reasoning;
  const thesis = game.thesis;
  const market = game.currentMarket?.state === 'observed' ? game.currentMarket : game.marketAnalysis;
  return (
    <article className="grid split">
      <section className="panel">
        <p className="meta">{leagueTitle(game.league)} · {formatKickoff(game.kickoff)}</p>
        <h2>{game.away} at {game.home}</h2>
        <p className="verdict banner">{game.verdictLabel}</p>
        <p className="offer">{formatOffer(game.featuredOffer)}</p>
        <p className="muted">Saved {formatKickoff(game.savedAt)}. Shadow lean: {game.shadowLeanStatus || 'not_evaluated'} · unpublished.</p>
        {game.researchTrace && (
          <>
            <h3>Research trace</h3>
            <ol className="trace">
              {game.researchTrace.steps.map((step) => (
                <li key={step.id}><strong>{step.title}</strong> · {step.status}</li>
              ))}
            </ol>
          </>
        )}
        {thesis && (
          <>
            <h3>Bull case</h3>
            <p>{thesis.bull}</p>
            <h3>Bear case</h3>
            <p>{thesis.bear}</p>
            <h3>Devil's advocate</h3>
            <p>{thesis.devilsAdvocate}</p>
            <h3>Invalidation triggers</h3>
            <ul>{thesis.invalidationTriggers.map((item) => <li key={item.id}>{item.condition} ({item.flips})</li>)}</ul>
          </>
        )}
        {!thesis && reasoning && (
          <>
            <h3>Thesis</h3>
            <p>{reasoning.thesis}</p>
            <h3>Strongest countercase</h3>
            <p>{reasoning.countercase}</p>
            <h3>What would change this read</h3>
            <ul>{reasoning.invalidators.map((item) => <li key={item}>{item}</li>)}</ul>
          </>
        )}
        {(game.writeup || []).filter((block) => !['What changed', "What's missing", 'What’s missing'].includes(block.title)).map((block) => (
          <section key={block.title}>
            <h3>{block.title}</h3>
            <p>{block.text}</p>
            <Sources urls={block.sources} />
          </section>
        ))}
        {game.collegeNote?.map((block) => (
          <section key={block.title}>
            <h3>{block.title}</h3>
            <p>{block.text}</p>
            <Sources urls={block.sources} />
          </section>
        ))}
        {(game.lessons || []).length > 0 && (
          <>
            <h3>Relevant past lessons</h3>
            <ul>{game.lessons?.map((lesson, index) => <li key={index}>{lesson.classification}: {lesson.lesson}</li>)}</ul>
          </>
        )}
      </section>
      <aside>
        <AskPanel league={game.league} eventId={game.eventId} />
        <section className="panel">
          <h3>Line movement and books</h3>
          {market?.state === 'observed' ? (
            <>
              <p>First saved consensus {market.consensus?.firstSavedLine} · latest saved {market.consensus?.currentLine}</p>
              <p className="meta">Latest saved quotes can differ from the frozen offer. First saved is not claimed as the true opener.</p>
              <p className="meta">Best saved price: {market.bestPrice?.bookKey} {market.bestPrice?.line} ({market.bestPrice?.odds})</p>
              <p className="meta">Steam: {market.steam?.detected ? 'detected' : 'not verified'} · Key numbers crossed: {(market.keyNumbers?.crossed || []).join(', ') || 'none'}</p>
              <p className="muted">{market.reverseLineMovement?.detail}</p>
              <ul>{Object.entries(market.books || {}).map(([book, info]) => (
                <li key={book}>{book}: {info.firstSaved?.line} → {info.latestSaved?.line} ({info.latestSaved?.odds})</li>
              ))}</ul>
            </>
          ) : <p className="empty">{market?.detail || 'No verified saved quotes for a book comparison.'}</p>}
        </section>
        <section className="panel">
          <h3>Suggested sizing</h3>
          <p>{formatUnits(game.sizing?.units)}</p>
          <p className="muted">{game.sizing?.detail || game.sizing?.note || 'Uncalibrated edge sizes to 0 units.'}</p>
          {game.sizing?.correlatedWarning && <p className="warn">{game.sizing.correlatedWarning}</p>}
        </section>
        <section className="panel">
          <h3>Matchup depth</h3>
          {(game.matchupDepth?.factors || []).map((factor) => (
            <p key={factor.id}><strong>{factor.id}</strong>: {factor.status}. {factor.detail}</p>
          ))}
        </section>
        <section className="panel">
          <h3>Exact saved offers</h3>
          <ul>{game.offers.map((offer, index) => <li key={index}>{formatOffer(offer)}</li>)}</ul>
        </section>
        <section className="panel">
          <h3>Injuries and lineup notes</h3>
          {(game.evidence || []).length === 0 && <p className="empty">No verified availability rows. Missing reports do not mean healthy.</p>}
          <ul>{(game.evidence || []).map((item, index) => <li key={index}>{String(item.detail || item.kind)}</li>)}</ul>
        </section>
        <section className="panel">
          <h3>Open follow-up</h3>
          <p>{game.nextCheck?.detail || 'No open next_check is stored.'}</p>
          <p className="meta">Status: {game.nextCheck?.status || 'open'}</p>
          {game.latestReeval?.diff && (
            <p className="meta">Latest re-eval: {game.latestReeval.diff.previousStance} → {game.latestReeval.diff.currentStance}</p>
          )}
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
      </aside>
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
      <div className="panel">
        <h2>Agent Feed / Alerts</h2>
        <p className="muted">Line moves, injury flips, thesis changes, and scheduled re-checks. Missing events are not a quiet slate.</p>
        {data.events.length === 0 && <p className="empty">No agent-feed events are stored yet. Run the worker to monitor frozen games.</p>}
        <ol className="feed">
          {data.events.map((event, index) => (
            <li key={`${event.savedAt}-${index}`}>
              <p className="verdict">{event.kind}{event.league ? ` · ${leagueTitle(event.league)}` : ''}</p>
              <p>{event.away && event.home ? `${event.away} at ${event.home}: ` : ''}{event.detail}</p>
              {event.thesisDiff && <p className="meta">{event.thesisDiff.previousStance} → {event.thesisDiff.currentStance}</p>}
              <p className="meta">{formatKickoff(event.savedAt || event.generatedAt || '')}</p>
              {event.league && event.eventId && <Link to={`/games/${event.league}/${event.eventId}`}>Open briefing</Link>}
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

function AskPage() {
  return (
    <section className="panel">
      <h2>Ask Juju</h2>
      <p className="muted">Answers come from frozen research, line history, bull/bear theses, and graded history. Demo picks are never used.</p>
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
        <div className="panel" ref={replyRef}>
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
      <div className="panel">
        <h2>Agent health</h2>
        <p className={data.ops.healthy ? 'muted' : 'warn'}>{data.ops.healthy ? 'Feed and grading receipts are current.' : 'Coverage gaps are listed below. A failed or unrun worker is not a quiet slate.'}</p>
        <ul>{data.ops.alerts.map((alert, index) => <li key={index}>{alert.detail}</li>)}</ul>
        <p className="meta">Worker: {data.ops.worker?.status || 'not_run'}</p>
      </div>
      <div className="panel">
        <h2>Champion vs shadow challenger</h2>
        <p>Champion {learning.headToHead.champion.version} · samples {learning.headToHead.champion.samples} · CLV {fmt(learning.headToHead.champion.meanClv)} · Brier {fmt(learning.headToHead.champion.brier)}</p>
        <p>Challenger {learning.headToHead.challenger.version} · samples {learning.headToHead.challenger.samples} · CLV {fmt(learning.headToHead.challenger.meanClv)} · Brier {fmt(learning.headToHead.challenger.brier)}</p>
        <p className="meta">Promotion eligible: {String(learning.headToHead.promotionEligible)} · minimum samples {learning.headToHead.minSamples}. Guardrails block promotion on noise.</p>
        <div className="actions">
          <button type="button" onClick={onPromote}>Promote challenger</button>
          <button type="button" className="chip" onClick={onRollback}>Rollback champion</button>
        </div>
        {message && <p className="warn">{message}</p>}
      </div>
      {Object.values(learning.segments).map((league) => (
        <section className="panel" key={league.league}>
          <h2>{leagueTitle(league.league)}</h2>
          <p>{league.gradedOffers} graded offers · win rate {fmtPct(league.winRate)} · CLV {fmt(league.meanClv)} · ROI {fmt(league.roi)}</p>
          <p className="meta">Brier {fmt(league.calibration?.brier ?? null)} · calibration samples {league.calibration?.samples ?? 0}</p>
          <p className="meta">Edge buckets: no edge {league.byEdgeBucket?.no_edge ?? 0} · thin {league.byEdgeBucket?.thin ?? 0} · cleared {league.byEdgeBucket?.cleared ?? 0}</p>
          <p className="meta">Research factors: {Object.keys(league.byResearchFactor || {}).slice(0, 8).join(', ') || 'none yet'}</p>
        </section>
      ))}
      <section className="panel">
        <h2>Post-mortem lessons</h2>
        {learning.lessons.length === 0 && <p className="empty">No durable lessons stored yet.</p>}
        <ul>{learning.lessons.map((lesson, index) => (
          <li key={index}>{lesson.league.toUpperCase()} · {lesson.classification}/{lesson.subtype}: {lesson.lesson}</li>
        ))}</ul>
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
