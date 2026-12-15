from datetime import datetime, timedelta, timezone
import unittest

from backend.nfl_market_signals import close_comparison, market_report
from backend.nfl_signal_packet import signal_packet
from backend.providers import normalize_odds


class MarketSignalTests(unittest.TestCase):
    def setUp(self):
        self.tip=datetime(2026,12,13,18,tzinfo=timezone.utc)
        self.cut=self.tip-timedelta(minutes=65)
        self.ids=dict(event_id='g',kickoff=self.tip,home='Home',away='Away',selection='Home')

    def snap(self, at, home_line, home_price, away_price=-110, market_ts=True):
        market=dict(key='spreads',outcomes=[dict(name='Home',point=home_line,price=home_price),
                                          dict(name='Away',point=-home_line,price=away_price)])
        if market_ts:
            market['last_update']=at.isoformat()
        raw=[dict(id='g',sport_key='americanfootball_nfl',home_team='Home',away_team='Away',
                  commence_time=self.tip.isoformat(),bookmakers=[
                      dict(key=book,last_update=at.isoformat(),markets=[market])
                      for book in ('draftkings','fanduel','betmgm')])]
        return dict(ingestedAt=at.isoformat(),data={'quotes':normalize_odds(raw,'nfl',at.isoformat())})

    def test_cross_key_and_cohort_agreement_without_lookahead(self):
        history=[self.snap(self.cut-timedelta(hours=3),-2.5,-110),
                 self.snap(self.cut,-3.5,-110),
                 self.snap(self.cut+timedelta(seconds=1),-7.5,-130)]
        r=market_report(history,cutoff=self.cut,**self.ids)
        self.assertEqual(r['spreadAgreement'],{'morePoints':0,'fewerPoints':3})
        book=r['books']['draftkings']
        self.assertEqual(book['net']['crossedKeyNumbers'],[-3])
        self.assertEqual(book['latestSaved']['line'],-3.5)
        self.assertFalse(r['causalityVerified'])

    def test_price_only_and_book_timestamp_rejected(self):
        history=[self.snap(self.cut-timedelta(minutes=1),-3,-110),self.snap(self.cut,-3,-115)]
        price=market_report(history,cutoff=self.cut,**self.ids)['books']['fanduel']['net']
        self.assertEqual(price['kind'],'price_only')
        self.assertGreater(price['breakEvenChange'],0)
        self.assertEqual(market_report([self.snap(self.cut,-3,-110,market_ts=False)],cutoff=self.cut,**self.ids)['state'],
                         'missing')

    def test_close_requires_pregame_near_close_same_offer_and_is_not_profit(self):
        early=self.snap(self.cut,-3,-110)
        later=self.snap(self.tip-timedelta(minutes=3),-3,-118)
        live=self.snap(self.tip+timedelta(seconds=1),-4.5,-140)
        original={**early['data']['quotes'][0],'capturedAt':early['ingestedAt']}
        r=close_comparison([early,later,live],entry=original,kickoff=self.tip)
        self.assertEqual(r['market']['price'],-118)
        self.assertTrue(r['profitabilityNotInferred'])
        self.assertEqual(close_comparison([early,live],entry=original,kickoff=self.tip)['state'],'no_near_close_quote')

    def test_packet_names_missing_inputs_instead_of_using_sack_proxy(self):
        row={'eventId':'g','home':'Home','away':'Away','kickoff':self.tip.isoformat()}
        r=signal_packet(row,cutoff=self.cut,market_snapshots=[self.snap(self.cut,-3,-110)])
        self.assertEqual(r['market']['state'],'observed')
        self.assertEqual(r['pressure']['status'],'unavailable')
        self.assertFalse(r['publishPicks'])
        self.assertFalse(r['usedInForecast'])
