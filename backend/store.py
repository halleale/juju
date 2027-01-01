"""Append-only research store. SQLite is the zero-config default; DATABASE_URL enables PostgreSQL."""
import json
from copy import deepcopy
import hashlib
import fcntl
import os
import sqlite3
from contextlib import contextmanager, nullcontext
from threading import BoundedSemaphore
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, parse_qsl


SCHEMA_VERSION = 5
_PRIVATE_CONNECTION_SLOTS = BoundedSemaphore(8)


@contextmanager
def _private_slot():
    if not _PRIVATE_CONNECTION_SLOTS.acquire(timeout=5):
        raise TimeoutError('Private database connection capacity reached.')
    try:
        yield
    finally:
        _PRIVATE_CONNECTION_SLOTS.release()

SQLITE_SCHEMA = '''
CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage (id INTEGER PRIMARY KEY, provider TEXT NOT NULL, at TEXT NOT NULL, credits INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS snapshots (id INTEGER PRIMARY KEY, provider TEXT NOT NULL, target TEXT NOT NULL, at TEXT NOT NULL, body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS snapshots_lookup ON snapshots(provider,target,id);
CREATE INDEX IF NOT EXISTS snapshots_provider_order ON snapshots(provider,id);
CREATE INDEX IF NOT EXISTS usage_provider_at ON usage(provider,at);
CREATE TABLE IF NOT EXISTS pregame_briefings (
    snapshot_id INTEGER PRIMARY KEY, previous_snapshot_id INTEGER, observed_at TEXT NOT NULL, published_at TEXT NOT NULL,
    ruleset TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS provider_control (
    provider TEXT PRIMARY KEY, state TEXT NOT NULL, expected_used INTEGER NOT NULL, quota_limit INTEGER NOT NULL, period TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS provider_claims (
    claim_id TEXT PRIMARY KEY, provider TEXT NOT NULL, target TEXT NOT NULL, at TEXT NOT NULL,
    reserved INTEGER NOT NULL, state TEXT NOT NULL, actual INTEGER);
CREATE TABLE IF NOT EXISTS ai_budget_control (
 id INTEGER PRIMARY KEY CHECK (id=1), state TEXT NOT NULL, opening_micros INTEGER NOT NULL,
 prepaid_remaining_micros INTEGER NOT NULL, cap_micros INTEGER NOT NULL,
 checked_at TEXT NOT NULL, expires_at TEXT NOT NULL, spend_proof_sha TEXT NOT NULL,
 pricing_proof_sha TEXT NOT NULL, model TEXT NOT NULL, pricing_url TEXT NOT NULL, tools_pricing_url TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_research_claims (
 event_key TEXT PRIMARY KEY, league TEXT NOT NULL, event_id TEXT NOT NULL, kickoff TEXT NOT NULL,
 claimed_at TEXT NOT NULL, model TEXT NOT NULL, request_sha TEXT NOT NULL, spend_proof_sha TEXT NOT NULL,
 pricing_proof_sha TEXT NOT NULL, reserved_micros INTEGER NOT NULL, accounted_micros INTEGER NOT NULL,
 state TEXT NOT NULL, receipt_sha TEXT, receipt_body TEXT, completed_at TEXT);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
'''

