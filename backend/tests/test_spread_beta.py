import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from backend.api import slate
from backend.providers import Providers
from backend.store import Store


class SpreadBetaTests(unittest.TestCase):
    def test_spreads_share_cache_but_not_all_market_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            path = directory + '/test.sqlite'
            db = Store(path)
            now = datetime(2026, 12, 1, 17, 0, tzinfo=timezone.utc)
            sent = []
            def fake_transport(url):
                params = parse_qs(urlparse(url).query)
                sent.append(params['markets'][0])
                event = dict(id='beta', sport_key='americanfootball_nfl',
                             commence_time='2026-12-01T18:00:00Z', home_team='Home', away_team='Away',
                             bookmakers=[dict(key='draftkings', last_update='2026-12-01T16:59:00Z',
                             markets=[dict(key='spreads', last_update='2026-12-01T16:59:30Z',
                             outcomes=[dict(name='Home', price=-110, point=-2.5)]),
                             dict(key='h2h', outcomes=[dict(name='Home', price=100)])])])
                return json.dumps([event]).encode(), {'x-requests-last': '1', 'x-requests-remaining': '499'}
            client = Providers(db, transport=fake_transport, clock=lambda: now)
            with patch.dict(os.environ, {'ODDS_API_KEY':'fixture', 'RESEARCH_DB_PATH':path}):
                self.assertEqual(slate('nfl', 'spreads')['status'], 'unavailable')
                snap = client.odds('nfl', 'spreads')
                self.assertEqual(client.odds('nfl', 'spreads')['snapshotId'], snap['snapshotId'])
                self.assertEqual(sent, ['spreads'])
                self.assertEqual(db.usage('odds', now)['monthlyReservedCredits'], 1)
                self.assertEqual(slate('nfl')['status'], 'unavailable')
                with patch('backend.api.utcnow', return_value=now):
                    result = slate('nfl', 'spreads')
                self.assertFalse(result['recommendationsEnabled'])
                self.assertEqual([(q['market'], q['status']) for q in result['quotes']], [('Spread','current')])

    def test_basketball_briefings_are_isolated_and_share_budget(self):
        from datetime import timedelta
        from unittest.mock import Mock
        from backend.scan import scan

        with tempfile.TemporaryDirectory() as d:
            path = d + '/test.sqlite'
            db = Store(path)
            now = datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc)
            calls = []
            def transport(url):
                sport = urlparse(url).path.split('/')[-2]
                calls.append(sport)
                return json.dumps([dict(id='reused', sport_key=sport, home_team='Home', away_team='Away',
                    commence_time=(now.replace(minute=45)).isoformat(), bookmakers=[dict(key='draftkings', markets=[
                        dict(key='spreads', last_update=now.isoformat(),
                             outcomes=[dict(name='Home',price=-110,point=-2.5 if len(calls)==1 else -3.5)])])])]).encode(), {}
            mock_report = Mock(side_effect=AssertionError('Do not call NFL injury feed for basketball.'))
            with patch.dict(os.environ, {'ODDS_API_KEY':'fixture','RESEARCH_DB_PATH':path}):
                client=Providers(db, transport=transport, clock=lambda:now)
                scan(client,mock_report,league='nba')
                now += timedelta(minutes=1)
                scan(client,mock_report,league='nba')
                scan(client,mock_report,league='ncaab')
                with patch('backend.api.utcnow',return_value=now):
                    nba=slate('nba','spreads')
                    ncaa=slate('ncaab','spreads')
                    self.assertEqual(slate('nfl','spreads')['status'],'unavailable')
                self.assertEqual(calls,['basketball_nba','basketball_nba','basketball_ncaab'])
                self.assertEqual(nba['findings'][0]['state'],'change')
                self.assertFalse(nba['findings'][0]['moves'][0]['keyNumber'])
                self.assertIsNone(nba['findings'][0]['injuries'])
                self.assertEqual(ncaa['findings'][0]['state'],'insufficient')
                self.assertEqual(db.usage('odds',now)['dailyReservedCredits'],3)
