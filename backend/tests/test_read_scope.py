from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from datetime import datetime, timezone
import sqlite3

from backend.store import Store
from backend.research_view import slate

class ReadScopeTests(TestCase):
    def test_one_connection_and_fresh_request_local_cache(self):
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp) / 'saved.sqlite')
            now = datetime(2026, 12, 26, 15, tzinfo=timezone.utc)
            db.save('fixture', 'now', {'value': 1}, now)
            with patch('sqlite3.connect', wraps=sqlite3.connect) as connect:
                with db.read_scope():
                    self.assertEqual(db.latest('fixture')['data']['value'], 1)
                    first = db.latest('fixture')
                    first['data']['value'] = 99
                    self.assertEqual(db.latest('fixture')['data']['value'], 1)
                    with patch('backend.legacy_schedule._read_records', wraps=__import__('backend.legacy_schedule', fromlist=['_read_records'])._read_records) as read_records:
                        result = slate(db, now=now)
                    self.assertEqual(read_records.call_count, 1)
                    self.assertEqual(set(result['leagues']), {'nfl', 'nba', 'ncaab'})
                    self.assertFalse(result['recommendationsEnabled'])
                    with self.assertRaises(sqlite3.OperationalError):
                        db.save('fixture', 'now', {'value': 2}, now)
                self.assertEqual(connect.call_count, 1)
            db.save('fixture', 'now', {'value': 2}, now)
            with db.read_scope():
                self.assertEqual(db.latest('fixture')['data']['value'], 2)

    def test_large_slate_batches_research_and_keeps_results_fresh(self):
        from copy import deepcopy
        from backend.sample_data import ensure_sample_data
        from backend.web_research import RESEARCH_PROVIDER
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp) / 'large.sqlite')
            now = datetime(2026, 12, 26, 15, tzinfo=timezone.utc)
            with patch.dict('os.environ', {'JUJU_SAMPLE_DATA': '1'}, clear=True):
                ensure_sample_data(db, now)
            template = db.latest('agent-decision', 'nba')['data']
            for i in range(60):
                row = deepcopy(template)
                row.update(eventId=f'game-{i}', decisionKey=f'game-{i}', sample=False)
                db.save('agent-decision', 'nba', row, now)
                if i % 2 == 0:
                    db.save(RESEARCH_PROVIDER, f'nba:game-{i}', {
                        'eventId': row['eventId'], 'league': 'nba', 'home': row['home'],
                        'away': row['away'], 'kickoff': row['kickoff'], 'state': 'unavailable',
                        'reason': 'test_saved', 'researchedAt': now.isoformat()
                    }, now)
            statements = []
            real_connect = sqlite3.connect

            def connect(*args, **kwargs):
                conn = real_connect(*args, **kwargs)
                conn.set_trace_callback(statements.append)
                return conn

            with patch.dict('os.environ', {'JUJU_SAMPLE_DATA': '0'}, clear=True):
                expected = slate(db, league='nba', now=now)
                with patch('sqlite3.connect', side_effect=connect) as opened:
                    with db.read_scope():
                        actual = slate(db, league='nba', now=now)
                    self.assertEqual(opened.call_count, 1)
                self.assertEqual(actual, expected)
                self.assertGreaterEqual(len(actual['leagues']['nba']['games']), 60)
                research_reads = [sql for sql in statements if sql.startswith(('SELECT', 'WITH wanted')) and
                                  "'web-research'" in sql]
                self.assertEqual(len(research_reads), 1, research_reads)
                self.assertFalse(any(sql.startswith(('INSERT', 'UPDATE', 'CREATE', 'DELETE'))
                                     for sql in statements))
                db.save(RESEARCH_PROVIDER, 'nba:game-1', {'new': True}, now)
                with db.read_scope():
                    db.prefetch_latest(RESEARCH_PROVIDER, ['nba:game-1', 'missing'])
                    self.assertTrue(db.latest(RESEARCH_PROVIDER, 'nba:game-1')['data']['new'])
                    self.assertIsNone(db.latest(RESEARCH_PROVIDER, 'missing'))

    def test_event_history_matches_full_history_and_preserves_duplicates(self):
        from backend.market_analysis import analyze_market
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp) / 'market.sqlite')
            now = datetime(2026, 12, 26, 15, tzinfo=timezone.utc)
            from datetime import timedelta
            kickoff = (now + timedelta(hours=1)).isoformat()
            q = {'eventId':'a', 'market':'Spread', 'home':'Home', 'away':'Away',
                 'selection':'Home', 'bookKey':'draftkings', 'line':-3.5,
                 'odds':-110, 'kickoff':kickoff, 'providerUpdatedAt':now.isoformat(),
                 'timestampScope':'market', 'capturedAt':now.isoformat()}
            db.save('odds','nba:spreads',{'quotes':[q, {**q,'eventId':'b'}, q]},now)
            db.save('odds','nba:spreads',{'quotes':[q]},now)
            args=dict(league='nba',event_id='a',kickoff=kickoff,home='Home',away='Away',cutoff=now)
            expected=analyze_market(db.recent('odds','nba:spreads',80),**args)
            with db.read_scope():
                history=db.event_odds_history('nba','a')
                self.assertEqual(analyze_market(history,**args),expected)
                self.assertEqual(len(history[1]['data']['quotes']),2)
                history[0]['data']['quotes'][0]['line']=99
                self.assertEqual(db.event_odds_history('nba','a')[0]['data']['quotes'][0]['line'],-3.5)
                self.assertEqual(db.event_odds_history('nba','missing'),[])

    def test_diagnostics_read_blank_store_without_model_writes(self):
        from backend.research_view import performance_payload, ops_health
        from backend.learning import learning_payload
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp) / 'blank.sqlite')
            now = datetime(2026, 12, 26, 15, tzinfo=timezone.utc)
            with db.read_scope():
                for callback in (performance_payload, ops_health, learning_payload):
                    self.assertFalse(callback(db, now)['recommendationsEnabled'])
            self.assertIsNone(db.latest('agent-champion'))
            self.assertIsNone(db.latest('agent-challenger'))

    def test_standalone_startup_initializes_once_and_ready_is_read_only(self):
        from fastapi.testclient import TestClient
        from backend.api import app
        from backend.hosted import boot_store
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp) / 'startup.sqlite')
            env = {'JUJU_RUNTIME_ROLE': 'web', 'JUJU_SAMPLE_DATA': '0'}
            with patch.dict('os.environ', env, clear=True), \
                 patch('backend.store.open_store', return_value=db) as open_db, \
                 patch('backend.hosted.open_store', return_value=db) as hosted_db:
                with TestClient(app) as client:
                    open_db.assert_called_once_with()
                    open_db.reset_mock()
                    self.assertEqual(client.get('/ready').status_code, 200)
                    self.assertEqual(client.get('/ready').status_code, 200)
                    self.assertEqual(open_db.call_count, 2)
                    for call in open_db.call_args_list:
                        self.assertEqual(call.kwargs, {'initialize': False})
                    self.assertIs(boot_store(), db)
                    hosted_db.assert_called_once_with(initialize=False)
                    with db.connect() as conn:
                        conn.execute('DELETE FROM schema_migrations')
                    self.assertEqual(client.get('/ready').status_code, 503)

