from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.llm_key import llm_api_key
from backend.sample_data import ensure_sample_data
from backend.store import Store


class HostedAppTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / 'hosted.sqlite')
        self.dist = Path(self.temp.name) / 'dist'
        (self.dist / 'assets').mkdir(parents=True)
        (self.dist / 'index.html').write_text('<!doctype html><title>Juju</title><div id="root"></div>', encoding='utf-8')
        (self.dist / 'assets' / 'app.js').write_text('console.log("juju")', encoding='utf-8')
        (self.dist / 'favicon.svg').write_text('<svg></svg>', encoding='utf-8')

    def test_openai_key_is_an_llm_fallback(self):
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'fallback-key'}, clear=True):
            self.assertEqual(llm_api_key(), 'fallback-key')
        with patch.dict('os.environ', {'JUJU_LLM_API_KEY': 'primary', 'OPENAI_API_KEY': 'fallback-key'}, clear=True):
            self.assertEqual(llm_api_key(), 'primary')

    def test_sample_data_seeds_labeled_offline_rows(self):
        store = Store(self.path)
        with patch.dict('os.environ', {'JUJU_SAMPLE_DATA': '1'}, clear=False):
            self.assertTrue(ensure_sample_data(store))
            snap = store.latest('odds', 'nfl:spreads')
            self.assertTrue(snap['data']['sample'])
            self.assertEqual(store.latest('agent-decision', 'nfl')['data']['away'], 'Sample Coast')

    def test_production_bundle_and_spa_routes_share_one_port(self):
        env = {
            'RESEARCH_ALLOW_LOOPBACK_DEV': '1',
            'RESEARCH_DB_PATH': self.path,
            'JUJU_WEB_DIST': str(self.dist),
            'JUJU_SAMPLE_DATA': '1',
            'JUJU_HOSTED_WORKER': '0',
        }
        with patch.dict('os.environ', env, clear=True):
            from backend.api import app
            client = TestClient(app, client=('127.0.0.1', 1300))
            self.assertEqual(client.get('/health').status_code, 200)
            self.assertIn('Juju', client.get('/').text)
            self.assertEqual(client.get('/feed').status_code, 200)
            self.assertEqual(client.get('/assets/app.js').status_code, 200)
            slate = client.get('/api/slate')
            self.assertEqual(slate.status_code, 200)
            body = slate.json()
            self.assertTrue(body['demoFixtures'])
            self.assertGreaterEqual(len(body['leagues']['nfl']['games']), 1)
            game = body['leagues']['nfl']['games'][0]
            detail = client.get(f"/api/games/nfl/{game['eventId']}")
            self.assertEqual(detail.status_code, 200)
            asked = client.post('/api/ask', json={'question': 'What is on the slate?'})
            self.assertEqual(asked.status_code, 200)
            self.assertEqual(client.get('/api/feed').status_code, 200)
            self.assertEqual(client.get('/api/performance').status_code, 200)

    def test_published_root_renders_without_a_viewer_or_database_url(self):
        env = {
            'CURSOR_APP_ID': 'app_test',
            'RESEARCH_DB_PATH': self.path,
            'JUJU_WEB_DIST': str(self.dist),
            'JUJU_HOSTED_WORKER': '0',
        }
        with patch.dict('os.environ', env, clear=True):
            from backend.api import app
            client = TestClient(app)
            home = client.get('/')
            self.assertEqual(home.status_code, 200)
            self.assertEqual(home.headers['content-type'], 'text/html; charset=utf-8')
            self.assertNotIn('content-disposition', home.headers)
            self.assertIn('Juju', home.text)
            self.assertNotIn('registerRootComponent', home.text)
            head = client.head('/')
            self.assertEqual(head.status_code, 200)
            self.assertEqual(head.headers['content-type'], 'text/html; charset=utf-8')
            asset = client.get('/assets/app.js')
            self.assertEqual(asset.status_code, 200)
            self.assertEqual(asset.headers['content-type'], 'application/javascript; charset=utf-8')
            self.assertNotIn('content-disposition', asset.headers)
            status = client.get('/api/auth/status')
            self.assertEqual(status.status_code, 200)
            self.assertTrue(status.json()['hostedSignIn'])
            self.assertFalse(status.json()['loginEnabled'])
            denied = client.get('/api/slate')
            self.assertEqual(denied.status_code, 401)
            self.assertEqual(denied.headers['content-type'].split(';')[0], 'application/json')
            rewritten = client.get('/app')
            self.assertEqual(rewritten.status_code, 200)
            self.assertIn('text/html', rewritten.headers['content-type'])

    def test_missing_build_still_returns_html_for_a_signed_out_visitor(self):
        missing = Path(self.temp.name) / 'missing-dist'
        env = {
            'CURSOR_APP_ID': 'app_test',
            'RESEARCH_DB_PATH': self.path,
            'JUJU_WEB_DIST': str(missing),
            'JUJU_HOSTED_WORKER': '0',
        }
        with patch.dict('os.environ', env, clear=True):
            from backend.api import app
            home = TestClient(app).get('/')
            self.assertEqual(home.status_code, 200)
            self.assertEqual(home.headers['content-type'], 'text/html; charset=utf-8')
            self.assertIn('<title>juju</title>', home.text)

    def test_published_app_rejects_owner_password_login(self):
        env = {
            'CURSOR_APP_ID': 'app_test',
            'RESEARCH_DB_PATH': self.path,
            'JUJU_WEB_DIST': str(self.dist),
            'JUJU_HOSTED_WORKER': '0',
            'JUJU_OWNER_USER': 'alex',
            'JUJU_OWNER_PASSWORD': 'correct-horse',
            'JUJU_AUTH_SECRET': 's' * 32,
        }
        with patch.dict('os.environ', env, clear=True):
            from backend.api import app
            from backend.auth import COOKIE, issue_token
            client = TestClient(app)
            denied = client.post('/api/auth/login', json={'username': 'alex', 'password': 'correct-horse'})
            self.assertEqual(denied.status_code, 401)
            self.assertNotIn(COOKIE, denied.cookies)
            client.cookies.set(COOKIE, issue_token('alex'))
            self.assertEqual(client.get('/api/slate').status_code, 401)
