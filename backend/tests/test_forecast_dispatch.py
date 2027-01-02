from datetime import timedelta
from unittest import TestCase
from unittest.mock import Mock

from backend.forecast_dispatch import forecast_wait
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
        self.assertEqual(forecast_wait(self.db,self.now),11*60)
        for league in self.games:
            for minutes in (5,60,65,75):
                self.games[league].append(minutes)
                self.assertEqual(forecast_wait(self.db,self.now),0)
                self.games[league].pop()

    def test_no_rollover_for_late_stale_or_far_schedules(self):
        self.assertEqual(forecast_wait(self.db,self.now+timedelta(minutes=3)),0)
        self.assertEqual(forecast_wait(self.db,self.now+timedelta(hours=1)),0)
        self.games['nfl']=[92,100,120]
        self.assertEqual(forecast_wait(self.db,self.now),0)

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
        from backend.forecast_dispatch import urgent_forecast
        self.games['nfl']=[61]
        self.assertTrue(urgent_forecast(self.db,self.now))
        self.games['nfl']=[59,70]
        self.assertFalse(urgent_forecast(self.db,self.now))

    def test_empty_football_slate_can_cover_basketball_between_runs(self):
        from backend.forecast_dispatch import urgent_forecast
        for league in ('nba', 'ncaab'):
            self.games = {'nfl': [], 'nba': [], 'ncaab': []}
            self.games[league] = [85]
            self.assertEqual(forecast_wait(self.db, self.now), 660)
            self.games[league] = [62]
            self.assertTrue(urgent_forecast(self.db, self.now))
            self.assertEqual(forecast_wait(self.db, self.now), 0)

    def test_shared_and_conflicting_windows(self):
        self.games.update(nfl=[80], nba=[85])
        self.assertEqual(forecast_wait(self.db, self.now), 660)
        self.games.update(nfl=[89], nba=[76])
        self.assertEqual(forecast_wait(self.db, self.now), 900)
        self.games['ncaab'] = [5]
        self.assertEqual(forecast_wait(self.db, self.now), 0)

    def test_nfl_refresh_shares_one_public_request_and_protects_deadlines(self):
        from backend.worker import _pregame_reports
        from backend.injuries import SOURCE
        client = Mock(store=self.db, clock=lambda:self.now)
        client.transport.return_value = (b'', {})
        def schedule(provider,league):
            item = self.schedule(provider,league)
            for i,event in enumerate(item['data']['events']):
                event.update(eventId=str(i),home='Home',away='Away')
            return item
        self.db.latest.side_effect = schedule
        self.games['nfl'] = [65,70]
        self.games['nba'] = [61]
        _pregame_reports(client,{})
        client.transport.assert_not_called()
        self.games['nba'] = []
        receipt = {}
        _pregame_reports(client,receipt)
        client.transport.assert_called_once_with(SOURCE)
        self.assertEqual(receipt['nflPregameReports'],0)
        self.db.save.assert_not_called()