# Disposable CI schema only, not the managed staging database.
import os
from unittest import skipUnless
from uuid import uuid4
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

@skipUnless(os.getenv('JUJU_TEST_DATABASE_URL'), 'Dedicated PostgreSQL CI URL not configured')
class PostgresReadScopeTests(TestCase):
    def test_scoped_snapshot_read_only_and_fresh(self):
        import psycopg
        from psycopg import sql
        dsn = os.environ['JUJU_TEST_DATABASE_URL']
        schema = 'juju_read_test_' + uuid4().hex
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        def cleanup():
            with psycopg.connect(dsn, autocommit=True) as conn:
                conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
        self.addCleanup(cleanup)
        uri = urlsplit(dsn)
        params = dict(parse_qsl(uri.query))
        params['options'] = '-csearch_path=' + schema
        scoped = urlunsplit((uri.scheme, uri.netloc, uri.path, urlencode(params), ''))
        db = Store(url=scoped)
        now = datetime(2026, 12, 26, 15, tzinfo=timezone.utc)
        db.save('fixture', 'now', {'value': 1}, now)
        with patch('psycopg.connect', wraps=psycopg.connect) as connect:
            with db.read_scope():
                with db.connect() as conn:
                    self.assertEqual(conn.execute('SHOW transaction_read_only').fetchone()[0], 'on')
                db.prefetch_latest('fixture', ['now', 'missing'])
                self.assertEqual(db.latest('fixture', 'now')['data']['value'], 1)
                self.assertIsNone(db.latest('fixture', 'missing'))
                self.assertFalse(slate(db, now=now)['recommendationsEnabled'])
                with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
                    db.save('fixture', 'now', {'value': 2}, now)
            self.assertEqual(connect.call_count, 1)
        db.save('fixture', 'now', {'value': 2}, now)
        with db.read_scope():
            self.assertEqual(db.latest('fixture')['data']['value'], 2)
