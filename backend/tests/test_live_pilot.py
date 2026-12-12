import os
import tempfile
import unittest
from datetime import timezone, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from backend.live_pilot import run, LEAGUES
from backend.pilot_report import render
from backend.providers import Providers, ProviderError
from backend.store import Store, BudgetExceeded

AT=datetime(2026,12,10,1,14,tzinfo=timezone.utc)


class PilotTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store=Store(Path(temp.name)/'pilot.sqlite')
        e=patch.dict(os.environ,{'ODDS_API_KEY':'fake-test-only','ODDS_DAILY_CREDIT_LIMIT':'30',
                                'ODDS_MONTHLY_CREDIT_LIMIT':'450'})
        e.start()
        self.addCleanup(e.stop)

    def provider(self, remaining, last='0'):
        return Providers(self.store,clock=lambda:AT,transport=lambda path, headers: (
            b'[]',{'X-Requests-Remaining':str(remaining),'X-Requests-Last':last}))

    def test_preflight_enforces_credit_floor(self):
        def forbidden(*args,**kwargs):
            self.fail('A paid call was attempted')
        with self.assertRaises(BudgetExceeded):
            run(self.provider(2),scan=forbidden)
        with self.assertRaises(ProviderError):
            run(self.provider(999,'1'),scan=forbidden)

    def test_bounded_scan_and_failure_do_not_retry(self):
        visited=[]
        def scan(client, league, market):
            self.assertEqual(market,'spreads')
            visited.append(league)
            if league == 'nba':
                raise ProviderError('Unavailable')
        result=run(self.provider(30),scan=scan)
        self.assertEqual(visited,list(LEAGUES[:2]))
        self.assertFalse(result['recommendationsEnabled'])
        self.assertEqual(result['stoppedAfterError'],'Unavailable')

    def test_html_exposes_only_a_recorded_view(self):
        kickoff=(AT+timedelta(hours=2)).isoformat()
        q=dict(eventId='fixture', away='<Away>', home='Home', kickoff=kickoff, bookKey='draftkings',
               selection='<Away>', line=3.5, odds=-110, market='Spread', timestampScope='market',
               providerUpdatedAt=AT.isoformat())
        self.store.save('odds','nfl:spreads',{'quotes':[q]},AT)
        with self.store.connect() as db:
            page=render(db,{'leagueChecks':{'nfl':{'capturedAt':AT.isoformat()}}})
        self.assertIn('Not live odds and not a pick',page)
        self.assertIn('&lt;Away&gt;',page)
        self.assertNotIn('<Away>',page)
        self.assertNotIn('<script',page)
        self.assertNotIn('fixture',page)
