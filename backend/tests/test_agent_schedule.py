import unittest
from backend.agent_schedule import upcoming
from backend.agent_slate import brief_summary, schedule_view
from backend.providers import timestamp


class UpcomingTests(unittest.TestCase):
    def test_only_upcoming_unique_matches_in_seven_day_window_and_no_offers(self):
        at='2026-12-12T00:00:00Z'
        def q(id,tip,home='H'):
            return dict(eventId=id,home=home,away='A',kickoff=tip,odds=-115,bookKey='fanduel')
        future=q('one','2026-12-13T20:00:00Z')
        rows=[future,future,q('same-day','2026-12-12T01:00:00Z'),q('past',at),q('far','2026-12-20T00:00:00Z'),
              q('conflict','2026-12-14T00:00:00Z'),q('conflict','2026-12-14T00:00:00Z','Other')]
        result=upcoming(dict(ingestedAt=at,data={'quotes':rows}),timestamp(at))
        self.assertEqual([r['eventId'] for r in result],['same-day','one'])
        self.assertTrue(all('odds' not in r and 'bookKey' not in r for r in result))
        html=schedule_view(result)
        self.assertIn('Upcoming games',html)
        self.assertIn('Sunday, Dec 13',html)
        self.assertIn('3:00 PM ET',html)
        self.assertNotIn('-115',html)

    def test_watch_has_named_trigger_and_market_only_is_not_a_pass(self):
        item=dict(league='nba',evidence=[dict(player='Player, Sample',status='Doubtful')])
        label,why=brief_summary(item)
        self.assertEqual(label,'Watch')
        self.assertIn('Recheck Sample Player',why)
        self.assertNotIn('Pass',why)
        self.assertEqual(brief_summary(dict(league='ncaab',evidence=[]))[0],'Research only')
        self.assertEqual(brief_summary(dict(league='nba',evidence=[dict(player='Sample',status='Out')]))[0],'Research only')

    def test_one_sided_injuries_and_other_side_rest_do_not_hide_coverage_gap(self):
        from backend.agent_writeup import narrative
        row=dict(league='nba',away='Away',home='Home',moves=[],sourceUrl='https://example.com',
                 evidence=[dict(kind='availability',team='Away',detail='A player is out.'),
                           dict(kind='rest',team='Home',detail='Home played yesterday.')])
        blocks=narrative(row)
        missing=[b['text'] for b in blocks if b['title']=='What’s missing']
        self.assertEqual(len(missing),1)
        self.assertIn('status to show for Home',missing[0])
        self.assertNotIn('Away',missing[0])
