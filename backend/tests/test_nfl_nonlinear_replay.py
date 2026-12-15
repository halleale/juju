from unittest import TestCase
from unittest.mock import patch

from backend.nfl_nonlinear_replay import evaluate


class NonlinearReplayTests(TestCase):
    def test_only_past_seasons_train_and_every_candidate_faces_same_offers(self):
        histories=[]
        class Model:
            def predict_proba(self, features):
                return [[.45,.55] for _ in features]
        def fit(xs, ys):
            histories.append((list(xs),list(ys)))
            return Model()
        rows=[(2021,.50,(.1,.1),0),(2022,.52,(.2,.2),1),(2023,.51,(.3,.3),0)]
        with patch('backend.nfl_nonlinear_replay.MIN_TRAIN',1):
            result=evaluate(rows,fit)
        self.assertEqual([v[1] for v in histories],[[0],[0,1]])
        self.assertEqual({v['games'] for v in result['pooled'].values()},{2})
        self.assertFalse(result['publishPicks'])
        self.assertGreater(result['pooled']['market75Boost25']['brier'],0)

    def test_no_evaluation_if_there_is_no_training_history(self):
        result=evaluate([(2022,.5,(0,0),1)],lambda *args: self.fail('Trained without prior data'))
        self.assertEqual(result['status'],'insufficient_data')
        self.assertFalse(result['publishPicks'])
