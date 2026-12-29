from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.agent_cycle import normalize_finals, run
from backend.clv import grade_clv
from backend.performance import league_performance
from backend.postmortem import weekly_postmortem
from backend.providers import Providers, SPORTS
from backend.store import Store
from backend.worker import cycle


class ClvPerformanceWorkerTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / 'test.sqlite')
        self.start = datetime(2026, 12, 14, 20, tzinfo=timezone.utc)  # Monday
        self.now = self.start - timedelta(hours=1)
        self.client = Providers(self.store, lambda *a: self.fail('network'), lambda: self.now)

    def quotes(self, league, captured=None, line=-4, odds=-110):
        captured = captured or self.now
        q = dict(eventId=league + '-game', home='Home', away='Away', league=league,
                 kickoff=self.start.isoformat(), market='Spread', bookKey='draftkings',
                 providerUpdatedAt=(captured - timedelta(seconds=10)).isoformat(), timestampScope='market',
                 capturedAt=captured.isoformat())
        return [dict(q, selection='Home', line=line, odds=odds), dict(q, selection='Away', line=-line, odds=-110)]

    def test_grading_records_clv_without_inventing_a_close(self):
        self.store.save('odds', 'nfl:spreads', {'quotes': self.quotes('nfl')}, self.now)
        run(self.client)
        close_at = self.start - timedelta(minutes=3)
        self.store.save('odds', 'nfl:spreads', {'quotes': self.quotes('nfl', close_at, line=-5, odds=-105)}, close_at)
        missing = grade_clv([], {'eventId': 'nfl-game', 'home': 'Home', 'away': 'Away', 'selection': 'Home',
                                 'bookKey': 'draftkings', 'line': -4, 'odds': -110,
                                 'capturedAt': self.now.isoformat(),
                                 'providerUpdatedAt': (self.now - timedelta(seconds=10)).isoformat(),
                                 'kickoff': self.start.isoformat()}, self.start)
        self.assertIsNone(missing['clv'])
        self.now = self.start + timedelta(hours=4)
        finals = normalize_finals([dict(id='nfl-game', sport_key=SPORTS['nfl'], home_team='Home', away_team='Away',
                                        commence_time=self.start.isoformat(),
                                        last_update=(self.start + timedelta(hours=3)).isoformat(),
                                        completed=True, scores=[{'name': 'Home', 'score': '24'},
                                                                {'name': 'Away', 'score': '20'}])], 'nfl', self.now)
        self.store.save('odds-finals', 'nfl', {'results': finals}, self.now)
        graded = run(self.client)['leagues']['nfl']['settlements'][0]['offers'][0]
        self.assertIn('clv', graded)
        self.assertIn(graded['clv']['state'], {'near_close_saved', 'no_near_close_quote', 'unverified_entry'})

    def test_performance_and_weekly_proposal_do_not_mutate_weights(self):
        self.store.save('odds', 'nba:spreads', {'quotes': self.quotes('nba')}, self.now)
        run(self.client)
        self.now = self.start + timedelta(hours=4)
        finals = normalize_finals([dict(id='nba-game', sport_key=SPORTS['nba'], home_team='Home', away_team='Away',
                                        commence_time=self.start.isoformat(),
                                        last_update=(self.start + timedelta(hours=3)).isoformat(),
                                        completed=True, scores=[{'name': 'Home', 'score': '110'},
                                                                {'name': 'Away', 'score': '120'}])], 'nba', self.now)
        self.store.save('odds-finals', 'nba', {'results': finals}, self.now)
        run(self.client)
        stats = league_performance(self.store, 'nba', self.now)
        self.assertGreaterEqual(stats['gradedOffers'], 1)
        review = weekly_postmortem(self.store, self.now)
        self.assertFalse(review['proposal']['autoApplied'])
        self.assertEqual(review['proposal']['status'], 'proposed')
        self.assertTrue(self.store.latest('agent-change-proposal'))

    def test_worker_writes_coverage_receipts(self):
        receipt = cycle(self.client, collect=False)
        self.assertEqual(receipt['status'], 'ok')
        self.assertIn('nfl', receipt['leagues'])
        saved = self.store.latest('scheduler-receipt', 'worker')
        self.assertEqual(saved['data']['status'], 'ok')

    def test_unexpected_failure_replaces_previous_healthy_receipt_without_error_details(self):
        from unittest.mock import patch
        from backend.operational_status import worker_health
        cycle(self.client, collect=False, interval_seconds=300)
        self.assertTrue(worker_health(self.store, self.now)['healthy'])
        with patch('backend.worker._cycle', side_effect=RuntimeError('private database detail')):
            with self.assertRaises(RuntimeError):
                cycle(self.client, collect=False, interval_seconds=300)
        failed = self.store.latest('scheduler-receipt', 'worker')['data']
        self.assertEqual(failed['status'], 'failed')
        self.assertFalse(worker_health(self.store, self.now)['healthy'])
        self.assertNotIn('private database detail', str(failed))

    def test_busy_worker_does_not_replace_healthy_receipt(self):
        cycle(self.client, collect=False)
        previous = self.store.latest('scheduler-receipt', 'worker')
        with self.store.exclusive('agent'):
            self.assertEqual(cycle(self.client, collect=False)['status'], 'busy')
        self.assertEqual(self.store.latest('scheduler-receipt', 'worker'), previous)

    def test_separate_research_only_on_local_ceiling_with_matching_schedule(self):
        from unittest.mock import patch
        from backend.agent_cycle import CycleBudgetExceeded
        from backend.store import BudgetExceeded
        row = self.quotes('nba')[0]
        self.store.save('provider-events','nba',dict(events=[row],source='The Odds API events',
                        providerCoverageOnly=True),self.now)
        env = {'JUJU_STAGING_RESEARCH_PILOT':'1','JUJU_AI_TRIAL_CAP_MICROS':'6000000'}
        with patch.dict('os.environ',env), patch('backend.worker.run',side_effect=CycleBudgetExceeded()) as run_cycle, \
             patch('backend.worker.saved_upcoming_all',return_value=[row,dict(row,away='Wrong')]), \
             patch('backend.web_research.refresh_slate_research',return_value=[]) as research:
            result = cycle(self.client, collect=True)
            self.assertEqual(result['status'],'budget_blocked')
            self.assertEqual([g['away'] for g in research.call_args.args[1]],['Away'])
            run_cycle.side_effect = BudgetExceeded()
            cycle(self.client,collect=True)
            research.assert_called_once()
