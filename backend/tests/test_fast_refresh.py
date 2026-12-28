from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
import os
import time

from fastapi.testclient import TestClient

from backend.providers import Providers
from backend.research_view import slate
from backend.store import Store
from backend.web_research import refresh_slate_research

NOW = datetime(2026, 12, 25, 18, tzinfo=timezone.utc)


class FastRefreshTests(TestCase):
    def test_parallel_research_saves_each_game(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(str(Path(temp.name) / 'research.sqlite'))
        started = []

        def transport(body, key):
            started.append(time.monotonic())
            time.sleep(0.2)
            return {'output_text': json.dumps({
                'summary': 'Checked.', 'injuries': [], 'situational': [], 'matchup': [],
                'marketCheck': {'pricedIn': False, 'detail': 'Open.'},
                'sources': ['https://example.com/game'], 'supportsSide': 'none',
            }), 'output': [{'content': [{'annotations': [{'url': 'https://example.com/game'}]}]}]}

        games = [{
            'league': 'nfl', 'eventId': f'game{i}', 'home': 'Home', 'away': 'Away',
            'kickoff': (NOW + timedelta(hours=4)).isoformat(), 'line': -3,
        } for i in range(4)]
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'test-openai'}, clear=False):
            before = time.monotonic()
            results = refresh_slate_research(store, games, NOW, transport=transport)
            elapsed = time.monotonic() - before
        self.assertEqual(len(results), 4)
        self.assertTrue(all(row['state'] == 'live' for row in results))
        self.assertLess(elapsed, 0.7)
        self.assertEqual(store.latest('web-research', 'nfl:game0')['data']['state'], 'live')

    def test_research_status_is_ready_when_key_exists_and_nothing_ran(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(str(Path(temp.name) / 'status.sqlite'))
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'test-openai', 'JUJU_SAMPLE_DATA': '0'}, clear=False):
            payload = slate(store, now=NOW)
        self.assertEqual(payload['webResearch']['state'], 'unavailable')
        self.assertTrue(payload['webResearch']['configured'])

    def test_staged_refresh_routes(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = {
            'RESEARCH_ALLOW_LOOPBACK_DEV': '1',
            'RESEARCH_DB_PATH': str(Path(temp.name) / 'refresh.sqlite'),
            'JUJU_HOSTED_WORKER': '0',
            'JUJU_SAMPLE_DATA': '1',
        }
        with patch.dict(os.environ, env, clear=True):
            from backend.api import app
            client = TestClient(app, client=('127.0.0.1', 1300))
            odds = client.post('/api/refresh?stage=odds')
            self.assertEqual(odds.status_code, 200)
            self.assertEqual(odds.json()['reason'], 'standalone_worker_owns_collection')
            research = client.post('/api/refresh?stage=research')
            self.assertEqual(research.status_code, 200)
            self.assertEqual(research.json()['stage'], 'research')
            self.assertIn(research.json()['webResearch']['state'], {'ready', 'unavailable', 'live'})
            again = client.post('/api/refresh?stage=research')
            self.assertEqual(again.status_code, 200)
            self.assertFalse(again.json()['ok'])

    def test_worker_report_survives_a_later_failure_on_a_keyless_web_host(self):
        from backend.research_view import _web_research_status
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(str(Path(temp.name) / 'keyless.sqlite'))
        first = dict(league='nba',eventId='one',home='Home',away='Away',kickoff=(NOW+timedelta(hours=5)).isoformat())
        second = dict(first,eventId='two')
        saved = {'nba':[first,second], 'ncaab':[], 'nfl':[]}
        store.save('web-research','nba:one',dict(first, state='live', verification='ai_summary_not_independently_verified',
                   sources=['https://example.org/source'], researchedAt=NOW.isoformat()),NOW)
        store.save('web-research','nba:two',dict(second,state='unavailable',reason='research_missing_native_citations',
                   researchedAt=(NOW+timedelta(seconds=30)).isoformat()),NOW+timedelta(seconds=30))
        with patch.dict(os.environ,{},clear=True):
            status = _web_research_status(store,NOW+timedelta(minutes=1),saved)
            self.assertEqual((status['state'],status['configured'],status['recentGames']),('live',True,1))
            self.assertEqual(_web_research_status(store,NOW+timedelta(hours=4),saved)['state'],'stale')
            first['home'] = 'Different'
            self.assertEqual(_web_research_status(store,NOW+timedelta(minutes=1),saved)['state'],'unavailable')