POSTGRES_SCHEMA = '''
CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage (id SERIAL PRIMARY KEY, provider TEXT NOT NULL, at TEXT NOT NULL, credits INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS snapshots (id SERIAL PRIMARY KEY, provider TEXT NOT NULL, target TEXT NOT NULL, at TEXT NOT NULL, body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS snapshots_lookup ON snapshots(provider,target,id);
CREATE INDEX IF NOT EXISTS snapshots_provider_order ON snapshots(provider,id);
CREATE INDEX IF NOT EXISTS usage_provider_at ON usage(provider,at);
CREATE TABLE IF NOT EXISTS pregame_briefings (
    snapshot_id INTEGER PRIMARY KEY, previous_snapshot_id INTEGER, observed_at TEXT NOT NULL, published_at TEXT NOT NULL,
    ruleset TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS provider_control (
    provider TEXT PRIMARY KEY, state TEXT NOT NULL, expected_used INTEGER NOT NULL, quota_limit INTEGER NOT NULL, period TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS provider_claims (
    claim_id TEXT PRIMARY KEY, provider TEXT NOT NULL, target TEXT NOT NULL, at TEXT NOT NULL,
    reserved INTEGER NOT NULL, state TEXT NOT NULL, actual INTEGER);
CREATE TABLE IF NOT EXISTS ai_budget_control (
 id INTEGER PRIMARY KEY CHECK (id=1), state TEXT NOT NULL, opening_micros INTEGER NOT NULL,
 prepaid_remaining_micros INTEGER NOT NULL, cap_micros INTEGER NOT NULL,
 checked_at TEXT NOT NULL, expires_at TEXT NOT NULL, spend_proof_sha TEXT NOT NULL,
 pricing_proof_sha TEXT NOT NULL, model TEXT NOT NULL, pricing_url TEXT NOT NULL, tools_pricing_url TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_research_claims (
 event_key TEXT PRIMARY KEY, league TEXT NOT NULL, event_id TEXT NOT NULL, kickoff TEXT NOT NULL,
 claimed_at TEXT NOT NULL, model TEXT NOT NULL, request_sha TEXT NOT NULL, spend_proof_sha TEXT NOT NULL,
 pricing_proof_sha TEXT NOT NULL, reserved_micros INTEGER NOT NULL, accounted_micros INTEGER NOT NULL,
 state TEXT NOT NULL, receipt_sha TEXT, receipt_body TEXT, completed_at TEXT);
CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
'''


class BudgetExceeded(Exception):
    pass


class ResearchBusy(Exception):
    """Another process is already running the research cycle."""
    pass


def advisory_lock_key(name):
    return int.from_bytes(hashlib.sha256(f'juju:{name}'.encode()).digest()[:8], 'big', signed=True)


def utcnow():
    return datetime.now(timezone.utc)


def database_url():
    return os.getenv('DATABASE_URL', '').strip()


def is_postgres_url(url):
    return url.startswith(('postgres://', 'postgresql://'))


def _postgres_url(url):
    converted = url.replace('postgres://', 'postgresql://', 1)
    if published_runtime() and 'sslmode=' not in converted:
        converted += ('&' if '?' in converted else '?') + 'sslmode=require'
    return converted


