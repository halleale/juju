from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api import app
from backend.auth import COOKIE


class StandaloneAuthTests(TestCase):
    def test_owner_login_independent_of_cursor_and_gateway(self):
        with TemporaryDirectory() as tmp:
            env = {
                'JUJU_AUTH_MODE': 'local',
                'CURSOR_APP_ID': 'old-app',
                'JUJU_OWNER_USER': 'alex',
                'JUJU_OWNER_PASSWORD': 'test-only-password',
                'JUJU_AUTH_SECRET': 's' * 32,
                'JUJU_COOKIE_SECURE': '1',
                'RESEARCH_ALLOW_LOOPBACK_DEV': '1',
                'JUJU_TRUSTED_GATEWAY': '1',
                'JUJU_GATEWAY_SECRET': 'g' * 32,
                'RESEARCH_DB_PATH': str(Path(tmp) / 'research.sqlite'),
                'JUJU_HOSTED_WORKER': '0',
            }
            with patch.dict('os.environ', env, clear=True):
                client = TestClient(app, base_url='https://testserver', client=('127.0.0.1', 1300))
                status = client.get('/api/auth/status').json()
                self.assertTrue(status['loginEnabled'])
                self.assertFalse(status['hostedSignIn'])
                self.assertFalse(status['gatewayEnabled'])
                self.assertEqual(client.get('/api/slate').status_code, 401)
                self.assertEqual(client.get('/api/slate', headers={
                    'X-Juju-User': 'alex', 'X-Juju-Gateway-Secret': 'g' * 32,
                    'X-Cursor-Identity-V2': 'untrusted.value.here',
                }).status_code, 401)
                self.assertEqual(client.post('/api/auth/login', json={
                    'username': 'alex', 'password': 'wrong',
                }).status_code, 401)
                logged_in = client.post('/api/auth/login', json={
                    'username': 'alex', 'password': 'test-only-password',
                })
                self.assertEqual(logged_in.status_code, 200)
                cookie = logged_in.headers['set-cookie']
                self.assertIn('HttpOnly', cookie)
                self.assertIn('Secure', cookie)
                self.assertIn(COOKIE, cookie)
                self.assertEqual(client.get('/api/slate').status_code, 200)
                self.assertEqual(client.get('/api/session').json()['mode'], 'user')

    def test_keys_present_cannot_trigger_provider_on_open_refresh_or_cron(self):
        with TemporaryDirectory() as tmp:
            env = {
                'JUJU_AUTH_MODE': 'local', 'JUJU_OWNER_USER': 'alex',
                'JUJU_OWNER_PASSWORD': 'test-only-password', 'JUJU_AUTH_SECRET': 's' * 32,
                'JUJU_COOKIE_SECURE': '1', 'RESEARCH_DB_PATH': str(Path(tmp) / 'research.sqlite'),
                'JUJU_SAMPLE_DATA': '0', 'JUJU_RUNTIME_ROLE': 'web', 'JUJU_HOSTED_WORKER': '1',
                'JUJU_LIVE_COLLECTION': '1', 'JUJU_LIVE_AI_RESEARCH': '1',
                'ODDS_API_KEY': 'fixture-only', 'OPENAI_API_KEY': 'fixture-only',
                'CRON_SECRET': 'fixture-secret-1234567890',
            }
            from backend.store import Store
            fixture_store = Store(Path(tmp) / 'research.sqlite')
            # Use an explicit isolated store for the route test; production-role
            # open_store still requires PostgreSQL.
            with patch.dict('os.environ', env, clear=True), patch('backend.hosted.open_store', return_value=fixture_store), patch('backend.store.open_store', return_value=fixture_store), patch('urllib.request.urlopen', side_effect=AssertionError('unexpected external call')) as outbound:
                with TestClient(app, base_url='https://testserver') as client:
                    self.assertEqual(client.get('/api/slate').status_code, 401)
                    self.assertEqual(client.post('/api/auth/login', json={'username':'alex','password':'test-only-password'}).status_code, 200)
                    for path in ('/api/slate','/api/ops','/api/performance','/api/feed','/api/learning'):
                        self.assertEqual(client.get(path).status_code, 200)
                    for stage in ('all','odds','research'):
                        r=client.post('/api/refresh?stage='+stage)
                        self.assertEqual(r.status_code,200)
                        self.assertEqual(r.json()['reason'],'standalone_worker_owns_collection')
                    r=client.get('/api/cron/cycle', headers={'Authorization':'Bearer '+env['CRON_SECRET']})
                    self.assertEqual(r.status_code,200)
                    self.assertEqual(r.json()['receipt']['status'],'held')
                    self.assertEqual(client.post('/api/ask',json={'question':'What is the current status?'}).status_code,200)
                self.assertEqual(outbound.call_count,0)
                from backend.store import open_store
                with open_store().connect() as db:
                    for table in ('usage','provider_claims','ai_research_claims'):
                        self.assertEqual(db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0],0)
