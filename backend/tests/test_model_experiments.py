from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest import TestCase

from backend.model_experiments import fingerprint, freeze, verified_comparison, summarize
from backend.validation_metrics import pilot_size


class ExperimentTests(TestCase):
    def setUp(self):
        self.now = datetime(2026,12,26,18,tzinfo=timezone.utc)
        self.tip = (self.now+timedelta(minutes=70)).isoformat()
        quote = dict(bookKey='draftkings', odds=-110, capturedAt=self.now.isoformat())
        self.home = dict(quote, selection='Home',line=-3.5)
        self.away = dict(quote, selection='Away',line=3.5)
        self.evaluation = {'evaluatedOffer':dict(self.away,modelCoverGivenNoPush=.6,marketCoverGivenNoPush=.5)}
        self.version = 'nba-margin-shadow-v2-history'
        self.fp = fingerprint('nba',self.version)
        self.variants = {'team_only':{'cover':.3,'push':0.,'loss':.7},
                         'market_margin_only':{'cover':.5,'push':0.,'loss':.5}}

    def row(self):
        c=freeze('nba','event',self.tip,(self.home,self.away),self.evaluation,self.variants,self.fp,self.now)
        return dict(league='nba',eventId='event',kickoff=self.tip,modelVersion=self.version,
                    modelFingerprint=self.fp,evaluation=self.evaluation,modelComparison=c)

    def test_complement_away_and_reject_tampering(self):
        row=self.row()
        self.assertEqual(row['modelComparison']['alternativeProbabilities']['team_only'],.7)
        self.assertIsNotNone(verified_comparison(row,self.now))
        bad=deepcopy(row)
        bad['modelComparison']['alternativeProbabilities']['team_only']=.9
        self.assertIsNone(verified_comparison(bad,self.now))
        self.assertIsNone(verified_comparison(row,self.now+timedelta(seconds=1)))
        self.assertEqual(summarize([(row,self.now,dict(self.away,settlement='push'))]),[])
        self.assertEqual(summarize([(row,self.now,dict(self.home,settlement='cover'))]),[])
        scores=summarize([(row,self.now,dict(self.away,settlement='cover'))])
        self.assertEqual(len(scores),2)
        team=next(r for r in scores if r['alternative']=='team_only')
        self.assertAlmostEqual(team['alternativeBrier'],.09)
        self.assertAlmostEqual(team['alternativeImprovement'],.07)
        self.assertFalse(team['promotionEligible'])

    def test_identity_changes_with_training_or_league(self):
        self.assertNotEqual(fingerprint('nfl','v1','a'*64),fingerprint('nfl','v1','b'*64))
        self.assertNotEqual(fingerprint('nba','v1'),fingerprint('ncaab','v1'))

    def test_planning_requires_enough_variation_and_explicit_effect(self):
        terms=[dict(tip=self.now+timedelta(days=i),brier=.1+(i%2)*.1,marketBrier=.25) for i in range(20)]
        self.assertEqual(pilot_size(terms[:5],.01)['status'],'insufficient_pilot_slate_days')
        self.assertEqual(pilot_size([dict(t,brier=.1) for t in terms],.01)['status'],'pilot_variation_not_estimable')
        smaller=pilot_size(terms,.01)
        bigger=pilot_size(terms,.02)
        self.assertGreater(smaller['estimatedSlateDays'],bigger['estimatedSlateDays'])
        self.assertTrue(smaller['planningOnly'])
        with self.assertRaises(ValueError):
            pilot_size(terms,0)
