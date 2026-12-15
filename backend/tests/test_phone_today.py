import unittest
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from pathlib import Path

from backend.phone_today import render
from backend.store import Store

AT=datetime(2026,12,10,22,0,tzinfo=timezone.utc)
KEY='a'*32


class PhoneTodayTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=Store(Path(tmp.name)/'test.db')

    def save(self, at, line, book='draftkings', kickoff=None, league='nfl'):
        self.db.save('odds',f'{league}:spreads',{'quotes':[dict(
            eventId=KEY,away='<Visitor>',home='Home',bookKey=book,book='DraftKings',
            selection='<Visitor>',line=line,odds=-110,market='Spread',timestampScope='market',
            kickoff=(kickoff or AT+timedelta(hours=2)).isoformat(),providerUpdatedAt=at.isoformat(),
            gameUrl='https://sportsbook.example.bet/no',apiKey='never_render_me'
        )]},at)

    def test_real_history_replays_without_refreshing_or_leaking(self):
        self.save(AT-timedelta(hours=1),3.5)
        self.save(AT,2.5)
        self.save(AT+timedelta(minutes=1),9.5)
        html, summary=render(self.db,AT)
        self.assertEqual(summary['nfl']['withHistory'],1)
        self.assertIn('Saved spread from +3.5 to +2.5',html)
        self.assertIn('&lt;Visitor&gt;',html)
        for forbidden in ('+9.5','never_render_me','example.bet','<script','<Visitor>'):
            self.assertNotIn(forbidden,html)
        self.assertIn('No saved scan yet',html)

    def test_started_games_and_always_distinct_empty_states(self):
        self.save(AT,2.5,kickoff=AT)
        html, summary=render(self.db,AT)
        self.assertEqual(summary['nfl']['games'],0)
        self.assertIn('No verified prices at capture',html)
        self.assertNotIn('+2.5',html)

    def test_no_fabricated_trend(self):
        for league in ('nfl','nba','ncaab'):
            self.save(AT,2.5,league=league)
        html, summary=render(self.db,AT)
        self.assertEqual(set(summary),{'nfl','nba','ncaab'})
        self.assertTrue(all(row['games']==1 for row in summary.values()))
        self.assertNotIn('<polyline',html)
        self.assertIn('Only one distinct saved quote',html)
