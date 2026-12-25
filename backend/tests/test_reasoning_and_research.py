from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.agent_cycle import run
from backend.ask import answer
from backend.basketball_research import college_context, nba_rotation
from backend.next_check import next_check, resolve
from backend.providers import Providers
from backend.reasoning import brief, validate, frozen_packet
from backend.research_view import slate
from backend.store import Store


class ReasoningResearchTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / 'test.sqlite')
        self.start = datetime(2026, 12, 10, 20, tzinfo=timezone.utc)
        self.now = self.start - timedelta(hours=1)
        self.client = Providers(self.store, lambda *a: self.fail('network'), lambda: self.now)

    def quotes(self, league):
        q = dict(eventId=league + '-game', home='Home', away='Away', league=league,
                 kickoff=self.start.isoformat(), market='Spread', bookKey='draftkings',
                 providerUpdatedAt=(self.now - timedelta(seconds=10)).isoformat(), timestampScope='market')
        return [dict(q, selection='Home', line=-4, odds=-110), dict(q, selection='Away', line=4, odds=-110)]

    def test_deterministic_reasoning_cites_frozen_sources_and_invents_nothing(self):
        self.store.save('odds', 'nfl:spreads', {'quotes': self.quotes('nfl')}, self.now)
        row = run(self.client)['leagues']['nfl']['decisions'][0]
        reasoning = row['reasoning']
        self.assertEqual(reasoning['mode'], 'deterministic')
        self.assertIsNone(reasoning['coverProbability'])
        self.assertTrue(reasoning['citations'])
        self.assertTrue(all(c['sourceUrl'].startswith('https://') for c in reasoning['citations']))
        packet = frozen_packet(row)
        rejected = validate({'thesis': 'Home is -9.5 at -150 with a 62% cover probability.',
                             'countercase': 'None.', 'invalidators': ['n/a'],
                             'citations': reasoning['citations']}, packet)
        self.assertIsNone(rejected)

    def test_llm_fallback_stays_green_without_a_key(self):
        row = {'decisionKey': '1:e', 'league': 'nba', 'eventId': 'e', 'home': 'Home', 'away': 'Away',
               'kickoff': self.start.isoformat(), 'savedAt': self.now.isoformat(),
               'sourceUrl': 'https://the-odds-api.com/liveapi/guides/v4/',
               'offers': [{'bookKey': 'draftkings', 'selection': 'Home', 'line': -4, 'odds': -110}],
               'evidence': [], 'moves': [], 'gaps': [], 'writeup': [
                   {'title': 'What changed', 'text': 'No verified movement.',
                    'sources': ['https://the-odds-api.com/liveapi/guides/v4/']}]}
        with patch.dict('os.environ', {}, clear=False):
            result = brief(row, transport=lambda packet: (_ for _ in ()).throw(RuntimeError('no llm')))
        self.assertEqual(result['mode'], 'deterministic')

    def test_nba_and_college_follow_ups_fail_closed_on_missing_sources(self):
        nba = next_check({'league': 'nba', 'home': 'Home', 'away': 'Away', 'evidence': [], 'moves': []})
        self.assertEqual(nba['kind'], 'verify_nba_availability')
        college = next_check({'league': 'ncaab', 'home': 'Home', 'away': 'Away', 'evidence': [],
                              'basketballResearch': college_context({'home': 'Home', 'away': 'Away'}, None)})
        self.assertEqual(college['kind'], 'verify_neutral_site')
        rotation = nba_rotation({'home': 'Home', 'away': 'Away', 'evidence': [
            {'kind': 'availability', 'team': 'Home', 'player': 'Star', 'status': 'Out',
             'sourceUrl': 'https://www.nba.com/players/injury-report'}]}, None)
        self.assertEqual(rotation['status'], 'unavailable')
        self.assertIn('healthy rotation', rotation['detail'])
        resolved = resolve(nba, [{'kind': 'availability', 'team': 'Home', 'sourceUrl': 'https://www.nba.com/x'},
                                 {'kind': 'availability', 'team': 'Away', 'sourceUrl': 'https://www.nba.com/x'}],
                           self.now, self.start)
        self.assertEqual(resolved['status'], 'resolved')

    def test_college_ratings_are_not_filled_with_league_averages(self):
        missing = college_context({'home': 'Home', 'away': 'Away'}, None)
        self.assertEqual(missing['efficiency']['status'], 'unavailable')
        verified = college_context({'home': 'Home', 'away': 'Away'}, {
            'data': {'sourceUrl': 'https://example.com/ratings', 'observedAt': self.now.isoformat(),
                     'teams': {'Home': {'adjEm': 12.2, 'pace': 68.1}, 'Away': {'adjEm': 4.4, 'pace': 71.0}}}})
        self.assertEqual(verified['efficiency']['status'], 'verified')
        self.assertEqual(verified['pace']['home'], 68.1)

    def test_cycle_saves_shadow_and_ask_uses_frozen_research(self):
        for league in ('nfl', 'nba', 'ncaab'):
            self.store.save('odds', league + ':spreads', {'quotes': self.quotes(league)}, self.now)
        report = run(self.client)
        self.assertTrue(self.store.recent('agent-shadow-forecast', 'nfl'))
        self.assertEqual(report['leagues']['nfl']['decisions'][0]['nextCheck']['kind'], 'verify_lineup')
        board = slate(self.store, now=self.now)
        self.assertFalse(board['demoFixtures'])
        reply = answer(self.store, 'Why this side for Home?', 'nfl', 'nfl-game', self.now)
        self.assertFalse(reply['demoFixtures'])
        self.assertTrue(reply['citations'])
        empty = answer(self.store, 'hello', now=self.now + timedelta(days=3))
        self.assertIn('No frozen', empty['answer'])


class ResearchApiTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / 'api.sqlite')

    def test_loopback_research_contract_and_login(self):
        env = {'RESEARCH_ALLOW_LOOPBACK_DEV': '1', 'RESEARCH_DB_PATH': self.path,
               'JUJU_OWNER_USER': 'alex', 'JUJU_OWNER_PASSWORD': 'correct-horse',
               'JUJU_AUTH_SECRET': 's' * 32}
        with patch.dict('os.environ', env, clear=True):
            from backend.api import app
            client = TestClient(app, client=('127.0.0.1', 1300))
            slate = client.get('/api/slate')
            self.assertEqual(slate.status_code, 200)
            self.assertFalse(slate.json()['demoFixtures'])
            asked = client.post('/api/ask', json={'question': 'What is on the slate?'})
            self.assertEqual(asked.status_code, 200)
            self.assertFalse(asked.json()['recommendationsEnabled'])
            denied = client.post('/api/auth/login', json={'username': 'alex', 'password': 'wrong'})
            self.assertEqual(denied.status_code, 401)
            ok = client.post('/api/auth/login', json={'username': 'alex', 'password': 'correct-horse'})
            self.assertEqual(ok.status_code, 200)
