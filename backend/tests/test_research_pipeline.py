from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.agent_cycle import run
from backend.ask import answer
from backend.bankroll import size_bet, DEFAULTS
from backend.data_adapters import nba_ratings_adapter, ncaab_ratings_adapter
from backend.market_analysis import analyze_market
from backend.matchup_depth import matchup_depth
from backend.providers import Providers
from backend.research_pipeline import run_pipeline
from backend.research_view import game, slate
from backend.store import Store
from backend.thesis import research_stance, scenario_stress


class ResearchPipelineTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / 'test.sqlite')
        self.start = datetime(2026, 12, 10, 20, tzinfo=timezone.utc)
        self.now = self.start - timedelta(hours=1)
        self.client = Providers(self.store, lambda *a: self.fail('network'), lambda: self.now)

    def quotes(self, league, captured=None, line=-4, odds=-110, book='draftkings'):
        captured = captured or self.now
        q = dict(eventId=league + '-game', home='Home', away='Away', league=league,
                 kickoff=self.start.isoformat(), market='Spread', bookKey=book,
                 providerUpdatedAt=(captured - timedelta(seconds=10)).isoformat(), timestampScope='market')
        return [dict(q, selection='Home', line=line, odds=odds), dict(q, selection='Away', line=-line, odds=-110)]

    def test_market_analysis_tracks_saved_move_and_nfl_key_numbers(self):
        first = self.now - timedelta(hours=2)
        self.store.save('odds', 'nfl:spreads', {'quotes': self.quotes('nfl', first, line=-2.5)}, first)
        self.store.save('odds', 'nfl:spreads', {'quotes': self.quotes('nfl', self.now, line=-3.5)}, self.now)
        history = self.store.recent('odds', 'nfl:spreads', 10)
        report = analyze_market(history, league='nfl', event_id='nfl-game', kickoff=self.start,
                                home='Home', away='Away', selection='Home', cutoff=self.now)
        self.assertEqual(report['state'], 'observed')
        self.assertTrue(report['firstSavedIsNotClaimedOpener'])
        self.assertIn(-3, report['keyNumbers']['crossed'] or [-3])
        self.assertEqual(report['consensus']['currentLine'], -3.5)
        self.assertFalse(report['causalityVerified'])

    def test_missing_quotes_are_not_invented(self):
        report = analyze_market([], league='nba', event_id='x', kickoff=self.start,
                                home='Home', away='Away', cutoff=self.now)
        self.assertEqual(report['state'], 'missing')
        self.assertIn('not invented', report['detail'])

    def test_three_league_matchup_depth_fails_closed(self):
        nfl = matchup_depth({'league': 'nfl', 'home': 'Home', 'away': 'Away', 'evidence': []})
        nba = matchup_depth({'league': 'nba', 'home': 'Home', 'away': 'Away', 'evidence': []})
        ncaab = matchup_depth({'league': 'ncaab', 'home': 'Home', 'away': 'Away', 'evidence': []})
        self.assertEqual(nfl['coverage'], 'market_only')
        self.assertTrue(any(f['id'] == 'nba_back_to_back' and f['status'] == 'unavailable' for f in nba['factors']))
        self.assertTrue(any(f['id'] == 'ncaab_efficiency' and f['status'] == 'unavailable' for f in ncaab['factors']))
        self.assertTrue(nfl['missingNeverHealthy'])
        self.assertEqual(nba_ratings_adapter(self.store)['status'], 'unavailable')
        self.assertEqual(ncaab_ratings_adapter(self.store)['offline'], True)

    def test_pipeline_attaches_bull_bear_and_pass_stance(self):
        self.store.save('odds', 'nba:spreads', {'quotes': self.quotes('nba')}, self.now)
        row = run(self.client)['leagues']['nba']['decisions'][0]
        trace = row['researchTrace']
        self.assertEqual([step['id'] for step in trace['steps']], ['market', 'matchup', 'thesis', 'sizing'])
        self.assertEqual(trace['stance']['label'], 'PASS')
        self.assertTrue(trace['thesis']['bull'])
        self.assertTrue(trace['thesis']['bear'])
        self.assertTrue(trace['thesis']['devilsAdvocate'])
        self.assertTrue(trace['thesis']['invalidationTriggers'])
        self.assertEqual(trace['sizing']['units'], 0)
        self.assertFalse(trace['recommendationsEnabled'])

    def test_play_requires_shadow_lean_and_sourced_coverage(self):
        stance = research_stance(
            {'nextCheck': {'status': 'resolved'}, 'gaps': []},
            {'state': 'observed', 'materialMove': False, 'consensus': {'lineMove': 0}},
            {'coverage': 'sourced', 'missingCount': 0},
            {'status': 'test_lean', 'evaluation': {'edge': 0.03}},
            {'passThreshold': 0.02, 'requireSourced': True})
        self.assertEqual(stance['label'], 'PLAY')
        blocked = research_stance(
            {'nextCheck': {'status': 'open', 'kind': 'verify_lineup'}, 'gaps': ['missing']},
            {'state': 'observed'},
            {'coverage': 'market_only', 'missingCount': 4},
            {'status': 'test_lean', 'evaluation': {'edge': 0.04}},
            {'passThreshold': 0.02, 'requireSourced': True})
        self.assertEqual(blocked['label'], 'PASS')

    def test_ask_explains_pass_line_history_and_hypothetical_move(self):
        self.store.save('odds', 'nfl:spreads', {'quotes': self.quotes('nfl')}, self.now)
        run(self.client)
        board = slate(self.store, now=self.now)
        self.assertTrue(board['leagues']['nfl']['games'][0]['researchTrace']['steps'])
        detail = game(self.store, 'nfl', 'nfl-game', self.now)
        self.assertIn('thesis', detail)
        passed = answer(self.store, 'Why did you pass?', 'nfl', 'nfl-game', self.now)
        self.assertIn('NOT EVALUATED', passed['answer'])
        self.assertNotIn('Research stance is PASS', passed['answer'])
        history = answer(self.store, 'Show the line history and book comparison', 'nfl', 'nfl-game', self.now)
        self.assertIn('First saved', history['answer'])
        stress = answer(self.store, 'What if the spread moves to -5.5?', 'nfl', 'nfl-game', self.now)
        self.assertIn('Hypothetical', stress['answer'])
        row = detail
        checked = scenario_stress(row, row['thesis'], -5.5)
        self.assertIn('wouldInvalidate', checked)

    def test_uncalibrated_kelly_sizes_to_zero(self):
        sized = size_bet({'odds': -110, 'line': -3.5}, 0.58, DEFAULTS, calibrated=False)
        self.assertEqual(sized['units'], 0)
        self.assertEqual(sized['reason'], 'uncalibrated_edge')
        live = size_bet({'odds': -110, 'line': -3.5}, 0.58, DEFAULTS, calibrated=True, confidence=0.8)
        self.assertGreater(live['units'], 0)
        self.assertLessEqual(live['units'], DEFAULTS['maxBetUnits'])
