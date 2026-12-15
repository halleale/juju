import sqlite3
import unittest

from backend.nfl_phone_status import ANCHOR, overlay, render_status
from backend.nfl_group_validation import GROUP
from backend.providers import timestamp


class PhoneStatusTests(unittest.TestCase):
    def test_expected_statuses_and_basketball_unchanged(self):
        tip=timestamp('2026-12-13T21:25:00Z')
        later=timestamp('2026-12-15T03:20:00Z')
        games=[
            dict(game_id='a',game_type='REG',home_team='SEA',away_team='NYG',gameday='2026-12-13',gametime='16:25'),
            dict(game_id='b',game_type='REG',home_team='SF',away_team='LA',gameday='2026-12-13',gametime='16:25'),
            dict(game_id='c',game_type='REG',home_team='JAX',away_team='PIT',gameday='2026-12-14',gametime='20:15')]
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE snapshots(id INTEGER PRIMARY KEY,provider,target,at,body)')
            db.execute('INSERT INTO snapshots(provider,target,at,body) VALUES(?,?,?,?)',
                       (GROUP,tip.isoformat(),tip.isoformat(),
                        '{"gameStatuses":[{"scheduleGameId":"a","home":"SEA","away":"NYG","state":"forecast_saved","reason":null},{"scheduleGameId":"b","home":"SF","away":"LA","state":"skipped","reason":"matchup_evidence_missing"}]}'))
            panel=render_status(db,games,tip.date(),later.date(),later)
        for value in ('Forecast saved','Skipped','Not run','Required matchup evidence','Jacksonville Jaguars'):
            self.assertIn(value,panel)
        nba='<section id="nba">NBA unavailable</section><section id="ncaab">College archive</section>'
        base='PRIVATE RESEARCH BETA noindex,nofollow'+ANCHOR+'</section>'+nba
        output=overlay(base,panel)
        self.assertTrue(output.endswith(nba))
        self.assertEqual(output.replace(panel,''),base)
        for invalid in (output,base.replace('PRIVATE RESEARCH BETA','Public')):
            with self.assertRaises(ValueError):
                overlay(invalid,panel)
