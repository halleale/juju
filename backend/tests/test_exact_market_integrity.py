from datetime import datetime, timedelta, timezone
from unittest import TestCase

from backend.fair_value import sharp_fair_value
from backend.picks import build_pick

NOW = datetime(2026, 12, 25, 18, tzinfo=timezone.utc)
AT = NOW.isoformat()


def quote(book, side, line, odds=-110, **kw):
    return {'eventId':'game1','league':'nba','home':'Home','away':'Away',
            'period':'full_game','market':'Spread','kickoff':(NOW+timedelta(hours=2)).isoformat(),
            'providerUpdatedAt':AT,'ingestedAt':AT,'timestampScope':'market',
            'bookKey':book,'selection':side,'line':line,'odds':odds,**kw}


def pair(book, line=-3.5, **kw):
    return [quote(book,'Home',line,-115,**kw),quote(book,'Away',-line,-105,**kw)]


class ExactMarketIntegrityTests(TestCase):
    def diagnose(self, quotes):
        return sharp_fair_value(quotes, home='Home', away='Away', now=NOW, event_id='game1')

    def test_matched_reference_and_fd_crosscheck(self):
        d=self.diagnose(pair('pinnacle')+pair('draftkings')+pair('fanduel'))
        self.assertEqual(d['state'],'observed')
        self.assertEqual([x['selection'] for x in d['comparisons']],['Home','Away'])
        self.assertTrue(all(x['referenceOffer']['bookKey']=='draftkings' for x in d['comparisons']))
        self.assertEqual(len(d['crossCheckOffers']),2)
        self.assertIsNone(d['bestUsOffer'])
        self.assertIsNone(d['edgeVsSharp'])

    def test_line_mismatch_never_transfers_price(self):
        d=self.diagnose(pair('pinnacle')+pair('draftkings',-2.5)+pair('fanduel'))
        self.assertEqual(d['state'],'reference_unavailable')
        self.assertEqual(d['comparisons'],[])

    def test_fd_mismatch_excluded(self):
        d=self.diagnose(pair('pinnacle')+pair('draftkings')+pair('fanduel',-2.5))
        self.assertEqual(d['state'],'observed')
        self.assertEqual(d['crossCheckOffers'],[])

    def test_other_event_period_stale_and_unmirrored(self):
        variants=[pair('draftkings',eventId='game2'),pair('draftkings',period='first_half'),pair('draftkings',ingestedAt=(NOW-timedelta(seconds=1)).isoformat(),providerUpdatedAt=(NOW-timedelta(seconds=1)).isoformat()),
                  pair('draftkings',providerUpdatedAt=(NOW-timedelta(minutes=6)).isoformat()),
                  [quote('draftkings','Home',-3.5),quote('draftkings','Away',4.5)],
                  [quote('draftkings','Home',-3.5)],pair('draftkings',timestampScope='book')]
        for variant in variants:
            with self.subTest(variant=variant):
                self.assertNotEqual(self.diagnose(pair('pinnacle')+variant)['state'],'observed')

    def test_market_probability_never_creates_stake_even_with_ai_alignment(self):
        d=self.diagnose(pair('pinnacle')+pair('draftkings')+pair('fanduel'))
        p=build_pick({'home':'Home','away':'Away'},d,{'state':'live','supportsSide':'home'})
        self.assertEqual(p['tier'],'NOT_EVALUATED')
        self.assertEqual(p['units'],0)
        self.assertEqual(p['sizing']['stake'],0)
        self.assertIsNone(p['fairProbability'])
        self.assertIsNone(p['edge'])
        self.assertEqual(len(p['marketDiagnostics']),2)
