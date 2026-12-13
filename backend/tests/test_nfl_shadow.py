from unittest import TestCase
from backend.nfl_shadow import complete_pairs


class ShadowPairTests(TestCase):
    def test_reject_unpaired_and_unreasonably_priced_quotes(self):
        home=dict(bookKey='draftkings',selection='Home',line=-3,odds=-110)
        away=dict(bookKey='draftkings',selection='Away',line=3,odds=-110)
        self.assertEqual(set(complete_pairs([home,away])),{'draftkings'})
        for other in ({**away,'bookKey':'fanduel'},{**away,'line':3.5},{**away,'odds':-500}):
            self.assertFalse(complete_pairs([home,other]))
