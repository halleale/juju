from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import json

from backend.picks import build_pick
from backend.store import Store
from backend.web_research import call_openai, refresh_slate_research, research_game

NOW = datetime(2026, 12, 25, 18, tzinfo=timezone.utc)


def sharp(edge_odds=-105, fair=0.56):
    return {
        'state': 'observed',
        'fairHomeProb': fair,
        'fairAwayProb': round(1 - fair, 4),
        'fairHomeLine': -3.5,
        'fairAwayLine': 3.5,
        'bestUsOffer': {'bookKey': 'fanduel', 'selection': 'Home', 'line': -2.5, 'odds': edge_odds},
        'edgeVsSharp': None,
    }


class ResearchAndPickTests(TestCase):
    def test_openai_web_search_payload_is_parsed_and_cached(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(str(Path(temp.name) / 'research.sqlite'))
        calls = []

        def transport(body, key):
            calls.append(json.loads(body))
            self.assertEqual(key, 'test-openai')
            return {
                'output_text': json.dumps({
                    'summary': 'Home quarterback is confirmed active.',
                    'injuries': [{'detail': 'Home QB active', 'sourceUrl': 'https://example.com/injury'}],
                    'situational': [],
                    'matchup': [],
                    'marketCheck': {'pricedIn': False, 'detail': 'The line has not fully moved.'},
                    'sources': ['https://example.com/injury'],
                    'supportsSide': 'home',
                }),
                'output': [{'content': [{'text': '', 'annotations': [{'url': 'https://example.com/injury'}]}]}],
            }

        game = {'league': 'nfl', 'eventId': 'game1', 'home': 'Home', 'away': 'Away',
                'kickoff': (NOW + timedelta(hours=5)).isoformat(), 'line': -3.5}
        import os
        from unittest.mock import patch
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'test-openai'}, clear=False):
            saved = research_game(store, game, NOW, transport=transport, force=True)
            again = research_game(store, game, NOW, transport=transport)
        self.assertEqual(saved['state'], 'live')
        self.assertEqual(saved['supportsSide'], 'home')
        self.assertIn('https://example.com/injury', saved['sources'])
        self.assertEqual(calls[0]['tools'], [{'type': 'web_search'}])
        self.assertEqual(again['summary'], saved['summary'])
        self.assertEqual(len(calls), 1)

    def test_identity_mismatch_and_live_hold_preserve_saved_evidence(self):
        import os
        from unittest.mock import patch
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(str(Path(temp.name) / 'held.sqlite'))
        game = {'league': 'nfl', 'eventId': 'game1', 'home': 'Home', 'away': 'Away',
                'kickoff': (NOW + timedelta(hours=1)).isoformat(), 'line': -3.5}
        saved = {**game, 'state': 'live', 'verification': 'ai_summary_not_independently_verified',
                 'researchedAt': NOW.isoformat(), 'summary': 'Saved candidate evidence.'}
        store.save('web-research', 'nfl:game1', saved, NOW)
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'fixture-key', 'JUJU_LIVE_AI_RESEARCH': '0'}, clear=False), \
                patch('backend.ai_budget._post', side_effect=AssertionError('network called')) as paid:
            self.assertEqual(research_game(store, game, NOW), saved)
            for revised in ({**game, 'away': 'Changed'}, {**game, 'line': -4.5}):
                self.assertEqual(research_game(store, revised, NOW)['state'], 'unavailable')
            self.assertEqual(research_game(store, game, NOW, force=True)['state'], 'unavailable')
            paid.assert_not_called()
        self.assertEqual(store.latest('web-research', 'nfl:game1')['data'], saved)

    def test_missing_key_and_bad_payload_stay_unavailable(self):
        import os
        from unittest.mock import patch
        with patch.dict(os.environ, {'OPENAI_API_KEY': '', 'JUJU_LLM_API_KEY': ''}, clear=False):
            missing = call_openai({'league': 'nba', 'home': 'Home', 'away': 'Away'})
        self.assertEqual(missing['state'], 'unavailable')
        self.assertEqual(missing['reason'], 'openai_key_unset')

        def transport(body, key):
            return {'output_text': 'not json'}
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'test-openai'}, clear=False):
            bad = call_openai({'league': 'nba', 'home': 'Home', 'away': 'Away'}, transport=transport)
        self.assertEqual(bad['state'], 'unavailable')

    def test_market_and_live_research_do_not_unlock_predictions(self):
        row = {'home': 'Home', 'away': 'Away', 'featuredOffer': {'selection': 'Home', 'line': -2.5, 'odds': -105, 'bookKey': 'fanduel'}}
        research = {'state': 'live', 'supportsSide': 'home', 'summary': 'Home is healthier.',
                    'sources': ['https://example.com/note'], 'marketCheck': {'pricedIn': False, 'detail': 'Not priced in.'}}
        pick = build_pick(row, sharp(), research, {'bankroll': 1000, 'unitSize': 10, 'kellyFraction': 0.25,
                                                   'maxDailyUnits': 5, 'maxLeagueUnits': 3, 'maxBetUnits': 1.5})
        self.assertEqual(pick['tier'], 'NOT_EVALUATED')
        self.assertEqual(pick['units'], 0)
        self.assertIsNone(pick['fairProbability'])
        self.assertIsNone(pick['edge'])
        self.assertFalse(pick['recommendationsEnabled'])
        self.assertIn('https://example.com/note', pick['sources'])
        passed = build_pick(row, sharp(), {**research, 'marketCheck': {'pricedIn': True, 'detail': 'Already moved.'}},
                            {'bankroll': 1000, 'unitSize': 10, 'kellyFraction': 0.25,
                             'maxDailyUnits': 5, 'maxLeagueUnits': 3, 'maxBetUnits': 1.5})
        self.assertEqual(passed['tier'], 'NOT_EVALUATED')
        self.assertEqual(passed['units'], 0)

    def test_research_refresh_skips_games_outside_the_window(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(str(Path(temp.name) / 'window.sqlite'))
        games = [{'league': 'nfl', 'eventId': 'later', 'home': 'Home', 'away': 'Away',
                  'kickoff': (NOW + timedelta(hours=48)).isoformat(), 'line': -3}]
        self.assertEqual(refresh_slate_research(store, games, NOW, transport=lambda *_: {}), [])
