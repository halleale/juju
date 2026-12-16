from datetime import datetime, timezone, timedelta
from unittest import TestCase

from backend.basketball_shadow_margin import basketball_forecast
from backend.spread_shadow_mvp import evaluate


class ShadowMVPTests(TestCase):
    tip=datetime(2026,12,15,1,15,tzinfo=timezone.utc)

    def pair(self, odds=-110):
        t=self.tip
        snap=t-timedelta(minutes=70)
        q=dict(eventId='one',home='Home',away='Away',bookKey='book',kickoff=t.isoformat(),
               selection='Home',line=-3,odds=odds,capturedAt=snap.isoformat(),
               providerUpdatedAt=(snap-timedelta(minutes=2)).isoformat())
        return dict(eventId='one',kickoff=t.isoformat(),frozenAt=snap.isoformat(),quote=q,
                    oppositeQuote={**q,'selection':'Away','line':3,'odds':-110 if odds==-110 else 110},
                    modelContext={'league':'nfl','eventId':'one','homeLine':-3,
                                  'cutoff':(t-timedelta(minutes=60)).isoformat(),'modelVersion':'fixture'},
                    model={'cover':.53,'push':.04,'loss':.43},
                    marginAdjustments={'passing':.35})

    def test_exact_price_can_change_verdict_without_changing_cover_side(self):
        a,b=[evaluate('nfl',self.pair(o)) for o in (-110,-140)]
        self.assertEqual((a['status'],b['status']),('test_lean','test_pass'))
        self.assertEqual(a['likelyCoverSide']['selection'],b['likelyCoverSide']['selection'])
        self.assertEqual(a['modelPush'],.04)
        self.assertFalse(a['publishPicks'])

    def test_missing_stale_shifted_or_late_are_not_passes(self):
        r=self.pair()
        for bad in ({}, {**r,'frozenAt':(self.tip-timedelta(minutes=59)).isoformat()},
                    {**r,'quote':{**r['quote'],'providerUpdatedAt':(self.tip-timedelta(minutes=90)).isoformat()}},
                    {**r,'oppositeQuote':{**r['oppositeQuote'],'line':3.5}}):
            self.assertEqual(evaluate('nfl',bad)['status'],'not_evaluated')

    def test_mirrored_spread_change_requires_a_new_forecast(self):
        r=self.pair()
        r['quote']['line'],r['oppositeQuote']['line']=-3.5,3.5
        self.assertEqual(evaluate('nfl',r)['reason'],'forecast_spread_not_verified')
        r['modelContext']['homeLine']=-3.5
        self.assertEqual(evaluate('nfl',r)['reason'],'invalid_push_for_half_point')

    def test_cover_probability_is_bound_to_its_own_side(self):
        r=self.pair(-140)
        r['oppositeQuote']['odds']=130
        r['model']={'cover':.49,'push':.04,'loss':.47}
        v=evaluate('nfl',r)
        self.assertEqual((v['likelyCoverSide']['selection'],v['likelyCoverSide']['modelCover']),('Home',.49))
        self.assertEqual((v['evaluatedOffer']['selection'],v['evaluatedOffer']['modelCover']),('Away',.47))

    def test_basketball_uses_league_specific_past_results_and_handles_pushes(self):
        now=self.tip-timedelta(minutes=60)
        past=[]
        for n in range(25):
            start=now-timedelta(days=n+1)
            past.append(dict(eventId=str(n),home='Home' if n%2 else 'Away',away='Other',
                             kickoff=start.isoformat(),providerUpdatedAt=(start+timedelta(hours=3)).isoformat(),
                             homeScore=112 if n%2 else 99,awayScore=105,neutral=False))
        future={**past[0],'eventId':'future','providerUpdatedAt':now.isoformat(),'homeScore':200}
        for league in ('nba','ncaab'):
            league_past=[{**g,'league':league} for g in past]
            a=basketball_forecast(league,'Home','Away',now,-3,league_past,neutral=False)
            self.assertIsNotNone(a)
            self.assertEqual(a,basketball_forecast(league,'Home','Away',now,-3,league_past+[{**future,'league':league}],neutral=False))
            self.assertGreater(a['model']['push'],0)
            self.assertEqual(basketball_forecast(league,'Home','Away',now,-3.5,league_past,neutral=False)['model']['push'],0)
            self.assertIsNone(basketball_forecast(league,'Home','Away',now,-3,league_past[:2],neutral=False))
            self.assertIsNone(basketball_forecast(league,'Home','Away',now,-3,league_past,neutral=None))
            self.assertFalse(a['publishPicks'])
