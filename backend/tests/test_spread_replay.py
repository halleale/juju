import unittest
from datetime import date, timedelta

from backend.spread_replay import evaluate, forecast, samples


def matchup(day, result, spread='3.5'):
    return {'season': '2024', 'game_type': 'REG', 'gameday': day.isoformat(),
            'game_id': day.isoformat(), 'home_team': 'H', 'away_team': 'A',
            'home_score': str(20 + result), 'away_score': '20', 'spread_line': spread,
            'home_spread_odds': '-120', 'away_spread_odds': '+100'}


class SpreadReplayTest(unittest.TestCase):
    def setUp(self):
        self.day = date(2024, 9, 1)
        self.history = [matchup(self.day + timedelta(days=i*7), 7) for i in range(4)]

    def test_exact_cover_and_no_feature_leak(self):
        day = self.day + timedelta(days=28)
        near = matchup(day - timedelta(days=1), -14)
        closer = matchup(day, 3)
        cover = {**closer, 'home_score': '24'}
        no = list(samples(self.history + [near, closer]))[-1]
        yes = list(samples([cover, near, *self.history]))[-1]
        self.assertEqual(no[:-1], yes[:-1])
        self.assertEqual(no[2], (1.0, 0))
        self.assertEqual((no[-1], yes[-1]), (0, 1))
        self.assertAlmostEqual(yes[1], (120/220)/((120/220)+.5))

    def test_whole_lines_and_duplicates_are_not_evaluated(self):
        day = self.day + timedelta(days=28)
        self.assertFalse(list(samples(self.history + [matchup(day, 3, '3')])))
        with self.assertRaises(ValueError):
            list(samples(self.history + self.history))

    def test_no_live_promotion(self):
        self.assertAlmostEqual(forecast(.52, (.1, .1), (0, 0)), .52)
        result = evaluate([(2020, .53, (0, 0), 1)]*500 + [(2024, .53, (0, 0), 0)]*300)
        self.assertFalse(result['liveRecommendationsEnabled'])
        self.assertFalse(result['challengerLowerOnBoth'])
        self.assertEqual(evaluate([])['status'], 'insufficient_data')
