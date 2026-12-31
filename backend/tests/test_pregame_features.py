from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.pregame_features import Reader, verified_packet, market_label_offer
from backend.store import Store
from backend.validation import register_due, grade_due, report


class PregameFeaturesTest(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(Path(temp.name)/'test.sqlite')
        self.now = datetime(2026,12,26,18,tzinfo=timezone.utc)
        self.tip = self.now+timedelta(minutes=70)
        self.row = dict(league='nba',eventId='game',home='New York Knicks',away='San Antonio Spurs',
                        decisionKey='early:game',kickoff=self.tip.isoformat(),
                        savedAt=(self.now-timedelta(hours=2)).isoformat())

    def quotes(self,at,line=-3.5,home_odds=-110,away_odds=-110,book='draftkings'):
        q = {**self.row,'market':'Spread','period':'full_game','bookKey':book,
             'providerUpdatedAt':(at-timedelta(seconds=10)).isoformat(),
             'timestampScope':'market','capturedAt':at.isoformat()}
        return [{**q,'selection':self.row['home'],'line':line,'odds':home_odds},
                {**q,'selection':self.row['away'],'line':-line,'odds':away_odds}]

    def market(self,old_line=-3.5):
        earlier = self.now-timedelta(minutes=30)
        self.db.save('odds','nba:spreads',{'quotes':self.quotes(earlier,old_line,-105,-115)},earlier)
        quotes = self.quotes(self.now)+self.quotes(self.now,book='fanduel')
        self.db.save('odds','nba:spreads',{'quotes':quotes},self.now)
        return Reader(self.db,'nba').freeze(self.row,self.now,self.now,
                    snapshot=self.db.latest('odds','nba:spreads'),offers=quotes)

    def test_same_line_prices_and_moved_line_are_distinct(self):
        market = self.market()['factors']['market']
        self.assertEqual(market['status'],'available')
        self.assertEqual(market['prior']['homeLineMovement'],0)
        self.assertIsNotNone(market['prior']['sameLinePriceMovement'])
        self.assertEqual(market['otherBooksSameLine'][0]['bookKey'],'fanduel')
        # Change the earlier quote, preserving the current snapshot.
        with TemporaryDirectory() as new:
            self.db = Store(Path(new)/'test.sqlite')
            market = self.market(-2.5)['factors']['market']
            self.assertEqual(market['prior']['homeLineMovement'],-1)
            self.assertIsNone(market['prior']['priorHomeNoVigProbability'])
            self.assertIsNone(market['prior']['sameLinePriceMovement'])

    def test_cutoff_source_identity_and_no_future_backfill(self):
        prior = self.now-timedelta(minutes=10)
        game = dict(home='NYK',away='SAS',tip=self.tip.isoformat(),status=1,gameId='0022600001')
        self.db.save('nba-official-schedule','2026-12-26',{'games':[game]},prior)
        injury = dict(team='New York Knicks',matchup='SAS@NYK',player='Example, Player',
                      status='Out',gameDate='2026-12-26',wallTime='02:10')
        published = self.now-timedelta(minutes=30)
        raw = dict(url='https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-26_12_30PM.pdf',
                   publishedAt=published.isoformat(),rows=[injury])
        self.db.save('nba-official','injuries',raw,prior)
        self.db.save('nba-official','injuries',{**raw,'rows':[{**injury,'status':'Available'}]},self.now+timedelta(minutes=1))
        self.db.save('nba-minutes','nba',dict(observedAt=published.isoformat(),sourceUrl='https://example.com/minutes',
                     players=[dict(team=self.row['home'],player=injury['player'],minutes=30)]),prior)
        rating = dict(observedAt=published.isoformat(),sourceUrl='https://example.com/ratings',
                      teams={self.row['home']:dict(netRating=4,pace=99),self.row['away']:dict(netRating=1,pace=101)})
        self.db.save('nba-ratings','nba',rating,prior)
        self.db.save('nba-ratings','nba',{**rating,'teams':{}},self.now+timedelta(minutes=1))
        start = self.tip-timedelta(hours=25)
        prev = dict(league='nba',eventId='previous',home=self.row['home'],away='Other',
                    kickoff=start.isoformat(),homeScore=106,awayScore=99,
                    providerUpdatedAt=(start+timedelta(hours=2)).isoformat())
        self.db.save('odds-finals','nba',{'results':[prev]},prior)
        packet = Reader(self.db,'nba').freeze(self.row,self.now,self.now)
        self.assertIsNotNone(verified_packet({**self.row,'pregameFeatures':packet},self.now))
        a = packet['factors']['availability']
        self.assertEqual(a['status'],'partial')
        self.assertEqual(a['players'][0]['status'],'Out')
        self.assertEqual(a['players'][0]['observedAverageMinutes'],30)
        self.assertFalse(a['bothTeamsListed'])
        self.assertEqual(a['unlistedPlayerStatus'],'unknown')
        self.assertEqual(packet['factors']['efficiency']['values']['netRating']['homeMinusAway'],3)
        self.assertTrue(packet['factors']['turnaround']['values']['home']['shortObservedTurnaround'])
        self.assertNotIn('away',packet['factors']['turnaround']['values'])
        for delta in (10,-10,16):
            quote = dict(self.row,kickoff=(self.tip+timedelta(minutes=delta)).isoformat())
            result = Reader(self.db,'nba').availability(quote,self.now)
            self.assertEqual(result['status'],'partial' if abs(delta)<=15 else 'unavailable')
        # A stale report cannot become current when no new source is present.
        self.assertEqual(Reader(self.db,'nba').availability(self.row,self.now-timedelta(minutes=20))['status'],'unavailable')
        packet['factors']['availability']['players'][0]['status']='Available'
        self.assertIsNone(verified_packet({**self.row,'pregameFeatures':packet},self.now))

    def test_college_break_is_distinct_from_feed_staleness(self):
        row = dict(self.row,league='ncaab')
        at = self.now-timedelta(minutes=5)
        last = (at-timedelta(days=12)).isoformat()
        data = dict(observedAt=at.isoformat(),sourceUrl='https://example.com/box',
                    through=(at-timedelta(days=1)).isoformat(),method='raw',
                    teams={row[k]:dict(netRating=2,pace=72,lastStart=last) for k in ('home','away')})
        self.db.save('ncaab-ratings','ncaab',data,at)
        reader = Reader(self.db,'ncaab')
        self.assertEqual(reader.efficiency(row,self.now)['status'],'available')
        self.assertEqual(reader.efficiency(row,self.now+timedelta(days=6))['status'],'unavailable')
        self.assertEqual(reader.efficiency(row,at-timedelta(seconds=1))['status'],'unavailable')

    def test_model_abstention_keeps_exact_market_label_separate(self):
        self.market()
        self.db.save('agent-decision','nba',self.row,self.now-timedelta(hours=2))
        row = register_due(self.db,self.now)[0]
        self.assertNotIn(row['status'],('test_lean','test_pass'))
        packet = verified_packet(row,self.now)
        self.assertIsNotNone(market_label_offer(row,packet))
        self.assertIsNone(market_label_offer({**row,'offers':row['offers'][:1]},packet))
        later = self.tip+timedelta(hours=3)
        self.db.save('odds-finals','nba',{'results':[{**self.row,'homeScore':105,'awayScore':100,
                     'providerUpdatedAt':later.isoformat()}]},later)
        grade_due(self.db,later)
        grade_due(self.db,later)
        result = report(self.db,'nba',later,include_feature_rows=True)
        dataset = result['featureDataset']
        self.assertEqual(result['forecastedGames'],0)
        self.assertEqual(result['abstainedGames'],1)
        self.assertEqual(result['pendingGrades'],0)
        self.assertEqual(result['models'],[])
        self.assertEqual(dataset['gradedMarketOnlyPackets'],1)
        self.assertEqual(dataset['rows'][0]['settlement'],'cover')
        self.assertFalse(dataset['rows'][0]['forecastAvailable'])
        self.assertIsNone(dataset['rows'][0]['modelCoverGivenNoPush'])
        self.assertEqual(dataset['priorSameLineBenchmark']['games'],1)
        self.assertNotIn('rows',report(self.db,'nba',later)['featureDataset'])

    def test_other_books_require_exact_capture_and_unique_brand(self):
        from backend.signal_evaluation import signals
        reader = Reader(self.db,'nba')
        ref = self.quotes(self.now)
        other = self.quotes(self.now,book='fanduel')+self.quotes(self.now,book='betmgm')
        self.db.save('odds','nba:spreads',dict(quotes=ref+other),self.now)
        snapshot = self.db.latest('odds','nba:spreads')

        def freeze(extra):
            return reader.market(self.row,self.now,snapshot,ref+other+extra,ref[0])

        third = self.quotes(self.now,book='caesars')
        for extra in ([],third[:1],third+third,third+self.quotes(self.now,book='williamhill_us'),
                      self.quotes(self.now-timedelta(seconds=1),book='caesars'),
                      [dict(q,providerUpdatedAt=(self.now-timedelta(hours=1)).isoformat()) for q in third]):
            self.assertEqual(freeze(extra)['consensus'],{})
        self.assertEqual(freeze(third)['consensus'],
                         dict(otherBooks=3,homeLineVsMedian=0,sameLineBooks=3,homeNoVigGap=0))
        quotes = ref+sum((self.quotes(self.now,-4,book=b) for b in ('betmgm','fanduel','caesars')),[])
        market = reader.market(self.row,self.now,snapshot,quotes,ref[0])
        factors = dict(market=market,availability={},turnaround={},efficiency={})
        for offer,expected in zip(ref,(.5,-.5)):
            row = dict(self.row,exactOffer=offer,features=dict(factors=factors))
            data = dict(signals(row))
            self.assertEqual(data['spreadVsMedian'],expected)
            self.assertNotIn('sameLineNoVigGap',data)
            row['exactOffer'] = dict(offer,odds=-120)
            self.assertNotIn('spreadVsMedian',dict(signals(row)))

    def test_exact_spread_price_gap_excludes_different_lines(self):
        from backend.signal_evaluation import signals
        quotes = self.quotes(self.now)
        for book in ('fanduel','betmgm','betrivers'):
            quotes += self.quotes(self.now,-3.5,-120,100,book)
        quotes += self.quotes(self.now,-4,100,-120,'fanatics')
        self.db.save('odds','nba:spreads',dict(quotes=quotes),self.now)
        packet = Reader(self.db,'nba').freeze(self.row,self.now,self.now,
            snapshot=self.db.latest('odds','nba:spreads'),offers=quotes,evaluated=quotes[1])
        data = dict(signals(dict(self.row,exactOffer=quotes[1],features=packet)))
        self.assertAlmostEqual(data['sameLineNoVigGap'],.5-12/23)

    def test_matchup_uses_only_prior_receipts_and_is_selection_relative(self):
        from backend.signal_evaluation import signals
        last = (self.now-timedelta(days=1)).isoformat()
        def save(seen, shooting):
            teams = {team:dict(lastStart=last,games=7,netRating=1,pace=95,
                     fourFactors=dict(effectiveFg=rate,effectiveFgAllowed=.5))
                     for team,rate in [(self.row['home'],shooting),(self.row['away'],.5)]}
            self.db.save('nba-ratings','nba',dict(teams=teams,contextVersion=3,rolling=True,
                observedAt=seen.isoformat(),through=last,sourceUrl='https://example.org/box'),seen)
        save(self.now,.605)
        save(self.now+timedelta(minutes=1),.32)
        packet = Reader(self.db,'nba').freeze(self.row,self.now,self.now)
        for offer,expected in zip(self.quotes(self.now),(.05,-.05)):
            data = dict(signals(dict(self.row,exactOffer=offer,features=packet)))
            self.assertAlmostEqual(data['effectiveFg'],expected)
            self.assertNotIn('offensiveReboundRate',data)
        self.assertFalse(packet['recommendationsEnabled'])
