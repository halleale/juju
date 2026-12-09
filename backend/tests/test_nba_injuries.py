from datetime import timedelta
import tempfile
import unittest

from backend.nba_injuries import INDEX, collect_report, for_game, parse_report
from backend.providers import timestamp
from backend.store import Store

URL='https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-08_08_00PM.pdf'
NOW=timestamp('2026-12-09T01:12:00Z')
HEADER='Game Date    Game Time    Matchup   Team                      Player Name          Current Status   Reason'
ROW='12/08/2026   09:30 (ET)   SAS@MEM   San Antonio Spurs         Harris, Tobias       Questionable     Injury/Illness'
LAYOUT='Injury Report: 12/08/26 08:00 PM\n'+HEADER+'\n'+ROW

class ReportTests(unittest.TestCase):
    def test_exact_match_requires_both_teams_tip_and_a_recent_report(self):
        at,rows=parse_report(LAYOUT)
        result={'publishedAt':at.isoformat(),'url':URL,'rows':rows}
        q={'home':'Memphis Grizzlies','away':'San Antonio Spurs','kickoff':'2026-12-09T02:30:00Z'}
        case=for_game(result,q,NOW)
        self.assertEqual(case[0]['url'],URL)
        self.assertIn('Questionable',case[0]['detail'])
        self.assertEqual(for_game(result,{**q,'kickoff':'2026-12-09T03:00:00Z'},NOW),[])
        self.assertEqual(for_game(result,{**q,'away':'Boston Celtics'},NOW),[])
        self.assertEqual(for_game(result,q,NOW+timedelta(hours=1)),[])

    def test_official_link_only_and_short_cache(self):
        calls=[]
        def transport(url):
            calls.append(url)
            if url==INDEX:
                return f'<a href="https://unrelated.invalid/team.pdf">Ignore</a><a href="{URL}">Official</a>'.encode(),{}
            self.assertEqual(url,URL)
            return b'demo',{}
        with tempfile.TemporaryDirectory() as d:
            db=Store(d+'/test.sqlite')
            collect_report(db,NOW,transport,lambda _:LAYOUT)
            collect_report(db,NOW+timedelta(minutes=5),transport,lambda _:LAYOUT)
            self.assertEqual(calls,[INDEX,URL])
            def invalid_layout(_): return LAYOUT.replace('08:00 PM','07:45 PM')
            with self.assertRaises(ValueError):
                collect_report(db,NOW+timedelta(minutes=12),transport,invalid_layout)