class Store:
    def __init__(self, path=None, url=None, *, private_schema=None, isolated_test=False, initialize=True):
        chosen = (url or '').strip()
        if not chosen and path is None:
            chosen = database_url()
        self.private_schema = private_schema
        self.private_tls = not isolated_test or dict(parse_qsl(urlparse(chosen).query)).get('sslmode') != 'disable'
        if private_schema:
            from .private_database import scoped_url
            chosen = scoped_url(chosen, private_schema, isolated_test=isolated_test)
        if chosen and is_postgres_url(chosen):
            self.backend = 'postgres'
            self.url = _postgres_url(chosen)
            parsed = urlparse(self.url)
            self.path = os.getenv('RESEARCH_LOCK_PATH', str(Path('/tmp') / f"{parsed.path.strip('/') or 'juju'}.lockdb"))
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        else:
            self.backend = 'sqlite'
            self.url = None
            self.path = str(path or os.getenv('RESEARCH_DB_PATH', '.data/research.sqlite'))
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._read_connection = None
        self._read_cache = None
        self._opening_read = False
        if initialize:
            self._init_schema()

    def _sql(self, statement):
        return statement.replace('?', '%s') if self.backend == 'postgres' else statement

    def _init_schema(self):
        with self.connect() as db:
            from .personalization import PERSONAL_SCHEMA
            script = (POSTGRES_SCHEMA if self.backend == 'postgres' else SQLITE_SCHEMA) + PERSONAL_SCHEMA
            if self.backend == 'postgres':
                # Retain the main branch startup lock, then the standalone DDL lock.
                # Provider controls use the former briefly; startup never initiates I/O.
                db.execute('SELECT pg_advisory_xact_lock(87236402)')
                db.execute('SELECT pg_advisory_xact_lock(87236404)')
                for statement in [part.strip() for part in script.split(';') if part.strip()]:
                    db.execute(statement)
                if getattr(self, 'private_schema', None):
                    from .private_database import protect_tables
                    protect_tables(db, self.private_schema)
            else:
                db.executescript(script)
            row = db.execute(self._sql('SELECT COALESCE(MAX(version),0) FROM schema_migrations')).fetchone()
            current = row[0] if row else 0
            if current < SCHEMA_VERSION:
                db.execute(self._sql('INSERT INTO schema_migrations(version,applied_at) VALUES(?,?)'),
                           (SCHEMA_VERSION, utcnow().isoformat()))

    @contextmanager
    def read_scope(self):
        """One read-only, request-local database session; no shared global cache."""
        if self._read_connection is not None:
            raise RuntimeError('Read scope already active.')
        self._opening_read = True
        try:
            with self.connect() as conn:
                if self.backend == 'sqlite':
                    conn.execute('PRAGMA query_only = ON')
                self._read_connection, self._read_cache = conn, {}
                try:
                    yield self
                finally:
                    self._read_connection = self._read_cache = None
        finally:
            self._opening_read = False

    def cached_read(self, key, fetch):
        if self._read_cache is None:
            return fetch()
        if key not in self._read_cache:
            self._read_cache[key] = fetch()
        return deepcopy(self._read_cache[key])

    @contextmanager
    def connect(self):
        if self._read_connection is not None:
            yield self._read_connection
            return
        if self.backend == 'postgres':
            import psycopg
            with (_private_slot() if self.private_schema else nullcontext()):
                db = psycopg.connect(self.url)
                try:
                    with db:
                        if self._opening_read:
                            db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
                        if self.private_schema:
                            from .private_database import configure_connection
                            configure_connection(db, self.private_schema, tls_required=self.private_tls)
                        yield _PgAdapter(db)
                finally:
                    db.close()
            return
        db = sqlite3.connect(self.path, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    @contextmanager
    def exclusive(self, name):
        """A nonblocking lock spanning the whole cycle, including external calls.

        A PostgreSQL session lock coordinates separate hosts. SQLite uses the
        database-adjacent file lock. Both release on process/session exit.
        """
        if self.backend == 'postgres':
            import psycopg
            key = advisory_lock_key(name)
            with (_private_slot() if self.private_schema else nullcontext()), psycopg.connect(self.url, autocommit=True) as db:
                if self.private_schema:
                    from .private_database import configure_connection
                    configure_connection(db, self.private_schema, tls_required=self.private_tls)
                if not db.execute('SELECT pg_try_advisory_lock(%s)', (key,)).fetchone()[0]:
                    raise ResearchBusy('Research is already running.')
                try:
                    yield
                finally:
                    db.execute('SELECT pg_advisory_unlock(%s)', (key,))
            return
        with open(str(Path(self.path).resolve()) + f'.{name}.lock', 'a', encoding='utf-8') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ResearchBusy('Research is already running.') from exc
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def reserve(self, provider, credits, daily_limit, monthly_limit, now):
        if credits <= 0 or daily_limit < 0 or monthly_limit < 0:
            raise ValueError('Invalid credit budget')
        at = now.astimezone(timezone.utc).isoformat()
        with self.connect() as db:
            if self.backend == 'sqlite':
                db.execute('BEGIN IMMEDIATE')
            else:
                db.execute('SELECT pg_advisory_xact_lock(87236401)')
            daily = db.execute(self._sql('SELECT COALESCE(SUM(credits),0) FROM usage WHERE provider=? AND substr(at,1,10)=?'),
                               (provider, at[:10])).fetchone()[0]
            monthly = db.execute(self._sql('SELECT COALESCE(SUM(credits),0) FROM usage WHERE provider=? AND substr(at,1,7)=?'),
                                 (provider, at[:7])).fetchone()[0]
            if daily + credits > daily_limit or monthly + credits > monthly_limit:
                raise BudgetExceeded('Provider usage cap reached; no request was sent.')
            if self.backend == 'postgres':
                row = db.execute(self._sql('INSERT INTO usage(provider,at,credits) VALUES(?,?,?) RETURNING id'),
                                 (provider, at, credits)).fetchone()
                return row[0]
            row = db.execute('INSERT INTO usage(provider,at,credits) VALUES(?,?,?)', (provider, at, credits))
            return row.lastrowid

    def reconcile(self, reservation, actual):
        # Never refund ambiguous failures or unexpectedly smaller reported usage.
        with self.connect() as db:
            fn = 'GREATEST' if self.backend == 'postgres' else 'MAX'
            db.execute(self._sql(f'UPDATE usage SET credits={fn}(credits,?) WHERE id=?'), (actual, reservation))

    def usage(self, provider, now):
        at = now.astimezone(timezone.utc).isoformat()
        with self.connect() as db:
            day = db.execute(self._sql('SELECT COALESCE(SUM(credits),0) FROM usage WHERE provider=? AND substr(at,1,10)=?'),
                             (provider, at[:10])).fetchone()[0]
            month = db.execute(self._sql('SELECT COALESCE(SUM(credits),0) FROM usage WHERE provider=? AND substr(at,1,7)=?'),
                               (provider, at[:7])).fetchone()[0]
        return {'dailyReservedCredits': day, 'monthlyReservedCredits': month}

    def check_ready(self):
        """Confirm exact schema version and RLS without DDL or sample writes."""
        with self.connect() as conn:
            if conn.execute('SELECT 1').fetchone()[0] != 1:
                raise ValueError('Database unavailable.')
            if conn.execute('SELECT COALESCE(MAX(version),0) FROM schema_migrations').fetchone()[0] != SCHEMA_VERSION:
                raise ValueError('Database schema version does not match running code.')
            if self.private_schema:
                from .private_database import verify_tables
                verify_tables(conn,self.private_schema)

    def save(self, provider, target, data, now):
        with self.connect() as db:
            db.execute(self._sql('INSERT INTO snapshots(provider,target,at,body) VALUES(?,?,?,?)'),
                       (provider, target, now.isoformat(), json.dumps(data)))

    def save_briefing(self, snapshot, prior, version, rows, published_at):
        with self.connect() as db:
            sql = ('INSERT INTO pregame_briefings VALUES(?,?,?,?,?,?) ON CONFLICT (snapshot_id) DO NOTHING'
                   if self.backend == 'postgres' else
                   'INSERT OR IGNORE INTO pregame_briefings VALUES(?,?,?,?,?,?)')
            db.execute(self._sql(sql), (
                snapshot['snapshotId'], prior['snapshotId'] if prior else None,
                snapshot['ingestedAt'], published_at.isoformat(), version, json.dumps(rows)))

    def briefing(self, snapshot_id):
        with self.connect() as db:
            row = db.execute(self._sql('SELECT body FROM pregame_briefings WHERE snapshot_id=?'), (snapshot_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def recent(self, provider, target=None, limit=40):
        return self.cached_read(('recent', provider, target, limit), lambda: self._recent(provider, target, limit))

    def _recent(self, provider, target=None, limit=40):
        with self.connect() as db:
            if target is None:
                rows = db.execute(self._sql('SELECT id,at,body FROM snapshots WHERE provider=? ORDER BY id DESC LIMIT ?'),
                                  (provider, limit)).fetchall()
            else:
                rows = db.execute(self._sql('SELECT id,at,body FROM snapshots WHERE provider=? AND target=? ORDER BY id DESC LIMIT ?'),
                                  (provider, target, limit)).fetchall()
        return [{'snapshotId': r[0], 'ingestedAt': r[1], 'data': json.loads(r[2])} for r in rows]

    def latest(self, provider, target=None):
        return self.cached_read(('latest', provider, target), lambda: self._latest(provider, target))

    def prefer_bulk_event_odds_history(self):
        """A slate-wide caller can opt into one request-local history index."""
        if self._read_cache is not None:
            self._read_cache[('bulk-event-odds-history',)] = True

    def event_odds_history(self, league, event_id, limit=80, *, market='spreads'):
        """Project one event's quotes from the same bounded market history.

        PostgreSQL filters on the server to avoid transferring a whole league's
        history to research/settlement workers for each fixture. The limit is
        applied **before** filtering quotes: older matching games cannot replace
        a newer snapshot which did not contain this event. Retain quote order,
        duplicates, exact JSON scalar types, and original observation timestamps.
        """
        if not isinstance(event_id, str):
            return []
        target = f'{league}:{market}'
        bulk = self._read_cache is not None and self._read_cache.get(('bulk-event-odds-history',))
        if self.backend == 'postgres' and not bulk:
            key = ('event_odds_history_projected', target, event_id, limit)
            return self.cached_read(key, lambda: self._postgres_event_odds_history(
                target, event_id, limit, include_empty=self._read_cache is None))

        # A full slate already needs many fixtures, so one request-local
        # index avoids repeatedly parsing the same league snapshots on the DB.
        # SQLite is a local-file store and shares that same index in read scopes.
        key = ('event_odds_history', target, limit)

        def index():
            by_event = {}
            for snap in self.recent('odds', target, limit):
                grouped = {}
                for quote in self._snapshot_quotes(snap):
                    event = quote.get('eventId')
                    if isinstance(event, str):
                        grouped.setdefault(event, []).append(quote)
                for event, quotes in grouped.items():
                    by_event.setdefault(event, []).append({
                        'snapshotId': snap['snapshotId'], 'ingestedAt': snap['ingestedAt'],
                        'data': {'quotes': quotes},
                    })
            return by_event

        if self._read_cache is None:
            return [{'snapshotId': snap['snapshotId'], 'ingestedAt': snap['ingestedAt'],
                     'data': {'quotes': [
                         q for q in self._snapshot_quotes(snap) if q.get('eventId') == event_id
                     ]}} for snap in self.recent('odds', target, limit)]
        if key not in self._read_cache:
            self._read_cache[key] = index()
        return deepcopy(self._read_cache[key].get(event_id, []))

    @staticmethod
    def _snapshot_quotes(snap):
        data = snap.get('data')
        quotes = data.get('quotes') if isinstance(data, dict) else None
        return [q for q in quotes if isinstance(q, dict)] if isinstance(quotes, list) else []

    def _postgres_event_odds_history(self, target, event_id, limit, *, include_empty):
        # Use JSON (not JSONB) to retain number lexemes, including malformed
        # float odds that strict validators must still reject as non-integers.
        # LIMIT is inside the materialized CTE so no older matching quote can
        # slip into the history window. Lateral aggregation preserves the
        # ordinal position of matching quotes and keeps duplicates.
        query = """
            WITH recent AS MATERIALIZED (
                SELECT id,at,body FROM snapshots WHERE provider=? AND target=?
                ORDER BY id DESC LIMIT ?
            )
            SELECT recent.id,recent.at,event.quotes
            FROM recent LEFT JOIN LATERAL (
                SELECT json_agg(q.quote ORDER BY q.ord)::text AS quotes
                FROM json_array_elements(
                    CASE WHEN json_typeof(recent.body::json->'quotes')='array'
                    THEN recent.body::json->'quotes' ELSE '[]'::json END
                ) WITH ORDINALITY AS q(quote,ord)
                WHERE json_typeof(q.quote->'eventId')='string'
                  AND q.quote->>'eventId'=?
            ) AS event ON true
            ORDER BY recent.id DESC
        """
        with self.connect() as db:
            rows = db.execute(self._sql(query), ('odds', target, limit, event_id)).fetchall()
        # Unscoped reads historically retained snapshots without the event;
        # preserve those boundaries because baseline search may stop there.
        return [{'snapshotId': row[0], 'ingestedAt': row[1],
                 'data': {'quotes': json.loads(row[2]) if row[2] else []}}
                for row in rows if include_empty or row[2] is not None]

    def latest_reevaluation(self, league, event_id):
        """Newest by insertion order, including events outside the last 256 rows."""
        key = ('reevaluation', league, event_id)
        return self.cached_read(key, lambda: self._reevaluations(league, [event_id]).get(event_id))

    def prefetch_reevaluations(self, league, events):
        if self._read_cache is None:
            return
        pending = sorted({event for event in events
                          if ('reevaluation', league, event) not in self._read_cache})
        for offset in range(0, len(pending), 200):
            batch = pending[offset:offset + 200]
            found = self._reevaluations(league, batch)
            for event in batch:
                self._read_cache[('reevaluation', league, event)] = found.get(event)

    def _reevaluations(self, league, events):
        event = ("body::json->>'eventId'" if self.backend == 'postgres'
                 else "json_extract(body, '$.eventId')")
        # Limit after matching the event. Group ids before fetching full bodies.
        source = "FROM snapshots WHERE provider='agent-reeval' AND target=?"
        if len(events) == 1:
            sql = f"SELECT body {source} AND {event}=? ORDER BY id DESC LIMIT 1"
        else:
            marks = ','.join('?' for _ in events)
            sql = (f"SELECT body FROM snapshots WHERE id IN (SELECT max(id) {source} "
                   f"AND {event} IN ({marks}) GROUP BY {event})")
        with self.connect() as db:
            rows = db.execute(self._sql(sql), (league, *events)).fetchall()
        return {data['eventId']: data for data in (json.loads(row[0]) for row in rows)}

    def prefetch_latest(self, provider, targets):
        """Prime a request's latest-snapshot cache in bounded, indexed batches.

        Missing targets are cached too. No shared cache or write-path behavior
        changes; a new read scope always sees a new database snapshot.
        """
        if self._read_cache is None:
            return
        pending = sorted({target for target in targets
                          if ('latest', provider, target) not in self._read_cache})
        for offset in range(0, len(pending), 200):
            batch = pending[offset:offset + 200]
            marks = ','.join('(?)' for _ in batch)
            with self.connect() as db:
                rows = db.execute(self._sql(
                    'WITH wanted(target) AS (VALUES ' + marks + ') '
                    'SELECT s.target,s.id,s.at,s.body FROM wanted JOIN snapshots s ON s.id=('
                    'SELECT id FROM snapshots WHERE provider=? AND target=wanted.target '
                    'ORDER BY id DESC LIMIT 1)'), (*batch, provider)).fetchall()
            found = {r[0]: {'snapshotId': r[1], 'ingestedAt': r[2], 'data': json.loads(r[3])}
                     for r in rows}
            for target in batch:
                self._read_cache[('latest', provider, target)] = found.get(target)

    def _latest(self, provider, target=None):
        with self.connect() as db:
            row = (db.execute(self._sql('SELECT id,at,body FROM snapshots WHERE provider=? ORDER BY id DESC LIMIT 1'),
                              (provider,)).fetchone() if target is None else
                   db.execute(self._sql('SELECT id,at,body FROM snapshots WHERE provider=? AND target=? ORDER BY id DESC LIMIT 1'),
                              (provider, target)).fetchone())
        return {'snapshotId': row[0], 'ingestedAt': row[1], 'data': json.loads(row[2])} if row else None

    def upsert_user(self, username, password_hash, now):
        with self.connect() as db:
            existing = db.execute(self._sql('SELECT id FROM users WHERE username=?'), (username,)).fetchone()
            if existing:
                db.execute(self._sql('UPDATE users SET password_hash=? WHERE username=?'), (password_hash, username))
                return existing[0]
            if self.backend == 'postgres':
                row = db.execute(self._sql('INSERT INTO users(username,password_hash,created_at) VALUES(?,?,?) RETURNING id'),
                                 (username, password_hash, now.isoformat())).fetchone()
                return row[0]
            row = db.execute('INSERT INTO users(username,password_hash,created_at) VALUES(?,?,?)',
                             (username, password_hash, now.isoformat()))
            return row.lastrowid

    def user(self, username):
        with self.connect() as db:
            row = db.execute(self._sql('SELECT id,username,password_hash,created_at FROM users WHERE username=?'),
                             (username,)).fetchone()
        return {'id': row[0], 'username': row[1], 'passwordHash': row[2], 'createdAt': row[3]} if row else None


class _PgAdapter:
    """Minimal sqlite-like execute wrapper around a psycopg connection."""

    def __init__(self, db):
        self._db = db

    def execute(self, statement, params=None):
        cursor = self._db.cursor()
        cursor.execute(statement, params or ())
        return cursor

    def executescript(self, script):
        for statement in [part.strip() for part in script.split(';') if part.strip()]:
            self.execute(statement)


def published_runtime():
    building = os.getenv('JUJU_BUILDING') == '1' or os.getenv('npm_lifecycle_event') == 'build'
    return bool(os.getenv('CURSOR_APP_ID', '').strip()) and not building


def open_store(path=None, *, initialize=True):
    """Open PostgreSQL when DATABASE_URL is set; otherwise use the SQLite path."""
    url = database_url()
    options = {} if initialize else {"initialize": False}
    if os.getenv('JUJU_RUNTIME_ROLE') in {'web', 'worker'}:
        if not url or not is_postgres_url(url) or path is not None:
            raise ValueError('Standalone production requires DATABASE_URL PostgreSQL; no local fallback.')
        schema = os.getenv('JUJU_DB_SCHEMA', '').strip()
        if not schema:
            raise ValueError('Standalone production requires an explicit private JUJU_DB_SCHEMA.')
        from .runtime_policy import validate_acquisition_policy
        validate_acquisition_policy(os.getenv('JUJU_RUNTIME_ROLE'), schema)
        return Store(url=url, private_schema=schema, **options)
    if url and is_postgres_url(url) and path is None:
        return Store(url=url, **options)
    if published_runtime() and path is None:
        # Keep the published process alive if the platform database URL is not
        # present yet. Prefer Postgres whenever DATABASE_URL is set.
        return Store(os.getenv('RESEARCH_DB_PATH', '/tmp/juju-research.sqlite'), **options)
    return Store(path or os.getenv('RESEARCH_DB_PATH', '.data/research.sqlite'), **options)
