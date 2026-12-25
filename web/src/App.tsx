import { FormEvent, useEffect, useMemo, useState } from 'react';
import { Link, NavLink, Route, Routes, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { askJuju, authStatus, loadGame, loadPerformance, loadSlate, login } from './api';
import { coverageCaption, formatKickoff, formatOffer, formatOfferPair, leagueTitle } from './format';
import type { AskResponse, Game, League, PerformanceResponse, SlateResponse } from './types';

const LEAGUES: Array<League | 'all'> = ['all', 'nfl', 'nba', 'ncaab'];

export default function App() {
  return (
    <div className="shell">
      <header className="top">
        <div>
          <h1 className="brand">Juju</h1>
          <p className="kicker">Frozen pregame research for NFL, NBA, and men's college basketball. Picks stay gated.</p>
        </div>
        <LoginBox />
      </header>
      <nav>
        <NavLink to="/" end className={({ isActive }) => (isActive ? 'active' : '')}>Today's slate</NavLink>
        <NavLink to="/ask" className={({ isActive }) => (isActive ? 'active' : '')}>Ask Juju</NavLink>
        <NavLink to="/performance" className={({ isActive }) => (isActive ? 'active' : '')}>Performance & health</NavLink>
      </nav>
      <Routes>
        <Route path="/" element={<SlatePage />} />
        <Route path="/games/:league/:eventId" element={<GamePage />} />
        <Route path="/ask" element={<AskPage />} />
        <Route path="/performance" element={<PerformancePage />} />
      </Routes>
    </div>
  );
}

function LoginBox() {
  const [enabled, setEnabled] = useState(false);
  const [username, setUsername] = useState('alex');
  const [password, setPassword] = useState('');
  const [message, setMessage] = useState('');
  useEffect(() => {
    authStatus().then((status) => setEnabled(status.loginEnabled)).catch(() => setEnabled(false));
  }, []);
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
      {data && <p className="muted">{data.message}</p>}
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
  return (
    <article className="grid split">
      <section className="panel">
        <p className="meta">{leagueTitle(game.league)} · {formatKickoff(game.kickoff)}</p>
        <h2>{game.away} at {game.home}</h2>
        <p className="verdict banner">{game.verdictLabel}</p>
        <p className="offer">{formatOffer(game.featuredOffer)}</p>
        <p className="muted">Saved {formatKickoff(game.savedAt)}. Shadow lean: {game.shadowLeanStatus || 'not_evaluated'} · unpublished.</p>
        {reasoning && (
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
      </section>
      <aside>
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
        <AskPanel league={game.league} eventId={game.eventId} />
      </aside>
    </article>
  );
}

function AskPage() {
  return (
    <section className="panel">
      <h2>Ask Juju</h2>
      <p className="muted">Answers come from frozen research, snapshots, and graded history. Demo picks are never used.</p>
      <AskPanel />
    </section>
  );
}

function AskPanel({ league, eventId }: { league?: League; eventId?: string }) {
  const [question, setQuestion] = useState(eventId ? 'Why this side?' : 'How has Juju done on NBA dogs?');
  const [reply, setReply] = useState<AskResponse | null>(null);
  const [error, setError] = useState('');
  const navigate = useNavigate();
  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError('');
    try {
      setReply(await askJuju(question, league, eventId));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ask failed');
    }
  }
  return (
    <form onSubmit={onSubmit}>
      <label>
        Question
        <textarea value={question} onChange={(e) => setQuestion(e.target.value)} />
      </label>
      <div className="actions">
        <button type="submit">Ask</button>
        {eventId && <button type="button" className="chip" onClick={() => navigate('/ask')}>Open full Ask Juju</button>}
      </div>
      {error && <p className="bad">{error}</p>}
      {reply && (
        <div className="panel">
          <p>{reply.answer}</p>
          {reply.citations.length > 0 && <Sources urls={reply.citations.map((c) => c.sourceUrl)} />}
        </div>
      )}
    </form>
  );
}

function PerformancePage() {
  const [data, setData] = useState<PerformanceResponse | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    loadPerformance().then(setData).catch((err: Error) => setError(err.message));
  }, []);
  if (error) return <p className="bad">{error}</p>;
  if (!data) return <p className="muted">Loading graded record…</p>;
  return (
    <section>
      <div className="panel">
        <h2>Agent health</h2>
        <p className={data.ops.healthy ? 'muted' : 'warn'}>{data.ops.healthy ? 'Feed and grading receipts are current.' : 'Coverage gaps are listed below. A failed or unrun worker is not a quiet slate.'}</p>
        <ul>{data.ops.alerts.map((alert, index) => <li key={index}>{alert.detail}</li>)}</ul>
        <p className="meta">Worker: {data.ops.worker?.status || 'not_run'}</p>
      </div>
      {Object.values(data.leagues).map((league) => (
        <section className="panel" key={league.league}>
          <h2>{leagueTitle(league.league)}</h2>
          <p>{league.gradedOffers} graded offers · {league.covers} covers · {league.losses} losses · {league.pushes} pushes</p>
          <p className="meta">Cover rate excluding pushes: {league.coverRateExcludingPush == null ? 'not enough decided grades' : `${(league.coverRateExcludingPush * 100).toFixed(1)}%`}</p>
          <p className="meta">CLV samples: {league.clvSamples} · mean CLV: {league.meanClv == null ? 'not recorded' : league.meanClv.toFixed(3)}</p>
          <p className="muted">{league.note}</p>
        </section>
      ))}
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
