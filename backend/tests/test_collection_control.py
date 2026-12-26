import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.collection_control import runtime_role, live_worker
from backend.providers import Providers, request
from backend.store import BudgetExceeded, Store, open_store
from backend.worker import cycle
from backend.web_research import call_openai
from backend.hosted import hosted_worker_enabled


class CollectionControlTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(str(Path(temp.name) / 'test.sqlite'))

    def test_default_real_transport_never_reaches_network(self):
        with patch.dict(os.environ, {'ODDS_API_KEY': 'fixture', 'OPENAI_API_KEY': 'fixture'}, clear=True), \
                patch('backend.providers.urllib.request.urlopen') as net, patch('backend.web_research.urlopen') as ai:
            self.assertEqual(runtime_role(), 'web')
            self.assertFalse(live_worker())
            for work in (lambda: Providers(self.db).odds('nfl'), lambda: Providers(self.db).events('nfl'),
                         lambda: request('https://api.the-odds-api.com/v4/sports/')):
                with self.assertRaises(BudgetExceeded):
                    work()
            self.assertEqual(cycle(Providers(self.db), collect=True)['status'], 'held')
            self.assertEqual(call_openai({'league': 'nba'})['reason'], 'paid_research_held_pending_budget_reconciliation')
            net.assert_not_called()
            ai.assert_not_called()

    def test_even_enabled_worker_requires_shared_postgres(self):
        with patch.dict(os.environ, {'JUJU_RUNTIME_ROLE': 'worker', 'JUJU_LIVE_COLLECTION': '1',
                                    'ODDS_API_KEY': 'fixture'}, clear=True), patch('backend.providers.urllib.request.urlopen') as net:
            self.assertTrue(live_worker())
            self.assertFalse(hosted_worker_enabled())
            with self.assertRaises(ValueError):
                open_store()
            self.assertEqual(cycle(Providers(self.db), collect=True)['status'], 'held')
            net.assert_not_called()

    def test_explicit_web_role_no_database_fallback(self):
        with patch.dict(os.environ, {'JUJU_RUNTIME_ROLE': 'web', 'JUJU_LIVE_COLLECTION': '1',
                                    'JUJU_HOSTED_WORKER': '1', 'CURSOR_APP_ID': 'fixture'}, clear=True):
            self.assertFalse(live_worker())
            self.assertFalse(hosted_worker_enabled())
            with self.assertRaises(ValueError):
                open_store()
            with self.db.connect() as db:
                self.assertIsNone(db.execute('SELECT * FROM provider_control').fetchone())
                self.assertIsNone(db.execute('SELECT * FROM provider_claims').fetchone())

    def test_quota_key_is_urlencoded_not_header(self):
        from urllib.parse import urlsplit, parse_qs
        from backend.collection_control import quota_status_url
        from backend.live_pilot import available_credits
        self.assertEqual(parse_qs(urlsplit(quota_status_url('key+?&')).query), {'apiKey': ['key+?&']})
        seen = []
        def fake(url, headers=None):
            seen.append(url)
            return b'[]', {'x-requests-remaining': '100', 'x-requests-last': '0'}
        with patch.dict(os.environ, {'ODDS_API_KEY': 'fixture+?&'}, clear=True):
            self.assertEqual(available_credits(Providers(self.db, fake)), 100)
        self.assertEqual(parse_qs(urlsplit(seen[0]).query), {'apiKey': ['fixture+?&']})

    def test_readiness_public_and_fails_closed_without_production_db(self):
        from fastapi.testclient import TestClient
        from backend.api import app
        with patch.dict(os.environ, {'JUJU_RUNTIME_ROLE': 'web'}, clear=True), \
                patch('backend.providers.urllib.request.urlopen') as net:
            client = TestClient(app)
            response = client.get('/ready')
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json(), {'status': 'unavailable'})
            self.assertEqual(client.get('/health').status_code, 200)
            net.assert_not_called()
        with patch.dict(os.environ, {'RESEARCH_DB_PATH': self.db.path}, clear=True):
            self.assertEqual(TestClient(app).get('/ready').json(), {'status': 'ready'})

    def test_postgres_schema_lock_precedes_ddl(self):
        from contextlib import contextmanager
        statements = []
        class FakeConnection:
            def execute(self, statement, params=None):
                statements.append(statement)
                return self
            def fetchone(self):
                return (0,)
        @contextmanager
        def fake_connect():
            yield FakeConnection()
        store = object.__new__(Store)
        store.backend = 'postgres'
        store.connect = fake_connect
        store._init_schema()
        self.assertEqual(statements[:2], ['SELECT pg_advisory_xact_lock(87236402)', 'SELECT pg_advisory_xact_lock(87236404)'])
        self.assertIn('CREATE TABLE IF NOT EXISTS', statements[2])
        self.assertIn('INSERT INTO schema_migrations', statements[-1])
