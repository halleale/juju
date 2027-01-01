from datetime import timedelta
from unittest import TestCase
from unittest.mock import Mock

from backend.forecast_dispatch import nfl_wait
from backend.providers import timestamp


class DispatchTests(TestCase):
    def setUp(self):
        self.now = timestamp('2027-01-03T23:55:00Z')
        self.games = {'nfl':[85], 'nba':[], 'ncaab':[]}
        self.db = Mock()
        self.db.latest.side_effect = self.schedule

    def schedule(self, provider, league):
        self.assertEqual(provider,'provider-events')
        return dict(ingestedAt=(self.now-timedelta(minutes=30)).isoformat(),data=dict(
            events=[dict(kickoff=(self.now+timedelta(minutes=m)).isoformat()) for m in self.games[league]]))

    def test_shifts_one_slot_without_moving_due_or_closing_games(self):
        self.assertEqual(nfl_wait(self.db,self.now),11*60)
        for league in self.games:
            for minutes in (5,60,65,75):
                self.games[league].append(minutes)
                self.assertEqual(nfl_wait(self.db,self.now),0)
                self.games[league].pop()

    def test_no_rollover_for_late_stale_or_far_schedules(self):
        self.assertEqual(nfl_wait(self.db,self.now+timedelta(minutes=3)),0)
        self.assertEqual(nfl_wait(self.db,self.now+timedelta(hours=1)),0)
        self.games['nfl']=[92,100,120]
        self.assertEqual(nfl_wait(self.db,self.now),0)

    def test_source_checks_before_freeze_protect_other_leagues(self):
        from backend.worker import _pregame_reports
        from unittest.mock import patch
        client = Mock(store=self.db,clock=lambda:self.now)
        self.games.update(nba=[70],ncaab=[66])
        with (patch('backend.nba_injuries.collect_report') as nba,
              patch('backend.nba_schedule.collect_schedule') as schedule,
              patch('backend.college_availability.collect',return_value={'games':1}) as college):
            for protected in (61,4):
                self.games['nfl']=[protected]
                _pregame_reports(client,{})
                nba.assert_not_called()
                college.assert_not_called()
            self.games['nfl']=[]
            receipt = {}
            _pregame_reports(client,receipt)
            schedule.assert_called_once()
            nba.assert_called_once()
            college.assert_called_once()
            self.assertEqual(receipt['collegeAvailability'],{'games':1})
            self.assertEqual(receipt['nbaPregameReport'],'checked')

    def test_private_challenger_checks_side_push_and_missing_data(self):
        from backend.possession_trial import probability
        values = dict(opponentAdjustedNet=dict(home=5,away=1),pace=dict(home=75,away=65))
        for line in (-2,-2.5,0,3.5):
            home = probability('ncaab',values,'neutral',True,line)
            away = probability('ncaab',values,'neutral',False,-line)
            self.assertAlmostEqual(home+away,1)
        self.assertIsNone(probability('nba',values,'unknown',True,0))
        values['pace']['away'] = float('nan')
        self.assertIsNone(probability('nba',values,'home',True,0))

    def test_near_deadline_defers_discovery(self):
        from backend.forecast_dispatch import urgent_nfl
        self.games['nfl']=[61]
        self.assertTrue(urgent_nfl(self.db,self.now))
        self.games['nfl']=[59,70]
        self.assertFalse(urgent_nfl(self.db,self.now))
