from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.agent_cycle import run
from backend.bankroll import load_settings, save_settings, slate_exposure
from backend.learning import ensure_lifecycle, head_to_head, promote, rollback
from backend.lessons import classify_grade, record_lessons
from backend.providers import Providers
from backend.reeval import feed, monitor
from backend.store import Store
from backend.worker import cycle


class LearningBankrollWorkerTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'test.sqlite'
        self.store = Store(self.path)
        self.start = datetime(2026, 12, 10, 20, tzinfo=timezone.utc)
        self.now = self.start - timedelta(hours=1)
        self.client = Providers(self.store, lambda *a: self.fail('network'), lambda: self.now)

    def quotes(self, league, captured=None, line=-4, odds=-110):
        captured = captured or self.now
        q = dict(eventId=league + '-game', home='Home', away='Away', league=league,
                 kickoff=self.start.isoformat(), market='Spread', bookKey='draftkings',
                 providerUpdatedAt=(captured - timedelta(seconds=10)).isoformat(), timestampScope='market',
                 capturedAt=captured.isoformat())
        return [dict(q, selection='Home', line=line, odds=odds), dict(q, selection='Away', line=-line, odds=-110)]

    def test_champion_challenger_seed_and_guarded_promotion(self):
        champion, challenger = ensure_lifecycle(self.store, self.now)
        self.assertEqual(champion['version'], 'champion-v1')
        self.assertEqual(challenger['status'], 'shadow')
        denied = promote(self.store, challenger['version'], self.now, confirm=False)
        self.assertEqual(denied['reason'], 'confirmation_required')
        blocked = promote(self.store, challenger['version'], self.now, confirm=True)
        self.assertEqual(blocked['reason'], 'sample_or_metric_guard')
        board = head_to_head(self.store, self.now)
        self.assertFalse(board['promotionEligible'])
        rolled = rollback(self.store, self.now, confirm=True)
        self.assertEqual(rolled['reason'], 'no_prior_champion')

    def test_bankroll_settings_are_append_only_and_caps_warn(self):
        save_settings(self.store, {'bankroll': 2000, 'maxDailyUnits': 2}, self.now)
        settings = load_settings(self.store)
        self.assertEqual(settings['bankroll'], 2000)
        save_settings(self.store, {'bankroll': 1500}, self.now + timedelta(minutes=1))
        self.assertEqual(load_settings(self.store)['bankroll'], 1500)
        self.assertEqual(len(self.store.recent('agent-bankroll-settings', 'current')), 2)
        exposure = slate_exposure([
            {'league': 'nba', 'eventId': 'a', 'home': 'Home', 'away': 'Away', 'sizing': {'units': 1.5}},
            {'league': 'nba', 'eventId': 'b', 'home': 'Home', 'away': 'Other', 'sizing': {'units': 1.5}},
        ], settings)
        self.assertTrue(any('Home' in w for w in exposure['warnings']))

    def test_postmortem_separates_process_error_from_variance(self):
        process = classify_grade(
            {'decisionKey': '1', 'eventId': 'e', 'league': 'nfl', 'home': 'Home', 'away': 'Away',
             'gaps': ['Home: no verified player status shown.'], 'savedAt': self.now.isoformat()},
            {'offers': [{'settlement': 'loss', 'clv': {'clv': -0.03}}]})
        self.assertEqual(process['classification'], 'process_error')
        self.assertEqual(process['subtype'], 'missed_injury')
        variance = classify_grade(
            {'decisionKey': '2', 'eventId': 'e2', 'league': 'nba', 'home': 'Home', 'away': 'Away',
             'gaps': [], 'savedAt': self.now.isoformat(), 'nextCheck': {'status': 'resolved'}},
            {'offers': [{'settlement': 'loss', 'clv': {'clv': 0.02}}]})
        self.assertEqual(variance['classification'], 'variance')

    def test_worker_reevaluates_material_line_move_and_writes_feed(self):
        self.store.save('odds', 'nfl:spreads', {'quotes': self.quotes('nfl')}, self.now)
        run(self.client)
        later = self.now + timedelta(minutes=10)
        self.client.clock = lambda: later
        self.store.save('odds', 'nfl:spreads', {'quotes': self.quotes('nfl', later, line=-5.5)}, later)
        events = monitor(self.store, later, persist=True)
        self.assertTrue(any(e['trigger'] == 'line_move' or e['kind'] == 'line_move' for e in events))
        self.assertTrue(feed(self.store))
        receipt = cycle(self.client, collect=False)
        self.assertEqual(receipt['status'], 'ok')
        self.assertIn('reevaluations', receipt)
        self.assertEqual(len(self.store.recent('agent-decision', 'nfl')), 1)

    def test_lessons_persist_after_grading_window(self):
        decision = {'decisionKey': 'k', 'eventId': 'nba-game', 'league': 'nba', 'home': 'Home', 'away': 'Away',
                    'kickoff': self.start.isoformat(), 'savedAt': self.now.isoformat(),
                    'gaps': ['Home: no verified player status shown.'], 'offers': []}
        self.store.save('agent-decision', 'nba', decision, self.now)
        self.store.save('agent-settlement', 'nba', {
            'decisionKey': 'k', 'eventId': 'nba-game',
            'offers': [{'settlement': 'loss', 'clv': {'clv': -0.01}, 'selection': 'Home', 'odds': -110}],
        }, self.now)
        written = record_lessons(self.store, self.now)
        self.assertTrue(written)
        self.assertEqual(record_lessons(self.store, self.now), [])

    def test_learning_and_feed_api_contracts(self):
        env = {'RESEARCH_ALLOW_LOOPBACK_DEV': '1', 'RESEARCH_DB_PATH': str(self.path)}
        with patch.dict('os.environ', env, clear=True):
            from backend.api import app
            client = TestClient(app, client=('127.0.0.1', 1300))
            learning = client.get('/api/learning')
            self.assertEqual(learning.status_code, 200)
            self.assertIn('headToHead', learning.json())
            feed_res = client.get('/api/feed')
            self.assertEqual(feed_res.status_code, 200)
            self.assertIn('events', feed_res.json())
            denied = client.post('/api/learning/promote', json={'challengerVersion': 'challenger-pass-025', 'confirm': False})
            self.assertEqual(denied.status_code, 409)
            bankroll = client.post('/api/bankroll', json={'bankroll': 1200, 'kellyFraction': 0.2})
            self.assertEqual(bankroll.status_code, 200)
            self.assertEqual(bankroll.json()['settings']['bankroll'], 1200)
            rollback_denied = client.post('/api/learning/rollback', json={'confirm': False})
            self.assertEqual(rollback_denied.status_code, 409)
