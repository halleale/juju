from datetime import datetime,timezone
import unittest
from backend.college_matchup_notes import parse_first_page
from backend.agent_slate import render

TEXT="""GAME 11: GEORGETOWN (8-2) NORTH CAROLINA (6-3)
DECEMBER 12, 2026 (NOON ET)
CAPITAL ONE ARENA (WASHINGTON, D.C.)
   50.7    FG%     44.9
   43.9    OPP  FG%     38.2
   37.0    3PT%    34.6
"""


class CollegeDiscoveryTests(unittest.TestCase):
    def test_parser_requires_correct_event_and_unique_stats(self):
        self.assertEqual(parse_first_page(TEXT)['defense'],('43.9','38.2'))
        for text in [TEXT+'\n53.3 FG% 43.4',TEXT.replace('DECEMBER 12','DECEMBER 13'),TEXT.replace('GEORGETOWN','OTHER')]:
            with self.assertRaises(ValueError):
                parse_first_page(text)

    def test_today_et_list_keeps_past_and_tomorrow_out_and_separates_verdicts(self):
        def row(id, tip, sourced=False):
            return dict(home=id,away='Away',league='ncaab',kickoff=tip,offers=[],evidence=[],moves=[],
                        savedAt='2026-12-12T00:14:00Z',sourceUrl='https://example.com',
                        collegeNote=[dict(title='Case',text='Evidence',sources=[])] if sourced else None)
        blank=dict(decisions=[],settlements=[],stillPending=0)
        rows=[row('Started','2026-12-12T16:30:00Z'),row('Later ET','2026-12-13T02:00:00Z',True),
              row('Also Today','2026-12-12T22:00:00Z'),row('Tomorrow ET','2026-12-13T18:00:00Z')]
        r=dict(mode='live',recommendationsEnabled=False,startedAt='2026-12-12T00:14:00Z',
               leagues={'nfl':blank,'nba':blank,'ncaab':{**blank,'decisions':rows}})
        page=render(r,datetime(2026,12,12,17,tzinfo=timezone.utc))
        today=page.split('id="today-college"',1)[1].split('Other dates',1)[0]
        self.assertNotIn('Started',today)
        self.assertNotIn('Tomorrow ET',today)
        self.assertLess(today.index('Later ET'),today.index('Also Today'))
        self.assertIn('Matchup context',today)
        self.assertIn('Spreads only',today)
        self.assertNotIn('>Pass<',today)

    def test_discovery_rejects_old_external_and_ambiguous_links(self):
        from backend.college_matchup_notes import discover_notes
        today=datetime(2026,12,12).date()
        good='<a href="/documents/2026/12/11/10opp-atGeorgetown.pdf">Notes</a>'
        bad='<a href="https://untrusted.test/documents/2026/12/11/10opp-atGeorgetown.pdf">Notes</a>'
        old=good.replace('2026','2025')
        self.assertIsNone(discover_notes((bad+old).encode(),today))
        self.assertIn('/download/',discover_notes((good+old+bad).encode(),today))
        self.assertIsNone(discover_notes((good+good.replace('/11/','/10/')).encode(),today))

    def test_reader_never_publishes_after_tip_even_if_fetch_started_before(self):
        from backend.college_matchup_notes import OfficialNotes, AWAY, HOME, INDEX
        from backend.providers import timestamp
        times=iter([timestamp('2026-12-12T16:59:58Z'),timestamp('2026-12-12T17:00:02Z')])
        requests=[]
        def transport(url):
            requests.append(url)
            raw=b'<a href="/documents/2026/12/11/10opp-atGeorgetown.pdf">Notes</a>' if url==INDEX else b'fixture'
            return raw,{}
        reader=OfficialNotes(lambda:next(times),transport,lambda _:TEXT)
        game=dict(away=AWAY,home=HOME,kickoff='2026-12-12T17:00:43Z')
        self.assertIsNone(reader.for_game(game))
        self.assertEqual(reader.status,'tip_passed')
        self.assertIsNone(reader.for_game(game))
        self.assertEqual(len(requests),2)

    def test_kentucky_index_rejects_wrong_day_ambiguous_and_offsite_notes(self):
        from backend.college_matchup_notes import discover_uk_notes
        day=datetime(2026,12,12).date()
        host='https://storage.googleapis.com/ukathletics-com/2026/12/'
        row=(f'<tr><td>Dec. 12</td><td>Louisville</td>'
             f'<td><a href="{host}uk.pdf">Kentucky Notes</a></td>'
             f'<td><a href="{host}lou.pdf">Louisville Notes</a></td></tr>')
        self.assertEqual(discover_uk_notes(row.encode(),day)['Louisville Notes'],host+'lou.pdf')
        for raw in (row.replace('Dec. 12','Dec. 19'), row+row,
                    row.replace(host,'https://not-uk.test/',1), row.replace('lou.pdf','uk.pdf')):
            self.assertIsNone(discover_uk_notes(raw.encode(),day))

    def test_kentucky_stats_reject_wrong_team_or_results_from_tip_day(self):
        from backend.college_matchup_notes import uk_box_scores
        day=datetime(2026,12,12).date()
        stats="""2026-27 Kentucky Men's Basketball
All games
 Field goals-att 295-602 235-619 11/13/2026
 Field goal pct .490 .380
 3 point fg-att 87-242 102-315 12/08/2026
 3-point FG pct .360 .324
"""
        self.assertEqual(uk_box_scores(stats,day,'Kentucky'),('49.0','38.0','36.0','32.4','40','51'))
        for bad in (stats.replace('Kentucky','Louisville'),stats.replace('12/08','12/12'),
                    stats.replace('235-619','235-119')):
            with self.assertRaises(ValueError):
                uk_box_scores(bad,day,'Kentucky')

    def test_second_adapter_does_not_consume_first_formats_lookup(self):
        from unittest.mock import patch
        from backend.college_matchup_notes import OfficialNotes, UK_PAIR, AWAY, HOME, INDEX
        from backend.providers import timestamp
        requests=[]
        def transport(url):
            requests.append(url)
            if url==INDEX:
                return b'<a href="/documents/2026/12/11/10opp-atGeorgetown.pdf">Notes</a>',{}
            return b'fixture',{}
        reader=OfficialNotes(lambda:timestamp('2026-12-12T15:00:00Z'),transport,lambda _:TEXT)
        uk=dict(zip(('away','home'),UK_PAIR),kickoff='2026-12-12T21:00:00Z')
        unc=dict(away=AWAY,home=HOME,kickoff='2026-12-12T17:00:00Z')
        with patch('backend.college_matchup_notes.uk_context',return_value=[{'title':'UK'}]) as ctx:
            self.assertIsNotNone(reader.for_game(uk))
            self.assertIsNotNone(reader.for_game(unc))
            self.assertIsNone(reader.for_game(uk))
            ctx.assert_called_once()
        self.assertEqual(len(requests),2)
