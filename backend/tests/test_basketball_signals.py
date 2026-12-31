from datetime import timedelta
from unittest import TestCase
from unittest.mock import Mock

from backend.basketball_signals import summarize, collect, venue_change
from backend.providers import timestamp
from backend.signal_evaluation import evaluate


class BasketballSignalsTest(TestCase):
    def setUp(self):
        self.now = timestamp('2026-12-20T23:00:00Z')
        self.games,self.boxes = [],[]
        for i in range(1,4):
            start = self.now-timedelta(days=i)
            self.games.append(dict(id=i,game_id=i,uid=f's:40~l:46~e:{i}~c:{i}',season=2027,season_type=2,
                                   date=start.isoformat(),start_date=start.isoformat(),neutral_site=False,
                                   status_type_completed=True,status_type_state='post',status_type_name='STATUS_FINAL',
                                   home_id=1,away_id=2,home_display_name='One',away_display_name='Two',
                                   home_score=110,away_score=100,venue_id=i))
            for side,num,team,pts in [('home',1,'One',110),('away',2,'Two',100)]:
                self.boxes.append(dict(game_id=i,season=2027,season_type=2,game_date_time=start,team_home_away=side,
                    team_id=num,opponent_team_id=3-num,team_display_name=team,team_score=pts,opponent_team_score=210-pts,
                    field_goals_attempted=90,free_throws_attempted=0,offensive_rebounds=5,total_turnovers=15))

    def test_paired_boxes_and_venue(self):
        data = summarize('nba',self.games,self.boxes,self.now)
        self.assertEqual(data['teams']['One']['netRating'],10)
        self.assertEqual(data['teams']['Two']['pace'],100)
        adjusted = data['teams']['One']['opponentAdjustedNet']
        self.assertGreater(adjusted,0)
        self.assertLess(adjusted,10)
        self.assertAlmostEqual(adjusted,-data['teams']['Two']['opponentAdjustedNet'])
        self.assertTrue(venue_change(data,data['venues'][0],'Two',self.now-timedelta(days=2)))
        for bad in [self.boxes[:-1],self.boxes+self.boxes[:1],[dict(self.boxes[0],team_score=99)]+self.boxes[1:]]:
            with self.assertRaises(ValueError):
                summarize('nba',self.games,bad,self.now)
        with self.assertRaises(ValueError):
            summarize('nba',self.games,self.boxes,self.now+timedelta(days=8))

    def test_unreviewed_bytes_never_saved_as_ratings(self):
        client = Mock()
        client.store.latest.return_value = None
        client.transport.return_value = (b'unknown',{})
        self.assertEqual(collect(client,'nba')['status'],'unavailable')
        self.assertEqual(client.store.save.call_args.args[0],'nba-ratings-attempt')

    def test_walk_forward_requires_prior_grades_same_model_and_other_day(self):
        def sample(i):
            tip = self.now+timedelta(days=i)
            factors = dict(efficiency=dict(values=dict(netRating=dict(homeMinusAway=i%2))),
                           availability={},turnaround={},market={})
            return dict(league='nba',modelVersion='v',modelFingerprint='a'*64,forecastAvailable=True,
                        kickoff=tip.isoformat(),gradedAt=(tip+timedelta(hours=3)).isoformat(),
                        features=dict(asOf=(tip-timedelta(hours=1)).isoformat(),factors=factors),
                        home='A',exactOffer=dict(selection='A'),modelCoverGivenNoPush=.5,
                        settlement='cover' if i%2 else 'loss')
        rows = list(map(sample,range(21)))
        result = evaluate(rows)['comparisons'][0]
        self.assertEqual(result['tested'],1)
        self.assertLess(result['challengerBrier'],result['currentBrier'])
        for change in [dict(gradedAt=rows[-1]['features']['asOf']),dict(modelFingerprint='b'*64),
                       dict(settlement='push'),dict(forecastAvailable=False),dict(kickoff=rows[-1]['kickoff'])]:
            self.assertEqual(evaluate([dict(rows[0],**change)]+rows[1:])['status'],'insufficient_history')
