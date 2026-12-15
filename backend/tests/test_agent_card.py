import unittest

from backend.agent_card import halfpoint_pair, render, render_history


class AgentCardTests(unittest.TestCase):
    def setUp(self):
        self.row=dict(league='nfl', home='Home', away='Away', eventId='e', kickoff='2026-12-11T01:15:00Z',
            savedAt='2026-12-10T23:17:00Z', verdict='pass', offers=[
                {'selection':'Home','bookKey':'draftkings','line':4.5,'odds':100},
                {'selection':'Home','bookKey':'fanduel','line':4.5,'odds':-105},
                {'selection':'Home','bookKey':'betmgm','line':5,'odds':-105}],
            moves=[],evidence=[{'kind':'availability','detail':'Quarterback (Home) · Out',
                 'sourceUrl':'https://www.nfl.com/injuries/'}],writeup=[])

    def test_exact_relevant_prices_and_verified_sources(self):
        small, large = halfpoint_pair(self.row)
        self.assertEqual((small['bookKey'],large['bookKey']),('draftkings','betmgm'))
        card=render(self.row,'2026-12-11T00:32:00Z')
        self.assertIn('No proven edge',card)
        self.assertIn('Home +4.5</strong> (+100) vs. <strong>+5</strong> (-105)',card)
        self.assertIn('Official injury report' if self.row['league']!='nfl' else 'NFL injury report',card)
        self.assertIn('Quotes saved <time datetime="2026-12-10T23:17:00Z">6:17 PM ET</time>',card)
        self.assertNotIn('50%',card)

    def test_chart_discloses_observation_days_and_rejects_line_changes(self):
        quote=halfpoint_pair(self.row)[0]
        hist=[{**quote,'capturedAt':'2026-12-10T02:00:00Z','odds':-106},
              {**quote,'capturedAt':'2026-12-10T23:17:00Z'}]
        card=render_history(hist,quote,'Home')
        self.assertIn('Wed 9:00 PM',card)
        self.assertIn('Thu 6:17 PM',card)
        self.assertIn('Only the dots are observed prices',card)
        hist[0]['line']=3
        self.assertIn('No verified',render_history(hist,quote,'Home'))
