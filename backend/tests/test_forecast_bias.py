from unittest import TestCase
from backend.forecast_bias import summarize
from backend.providers import timestamp


class BiasAuditTests(TestCase):
    def setUp(self):
        self.start = timestamp('2026-12-31T09:00:00Z')
        self.row = dict(league='ncaab',modelFingerprint='a'*64,decision='test_lean',
                        forecastAvailable=True,settlement='loss',kickoff='2026-12-31T12:00:00Z',
                        exactOffer=dict(line=3.5,capturedAt='2026-12-31T10:55:00Z'),
                        modelCoverGivenNoPush=.6,marketCoverGivenNoPush=.5)

    def test_paired_scores_and_signs(self):
        rows = [self.row,dict(self.row,decision='test_pass',settlement='cover',
                            exactOffer=dict(self.row['exactOffer'],line=-2.5))]
        report = summarize(rows,self.start)
        self.assertFalse(report['recommendationsEnabled'])
        all_rows,lean,passed = report['groups']
        self.assertEqual(all_rows['games'],2)
        self.assertEqual(all_rows['underdogAboveEven'],1)
        self.assertEqual(all_rows['selectedUnderdogs'],1)
        self.assertEqual(lean['underdogCovers'],0)
        self.assertEqual(passed['covers'],1)
        self.assertAlmostEqual(lean['scores']['quarterModel']['brier'],.525**2)
        self.assertAlmostEqual(lean['scores']['halfModel']['brier'],.55**2)
        self.assertAlmostEqual(lean['marketBrier'],.25)
        self.assertIsNone(lean['scores']['current']['brierImprovement95'])

    def test_dates_versions_and_eligibility(self):
        def changed(**kwargs):
            return dict(self.row,exactOffer=dict(self.row['exactOffer'],**kwargs))
        rows = [self.row,changed(capturedAt=self.start.isoformat()),dict(self.row,modelFingerprint='b'*64),
                changed(line=3),changed(capturedAt=self.row['kickoff']),dict(self.row,settlement='push'),
                dict(self.row,forecastAvailable=False),dict(self.row,league='nfl'),dict(self.row,league='unsupported')]
        groups = [g for g in summarize(rows,self.start)['groups'] if g['decision']=='all']
        self.assertEqual(len(groups),4)
        self.assertEqual(sum(g['league']=='nfl' for g in groups),1)
        self.assertEqual(sum(g['games'] for g in groups),4)
        self.assertEqual(sum(g['period']=='exploratory' for g in groups),1)
