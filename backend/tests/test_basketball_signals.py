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

    def test_paired_four_factors_and_missing_data(self):
        from backend.matchup_signals import matchups
        for r in self.boxes:
            r.update(field_goals_made=40,three_point_field_goals_made=10,
                     defensive_rebounds=35,free_throws_attempted=25)
            if r['team_home_away']=='away':
                r.update(field_goals_made=35,total_turnovers=20,defensive_rebounds=45)
        def teams():
            return summarize('nba',self.games,self.boxes,self.now)['teams']
        data = teams()
        home,away = (data[k]['fourFactors'] for k in ('One','Two'))
        self.assertEqual(home['effectiveFg'],.5)
        self.assertAlmostEqual(home['turnoverRate'],15/116)
        self.assertAlmostEqual(home['freeThrowRate'],25/90)
        self.assertAlmostEqual(home['offensiveReboundRate'],5/50)
        self.assertEqual(home['effectiveFgAllowed'],away['effectiveFg'])
        matchup = matchups(home,away)
        self.assertAlmostEqual(matchup['effectiveFg']['homeMinusAway'],.5-40/90)
        self.assertLess(matchup['turnoverRate']['homeMinusAway'],0)
        self.boxes[0]['field_goals_made'] = None
        self.assertTrue(all('fourFactors' not in t and 'pace' in t for t in teams().values()))

    def test_separate_challengers_use_prior_games_and_both_baselines(self):
        from backend.matchup_signals import METRICS
        rows = []
        for i in range(21):
            tip = self.now + timedelta(days=i)
            captured = (tip-timedelta(hours=1)).isoformat()
            x = i % 2
            market = dict(bookKey='draftkings',homeLine=-3.5,homeOdds=-110,capturedAt=captured,
                          consensus=dict(homeLineVsMedian=x,homeNoVigGap=x*.02))
            availability = dict(bothTeamsListed=True,counts=dict(home={'Out':1},away={'Available':1}),
                minutesScope='last_five_team_games',players=[dict(status='Out',team='A',
                observedAverageMinutes=20,startsLastFive=x*5)])
            factors = dict(market=market,turnaround={},availability=availability,
                           efficiency=dict(values={k:dict(homeMinusAway=x*.1) for k in METRICS}))
            offer = dict(selection='A',bookKey='draftkings',line=-3.5,odds=-110,capturedAt=captured)
            rows.append(dict(league='nba',modelVersion='v',modelFingerprint='b'*64,forecastAvailable=True,
                kickoff=tip.isoformat(),gradedAt=(tip+timedelta(hours=3)).isoformat(),home='A',
                features=dict(asOf=captured,factors=factors),exactOffer=offer,modelCoverGivenNoPush=.52,
                marketCoverGivenNoPush=.5,settlement='cover' if x else 'loss'))
        self.assertEqual(evaluate(rows[:20])['status'],'insufficient_history')
        report = evaluate(rows)
        self.assertFalse(report['recommendationsEnabled'])
        tested = {c['signal']:c for c in report['comparisons'] if c['tested']}
        self.assertEqual(set(tested),{*METRICS,'spreadVsMedian','sameLineNoVigGap','listedOutStarterEquivalents'})
        for c in tested.values():
            self.assertEqual(c['tested'],1)
            self.assertAlmostEqual(c['currentBrier'],.52**2)
            self.assertAlmostEqual(c['noVigBrier'],.25)
            self.assertLess(c['challengerBrier'],.25)
