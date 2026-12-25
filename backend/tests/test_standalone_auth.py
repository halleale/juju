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
