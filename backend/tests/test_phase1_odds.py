from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
import os

from fastapi.testclient import TestClient

from backend.fair_value import no_vig_pair, sharp_fair_value
from backend.odds_config import BOOKS, daily_credit_limit, monthly_credit_limit, odds_credit_cost
from backend.poll_plan import league_poll_plan
from backend.providers import Providers, normalize_odds
from backend.store import Store

NOW = datetime(2026, 12, 25, 17, tzinfo=timezone.utc)
AT = NOW.isoformat()


def quote(book, selection, line, odds, market='Spread'):
    return {
        'eventId': 'game1', 'league': 'nfl', 'home': 'Home', 'away': 'Away',
        'kickoff': (NOW + timedelta(hours=3)).isoformat(), 'market': market,
        'selection': selection, 'line': line, 'odds': odds, 'bookKey': book,
        'period': 'full_game', 'providerUpdatedAt': AT, 'ingestedAt': AT, 'timestampScope': 'market',
    }


class Phase1OddsTests(TestCase):
    def test_us_eu_books_include_pinnacle_and_major_us_books(self):
        self.assertIn('pinnacle', BOOKS)
        for book in ('draftkings', 'fanduel', 'betmgm', 'williamhill_us', 'espnbet', 'betrivers', 'fanatics', 'bovada'):
            self.assertIn(book, BOOKS)
        event = {
            'id': 'game1', 'sport_key': 'americanfootball_nfl', 'home_team': 'Home', 'away_team': 'Away',
            'commence_time': (NOW + timedelta(hours=3)).isoformat(),
            'bookmakers': [
                {'key': 'pinnacle', 'title': 'Pinnacle', 'last_update': AT, 'markets': [
                    {'key': 'spreads', 'last_update': AT, 'outcomes': [
                        {'name': 'Away', 'point': 3, 'price': -105}, {'name': 'Home', 'point': -3, 'price': -115}]}]},
                {'key': 'espnbet', 'title': 'ESPN Bet', 'last_update': AT, 'markets': [
                    {'key': 'spreads', 'last_update': AT, 'outcomes': [
                        {'name': 'Away', 'point': 3.5, 'price': -110}, {'name': 'Home', 'point': -3.5, 'price': -110}]}]},
                {'key': 'unknownbook', 'title': 'Skip', 'last_update': AT, 'markets': [
                    {'key': 'spreads', 'last_update': AT, 'outcomes': [
                        {'name': 'Away', 'point': 3, 'price': -110}, {'name': 'Home', 'point': -3, 'price': -110}]}]},
            ],
        }
        rows = normalize_odds([event], 'nfl', AT)
        self.assertEqual({row['bookKey'] for row in rows}, {'pinnacle', 'espnbet'})

    def test_pinnacle_no_vig_fair_value_and_us_edge(self):
        fair = no_vig_pair(-110, -110)
        self.assertAlmostEqual(fair[0], 0.5)
        quotes = [
            quote('pinnacle', 'Home', -3, -115), quote('pinnacle', 'Away', 3, -105),
            quote('draftkings', 'Home', -3, -110), quote('draftkings', 'Away', 3, -110),
            quote('fanduel', 'Home', -2.5, -105), quote('fanduel', 'Away', 2.5, -115),
        ]
        result = sharp_fair_value(quotes, home='Home', away='Away', now=NOW, event_id='game1')
        self.assertEqual(result['state'], 'observed')
        self.assertIsNone(result['bestUsOffer'])
        self.assertIsNone(result['edgeVsSharp'])
        self.assertEqual(len(result['comparisons']),2)
        self.assertEqual(result['referenceOffers'][0]['bookKey'], 'draftkings')
        self.assertEqual(result['crossCheckOffers'], [])
        self.assertLess(result['fairHomeProb'] + result['fairAwayProb'], 1.01)

    def test_paid_tier_credit_defaults_and_region_cost(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(daily_credit_limit(), 650)
            self.assertEqual(monthly_credit_limit(), 19000)
        self.assertEqual(odds_credit_cost('all'), 6)
        self.assertEqual(odds_credit_cost('spreads'), 2)
        self.assertEqual(odds_credit_cost('spreads,totals'), 4)

    def test_adaptive_polling_windows(self):
        skip = league_poll_plan(NOW, [])
        self.assertTrue(skip['skip'])
        full = league_poll_plan(NOW, [(NOW + timedelta(hours=8)).isoformat()])
        self.assertEqual(full['kind'], 'full')
        self.assertEqual(full['markets'], 'all')
        pregame = league_poll_plan(NOW, [(NOW + timedelta(minutes=90)).isoformat()])
        self.assertEqual(pregame['kind'], 'pregame')
        self.assertEqual(pregame['markets'], 'spreads,totals')
        close = league_poll_plan(NOW, [(NOW + timedelta(minutes=5)).isoformat()])
        self.assertEqual(close['kind'], 'closing')
        overnight = datetime(2026, 12, 25, 4, tzinfo=timezone.utc)
        stale = league_poll_plan(overnight, [(overnight + timedelta(hours=10)).isoformat()],
                                 (overnight - timedelta(hours=7)).isoformat())
        self.assertFalse(stale['skip'])
        fresh = league_poll_plan(overnight, [(overnight + timedelta(hours=10)).isoformat()],
                                 (overnight - timedelta(hours=1)).isoformat())
        self.assertTrue(fresh['skip'])

    def test_scores_collection_uses_paid_tier_limits(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(str(Path(temp.name) / 'scores.sqlite'))
        calls = []

        def transport(url):
            calls.append(url)
            body = [{
                'id': 'game1', 'sport_key': 'americanfootball_nfl', 'completed': True,
                'commence_time': (NOW - timedelta(hours=4)).isoformat(),
                'last_update': (NOW - timedelta(hours=1)).isoformat(),
                'home_team': 'Home', 'away_team': 'Away',
                'scores': [{'name': 'Home', 'score': '24'}, {'name': 'Away', 'score': '17'}],
            }]
            return json.dumps(body).encode(), {'x-requests-last': '2'}

        from backend.agent_cycle import collect_finals
        client = Providers(store, transport, lambda: NOW)
        with patch.dict(os.environ, {'ODDS_API_KEY': 'test-only-key'}, clear=False):
            saved = collect_finals(client, 'nfl')
        self.assertIn('/scores?', calls[0])
        self.assertEqual(saved['data']['results'][0]['homeScore'], 24)
        self.assertEqual(store.usage('odds', NOW)['monthlyReservedCredits'], 2)

    def test_cron_and_refresh_auth(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = {
            'RESEARCH_ALLOW_LOOPBACK_DEV': '1',
            'RESEARCH_DB_PATH': str(Path(temp.name) / 'cron.sqlite'),
            'JUJU_HOSTED_WORKER': '0',
            'JUJU_SAMPLE_DATA': '1',
            'CRON_SECRET': 'cron-secret-value',
        }
        with patch.dict(os.environ, env, clear=True):
            from backend.api import app
            client = TestClient(app, client=('127.0.0.1', 1300))
            self.assertEqual(client.get('/api/cron/cycle').status_code, 401)
            denied = client.get('/api/cron/cycle', headers={'Authorization': 'Bearer wrong-secret-value'})
            self.assertEqual(denied.status_code, 401)
            ok = client.get('/api/cron/cycle', headers={'Authorization': 'Bearer cron-secret-value'})
            self.assertEqual(ok.status_code, 200)
            self.assertIn('receipt', ok.json())
            refresh = client.post('/api/refresh')
            self.assertEqual(refresh.status_code, 200)
            self.assertEqual(refresh.json()['reason'], 'standalone_worker_owns_collection')
            again = client.post('/api/refresh')
            self.assertEqual(again.status_code, 200)
            self.assertFalse(again.json()['ok'])
        hosted = {
            'CURSOR_APP_ID': 'app_test',
            'RESEARCH_DB_PATH': str(Path(temp.name) / 'hosted-refresh.sqlite'),
            'JUJU_HOSTED_WORKER': '0',
            'CRON_SECRET': 'cron-secret-value',
        }
        with patch.dict(os.environ, hosted, clear=True):
            from backend.api import app
            signed_out = TestClient(app)
            self.assertEqual(signed_out.post('/api/refresh').status_code, 401)
            self.assertEqual(signed_out.get('/').status_code, 200)
            self.assertEqual(signed_out.get('/').headers['content-type'], 'text/html; charset=utf-8')
