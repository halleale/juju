from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from backend.nfl_matchup_stats import MatchupStats
from backend.nfl_signals import collect, PROVIDER
from backend.pregame_features import Reader
from backend.providers import timestamp
from backend.signal_evaluation import signals, evaluate, daily
from backend.store import Store


class NFLSignals(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Store(Path(folder.name)/'audit.db')
        self.now = timestamp('2026-12-13T14:00:00Z')
        self.game = dict(home='Miami Dolphins',away='Chicago Bears',league='nfl',eventId='game',
                         kickoff='2026-12-13T18:00:00Z',market='Spread')
        self.client = Mock(store=self.db,clock=lambda:self.now)
        self.db.save('odds','nfl:spreads',dict(quotes=[self.game]*4),self.now)
        schedule,stats = [],[]
        for i in range(1,8):
            schedule.append(dict(game_id=str(i),week=str(i),game_type='REG',season='2026',
                gameday=f'2026-11-{i:02}' if i<7 else '2026-12-13',gametime='13:00',
                home_team='MIA',away_team='CHI',home_score='21',away_score='10'))
            for team,other,n in [('MIA','CHI',1),('CHI','MIA',0)]:
                stats.append(dict(team=team,opponent_team=other,season='2026',week=str(i),season_type='REG',
                    game_id=str(i),attempts='30',carries='22',passing_epa=str(n*4),sacks_suffered=str(2-n),
                    rushing_epa=str(n*3 if i<7 else -100),passing_interceptions=str(1-n)))
        self.source = MatchupStats(schedule,stats,self.now-timedelta(hours=2))

    def test_collect_cache_cutoff_and_optional_weather(self):
        with patch('backend.nfl_signals.fetch_matchup_stats',return_value=self.source) as fetch:
            self.assertEqual(collect(self.client),dict(status='saved',games=1))
            self.assertEqual(collect(self.client)['status'],'cached')
            fetch.assert_called_once()
        self.assertFalse(self.db.latest(PROVIDER,'2026-12-13')['data']['recommendationsEnabled'])
        r = Reader(self.db,'nfl')
        self.assertEqual(r.efficiency(self.game,self.now-timedelta(seconds=1))['status'],'unavailable')
        v = r.efficiency(self.game,self.now)['values']
        self.assertGreater(v['rushMatchup'],0)
        self.assertLess(v['interceptionMatchup'],0)
        self.assertNotIn('passingWindInteraction',v)
        for roof in ('open','closed'):
            weather = dict(kind='weather',observedAt=self.now.isoformat(),validThrough=self.game['kickoff'],
                url='https://api.weather.gov/gridpoints/MFL/1,2',secondaryUrl='https://example.org/roof',
                weatherMetrics=dict(roof=roof,windMph=10))
            self.db.save('verified-context','nfl:game',dict(kickoff=self.game['kickoff'],
                teams=[self.game['away'],self.game['home']],entries=[weather]),self.now)
            packet = Reader(self.db,'nfl').freeze(self.game,self.now,self.now)
            result = dict(signals(dict(self.game,features=packet,exactOffer=dict(selection=self.game['away']))))
            self.assertEqual(result['rushMatchup'],-v['rushMatchup'])
            self.assertEqual('passingWindInteraction' in result,roof=='open')

    def test_missing_and_duplicate_stats_and_late_games(self):
        del self.source.stats[0]['rushing_epa']
        with patch('backend.nfl_signals.fetch_matchup_stats',return_value=self.source):
            collect(self.client)
        values = Reader(self.db,'nfl').efficiency(self.game,self.now)['values']
        self.assertNotIn('rushMatchup',values)
        self.assertIn('interceptionMatchup',values)
        self.client.clock = lambda: self.now+timedelta(hours=3)
        self.assertEqual(collect(self.client)['status'],'no_upcoming_games')
        self.source.stats.append(self.source.stats[1])
        self.assertIsNone(MatchupStats(self.source.schedule,self.source.stats,self.source.observed).for_game(self.game,self.now))

    def test_only_market_grade_is_never_a_model_forecast(self):
        rows = []
        for i in range(21):
            tip = self.now+timedelta(days=i)
            factors = dict(market={},availability={},turnaround={},efficiency=dict(values=dict(rushMatchup=i%2)))
            rows.append(dict(self.game,kickoff=tip.isoformat(),exactOffer=dict(selection=self.game['home']),
                gradedAt=(tip+timedelta(hours=4)).isoformat(),features=dict(asOf=(tip-timedelta(hours=1)).isoformat(),
                factors=factors),settlement='cover' if i%2 else 'loss',forecastAvailable=False,marketCoverGivenNoPush=.5))
        report = evaluate(rows)
        result = report['comparisons'][0]
        self.assertEqual(result['baseline'],'market_only')
        self.assertNotIn('currentBrier',result)
        self.assertEqual(result['tested'],1)
        self.assertFalse(report['recommendationsEnabled'])
        for change in [dict(settlement='push'),dict(league='nba'),dict(forecastAvailable=True,modelVersion='v',
                modelFingerprint='a'*64,modelCoverGivenNoPush=.5)]:
            self.assertEqual(evaluate([dict(rows[0],**change)]+rows[1:])['status'],'insufficient_history')
        daily(self.db,'nfl',self.now)
        saved = self.db.latest('private-signal-audit','nfl')['data']
        self.assertEqual(saved['windowDays'],112)
        self.assertNotIn('rows',saved)

    def prepare_nfl(self):
        with patch('backend.nfl_signals.fetch_matchup_stats',return_value=self.source):
            collect(self.client)
        cut = self.now + timedelta(minutes=170)
        game = dict(self.game,decisionKey='early:game',savedAt=self.now.isoformat())
        self.db.save('agent-decision','nfl',game,self.now)
        quotes = [dict(game,bookKey=b,selection=game[s],line=line,period='full_game',odds=-110,
                       providerUpdatedAt=cut.isoformat(),timestampScope='market',capturedAt=cut.isoformat())
                  for b in ('draftkings','fanduel','betmgm','betrivers')
                  for s,line in [('home',-3.5),('away',3.5)]]
        self.db.save('odds','nfl:spreads',dict(quotes=quotes),cut)
        return cut, game, quotes

    def test_private_registration_replays_saved_prior_and_never_backfills(self):
        from backend.validation import register_due, grade_due, report
        from backend.nfl_private import fitted
        from backend.model_experiments import verified_comparison
        cut, game, quotes = self.prepare_nfl()
        row, = register_due(self.db,cut,private_nfl=True)
        self.assertIn(row['status'], ('test_pass','test_lean'))
        self.assertEqual(row['historyEvidence']['historyGames'],867)
        self.assertTrue(verified_comparison(row,cut))
        self.assertEqual(sum(fitted()[0].cases.values()),867)
        self.assertFalse(row['publishPicks'])
        self.assertEqual(register_due(self.db,cut,private_nfl=True),[])
        later = cut + timedelta(hours=5)
        self.db.save('odds-finals','nfl',dict(results=[dict(game,homeScore=21,awayScore=14,
                     providerUpdatedAt=later.isoformat())]),later)
        grade_due(self.db,later)
        history = {}
        audit = report(self.db,'nfl',later,owner_history=history)
        self.assertEqual(audit['forecastedGames'],1)
        self.assertIn(history['nfl']['recent'][0]['outcome'],('cover','loss'))

    def test_no_private_forecast_without_exact_evidence(self):
        from backend.nfl_private import register
        cut, game, quotes = self.prepare_nfl()
        reader = Reader(self.db,'nfl')
        data = dict(game,offers=quotes,savedAt=cut.isoformat(),quoteSnapshotId=1)
        self.assertTrue(register(reader,data,cut))
        for change in [dict(offers=quotes[:4]),dict(home='Another Team'),dict(eventId='different'),
                       dict(savedAt=(cut+timedelta(seconds=1)).isoformat())]:
            self.assertIsNone(register(reader,dict(data,**change),cut))

    def test_registered_nfl_abstention_is_graded_against_market_only(self):
        from backend.validation import register_due, grade_due, report
        cut, game, quotes = self.prepare_nfl()
        row = register_due(self.db,cut)[0]
        self.assertEqual(row['status'],'not_evaluated')
        later = cut + timedelta(hours=5)
        self.db.save('odds-finals','nfl',dict(results=[dict(game,homeScore=21,awayScore=14,
                     providerUpdatedAt=later.isoformat())]),later)
        grade_due(self.db,later)
        audit = report(self.db,'nfl',later,include_feature_rows=True)
        self.assertEqual(audit['forecastedGames'],0)
        packet = audit['featureDataset']
        self.assertEqual(packet['gradedMarketOnlyPackets'],1)
        comparisons = packet['signalEvaluation']['comparisons']
        self.assertTrue(all(c['baseline']=='market_only' for c in comparisons))
        self.assertTrue({'spreadVsMedian','sameLineNoVigGap','rushMatchup','interceptionMatchup',
                         'opponent_adjusted_passing','recent_sack_rate_matchup'} <= {c['signal'] for c in comparisons})

    def test_qb_change_requires_two_prior_same_player_receipts(self):
        from backend.injuries import SOURCE
        game = dict(self.game, decisionKey='current')
        def save(key, minutes, status, player='Test QB', source=SOURCE):
            checked = self.now-timedelta(minutes=minutes)
            entry = dict(kind='availability', team=game['home'], player=player, position='QB',
                         status=status, checkedAt=checked.isoformat(), sourceUrl=source)
            self.db.save('agent-decision','nfl',dict(game, decisionKey=key, evidence=[entry]), checked)
        def measure():
            receipt = Reader(self.db,'nfl').availability(game,self.now)
            f = dict(availability=receipt,market={},efficiency={},turnaround={})
            row = dict(game,features=dict(factors=f),exactOffer=dict(selection=game['away']))
            return dict(signals(row)).get('trackedQbOutChange')
        save('current',2,'Out')
        save('other',5,'Questionable',player='Other QB')
        save('late',-5,'Doubtful')
        save('bad',8,'Out',source='https://invalid.example')
        self.assertIsNone(measure())
        save('before',30,'Questionable')
        self.assertEqual(measure(),-1)
        save('conflict',30,'Out')
        self.assertIsNone(measure())

    def test_rescan_replaces_older_flag_only_after_receipt(self):
        from backend.injuries import capture_flags, SOURCE
        game = dict(self.game, decisionKey='original')
        old = self.now-timedelta(hours=3)
        entry = dict(kind='availability',team=game['home'],player='A QB',status='Questionable',
                     position='QB',checkedAt=old.isoformat(),sourceUrl=SOURCE)
        self.db.save('agent-decision','nfl',dict(game,evidence=[entry]),old)
        report = dict(checkedAt=self.now.isoformat(),entries=[dict(teamName=game['home'],player='A QB',
                                                                   status='Out',position='QB')])
        with patch('backend.injuries.InjuryReader.check',return_value=report) as check:
            self.assertEqual(capture_flags(self.client,[game],lambda:False),0)
            check.assert_not_called()
            self.assertEqual(capture_flags(self.client,[game],lambda:True),1)
        def flags(row,delta):
            return Reader(self.db,'nfl').availability(row,self.now+timedelta(seconds=delta))
        self.assertEqual(flags(game,-1)['status'],'unavailable')
        self.assertEqual(flags(game,901)['status'],'unavailable')
        self.assertEqual(flags(dict(game,away='Other'),0)['status'],'unavailable')
        player = flags(game,0)['players'][0]
        self.assertEqual((player['status'],player['priorFlag']),('Out','Questionable'))
