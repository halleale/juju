from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.basketball_signals import schedule_context
from backend.coverage_checkpoint import capture,gaps
from backend.pregame_features import Reader
from backend.providers import Providers,timestamp
from backend.rotation_signals import summarize
from backend.signal_evaluation import signals
from backend.store import Store


class CoverageSignalsTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(Path(tmp.name)/'test.db')
        self.now = timestamp('2026-12-27T20:00:00Z')
        self.client = Providers(self.db,clock=lambda:self.now)
        self.tip = self.now+timedelta(minutes=95)
        self.game = dict(league='nba',home='One',away='Two',kickoff=self.tip.isoformat(),eventId='espn:nba:123')
        seen = self.now-timedelta(minutes=5)
        self.site = dict(status='verified',site='home',observedAt=seen.isoformat(),sourceUrl='https://example.org/site')
        self.game['basketballResearch'] = dict(neutralSite=self.site)
        self.last = (self.now-timedelta(days=1)).isoformat()
        self.ratings = dict(rolling=True,through=self.last,observedAt=seen.isoformat(),
                            sourceUrl='https://example.org/box',rotationUrl='https://example.org/player',
                            venues=[dict(self.game,id=123)],teams={'One':dict(netRating=4,pace=90,lastStart=self.last,
                            games=5,players=[dict(team='One',player='Test Player',minutes=28,startsLastFive=4)])})
        self.db.save('nba-ratings','nba',self.ratings,seen)

    def quotes(self,ago=10):
        quotes = [dict(self.game,selection=team,line=line,market='Spread',bookKey='draftkings',odds=-110,
                       timestampScope='market',providerUpdatedAt=(self.now-timedelta(seconds=ago)).isoformat())
                  for team,line in [('One',-3.5),('Two',3.5)]]
        self.db.save('odds','nba:spreads',dict(quotes=quotes),self.now)

    def test_early_forecast_does_not_register_or_backfill(self):
        self.quotes()
        with patch('backend.coverage_checkpoint.basketball_forecast',return_value={'model':{'cover':.5,'loss':.5,'push':0}}):
            self.assertEqual(capture(self.client,[self.game]),{'saved':1})
            self.assertEqual(capture(self.client,[self.game]),{})
        self.assertIsNone(self.db.latest('agent-validation-nba',self.game['eventId']))
        late = dict(self.game,reason='cutoff_window_missed')
        self.assertEqual(gaps(self.db,[late]),{'late':1,'lateWithEarlyForecast':1})
        self.assertEqual(gaps(self.db,[dict(late,away='Other')]),{'late':1})

    def test_reject_stale_changed_or_late(self):
        self.quotes(310)
        self.assertEqual(capture(self.client,[self.game]),{'noPair':1})
        self.quotes()
        self.assertEqual(capture(self.client,[dict(self.game,home='Other')]),{'noPair':1})
        self.assertEqual(capture(self.client,[dict(self.game,scheduleChanged=True)]),{})
        self.now += timedelta(minutes=6)
        self.assertEqual(capture(self.client,[self.game]),{})

    def test_unpriced_context_requires_exact_id_and_current_team(self):
        row = dict(self.game,scheduleOnly=True)
        self.assertEqual([t['team'] for t in schedule_context(self.db,row,self.now)['teams']],['One'])
        for change in [dict(eventId='espn:nba:999'),dict(away='Other'),dict(scheduleChanged=True),dict(sample=True)]:
            self.assertIsNone(schedule_context(self.db,dict(row,**change),self.now))
        self.assertIsNone(schedule_context(self.db,row,self.tip))

    def test_incomplete_minutes_are_never_zero_filled(self):
        reader = Reader(self.db,'nba')
        out = dict(bothTeamsListed=True,counts=dict(home={'Out':1},away={'Available':1}),receipts=[],
                   players=[dict(team='One',player='Player, Test',status='Out')])
        reader._attach_minutes(out,self.game,self.now)
        factors = dict(availability=out,turnaround={},efficiency={},market={})
        row = dict(self.game,features=dict(factors=factors),exactOffer=dict(selection='Two'))
        self.assertEqual(dict(signals(row))['listedOutMinutes'],-28)
        self.assertEqual(dict(signals(row))['listedOutStarterEquivalents'],-.8)
        out['players'].append(dict(team='One',player='Missing, Player',status='Out'))
        self.assertNotIn('listedOutStarterEquivalents',dict(signals(row)))
        self.assertNotIn('listedOutMinutes',dict(signals(row)))

    def test_rotation_requires_five_complete_games(self):
        schedule,players = [],[]
        for i in range(1,6):
            start = self.now-timedelta(days=i)
            schedule.append(dict(id=i,game_id=i,uid=f's:40~l:46~e:{i}~c:{i}',season=2027,season_type=2,
                date=start.isoformat(),start_date=start.isoformat(),neutral_site=False,status_type_completed=True,
                status_type_state='post',status_type_name='STATUS_FINAL',home_id=1,away_id=2,
                home_display_name='One',away_display_name='Two',home_score=100,away_score=90))
            for j in range(1,9):
                players.append(dict(game_id=i,game_date_time=start,team_id=1,team_display_name='One',team_score=100,
                    athlete_id=j,athlete_display_name=f'Player {j}',minutes=30,starter=j<=5,did_not_play=False))
        info = summarize('nba',schedule,players,self.now)['One']
        self.assertEqual(info['starterContinuity'],1)
        self.assertEqual(info['players'][0]['minutes'],30)
        self.assertEqual(info['players'][0]['regulationMinutes'], [30]*5)
        self.assertEqual(info['players'][0]['startsLastFive'],5)
        self.assertEqual(info['players'][-1]['startsLastFive'],0)
        self.assertFalse(summarize('nba',schedule,players[1:],self.now))
        self.assertFalse(summarize('nba',schedule,players+players[:1],self.now))

    def test_observed_minutes_gain_and_flagged_players(self):
        from backend.rotation_signals import minutes_gain
        team = self.ratings['teams']['One']['players']
        player = team[0]
        player.update(minutes=18, startsLastFive=3, regulationMinutes=[30,30,30,0,0])
        other = dict(player='Other Player',minutes=17,regulationMinutes=[10,10,10,25,30])
        team.append(other)
        self.ratings['observedAt'] = self.now.isoformat()
        self.assertEqual(minutes_gain(player,team,set()),17.5)
        self.assertIsNone(minutes_gain(player,team,{'Other Player'}))
        for invalid in ([30,30,30,30,0], [0]*5, [30]*2, [30,30,None,0,0]):
            self.assertIsNone(minutes_gain(dict(player,regulationMinutes=invalid),team,set()))
        self.db.save('nba-ratings','nba',self.ratings,self.now)
        out = dict(bothTeamsListed=True,counts=dict(home={'Out':1},away={'Available':1}),receipts=[],
                   players=[dict(team='One',player='Player, Test',status='Out')])
        Reader(self.db,'nba')._attach_minutes(out,self.game,self.now)
        self.assertEqual(out['players'][0]['teammateMinutesGain'],17.5)
        factors = dict(availability=out,efficiency={},turnaround={},market={})
        row = dict(self.game,features=dict(factors=factors),exactOffer=dict(selection='Two'))
        self.assertEqual(dict(signals(row))['singleAbsenceTeammateGain'],-17.5)
        out['players'].append(dict(team='Two',player='Another',status='Out'))
        self.assertNotIn('singleAbsenceTeammateGain',dict(signals(row)))

    def test_signal_coverage_distinguishes_unknown_from_listed_statuses(self):
        from collections import Counter
        from backend.signal_coverage import observe
        counts = Counter()
        observe(counts,'nfl',dict(availability={},efficiency={}))
        observe(counts,'nfl',dict(availability=dict(players=[dict(position='QB',status='Questionable')]),
                                  efficiency=dict(values=dict(passingWindInteraction=0))))
        self.assertEqual(dict(counts),dict(packets=2,quarterbackFlags=1,quarterbackChanges=0,quarterbacksOut=0,windMatchups=1))
        counts = Counter()
        observe(counts,'nba',dict(availability=dict(players=[dict(status='Out')]),efficiency={}))
        self.assertEqual(counts['absences'],1)
        self.assertEqual(counts['matchedAbsences'],0)
        self.assertEqual(counts['rotationComparisons'],0)
