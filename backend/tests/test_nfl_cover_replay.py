import unittest
from datetime import date, timedelta

from backend.nfl_cover_replay import evaluate, prepare


class CoverReplayTests(unittest.TestCase):
    @staticmethod
    def fake_season():
        start = date(2024, 9, 1)
        games, stats = [], {}
        for i in range(12):
            game = str(i)
            games.append(dict(game_id=game, game_type='REG', season='2024',
                              gameday=str(start + timedelta(days=i * 7)), home_team='A',
                              away_team='B', spread_line='3.5', home_spread_odds='-110',
                              away_spread_odds='-110', home_score='24', away_score='20'))
            stats[game] = {'A': ('B', .22), 'B': ('A', -.08)}
        return games, stats

    def test_future_and_same_game_stats_cannot_change_earlier_ratings(self):
        games, stats = self.fake_season()
        baseline = list(prepare(games, stats))
        self.assertEqual(len(baseline), 4)
        self.assertGreater(baseline[0][2][0], 0)
        stats['8'] = {'A': ('B', -2), 'B': ('A', 2)}
        changed = list(prepare(reversed(games), stats))
        self.assertEqual(baseline[0], changed[0])
        self.assertNotEqual(baseline[1][2][0], changed[1][2][0])

    def test_integer_line_not_treated_as_binary_result(self):
        games, stats = self.fake_season()
        games[-1]['spread_line'] = '4'
        self.assertEqual(len(list(prepare(games, stats))), 3)

    def test_no_publish_path_when_holdout_is_missing(self):
        result = evaluate([])
        self.assertFalse(result['publishPicks'])
        self.assertEqual(result['status'], 'insufficient_data')


if __name__ == '__main__':
    unittest.main()
