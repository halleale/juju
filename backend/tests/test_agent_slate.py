import unittest

from backend.agent_slate import render


class SlateTests(unittest.TestCase):
    def test_real_replay_and_demo_are_explicit_and_empty_is_not_a_pick(self):
        blank={'decisions':[],'settlements':[],'stillPending':0}
        r=dict(mode='saved_replay',startedAt='2026-12-11T00:29:00Z',recommendationsEnabled=False,
               leagues=dict.fromkeys(('nfl','nba','ncaab'),blank))
        page=render(r)
        self.assertIn('Replay of real saved data',page)
        self.assertIn('href="/demo.html"',page)
        self.assertIn('No finals graded in this report',page)
        self.assertEqual(page.count('No eligible pregame matchups'),3)
        with self.assertRaises(ValueError):
            render(dict(r,recommendationsEnabled=True))

    def test_verified_final_can_show_a_push_without_a_recommendation(self):
        blank={'decisions':[],'settlements':[],'stillPending':0}
        offer=dict(home='Home',away='Away',homeScore=24,awayScore=20,selection='Home',line=-4,
                   capturedAt='2026-12-11T00:14:00Z',bookKey='draftkings',
                   settlement='push',resultSourceUrl='https://the-odds-api.com/liveapi/guides/v4/')
        r=dict(mode='live',startedAt='2026-12-12T00:29:00Z',recommendationsEnabled=False,
               leagues={**dict.fromkeys(('nba','ncaab'),blank),'nfl':{**blank,'settlements':[{'offers':[offer]}]}})
        page=render(r)
        self.assertIn('Away 20, Home 24',page)
        self.assertIn('Home -4 · DraftKings · <strong>push</strong>',page)
        self.assertIn('1 graded saved research record',page)
