import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from backend.store import Store, utcnow


class ReevaluationReads(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Store(Path(folder.name) / 'games.sqlite')
        self.now = utcnow()

    def save(self, event, version, league='nba'):
        self.db.save('agent-reeval', league, {'eventId': event, 'version': version}, self.now)

    def test_old_match_and_league_isolation(self):
        self.save('a', 1)
        self.save('a', 2)
        self.save('a', 3, 'ncaab')
        with self.db.connect() as conn:
            conn.executemany('INSERT INTO snapshots(provider,target,at,body) VALUES(?,?,?,?)',
                             [('agent-reeval', 'nba', self.now.isoformat(), '{"eventId":"b"}')] * 257)
        self.assertEqual(self.db.latest_reevaluation('nba', 'a')['version'], 2)
        self.assertIsNone(self.db.latest_reevaluation('nfl', 'a'))

    def test_batch_hits_misses_and_cache_lifetime(self):
        self.save('a', 1)
        self.save('a', 2)
        self.save("b'", 3)
        with self.db.read_scope(), patch.object(self.db, '_reevaluations',
                                               wraps=self.db._reevaluations) as fetch:
            self.db.prefetch_reevaluations('nba', ['a', "b'", 'missing', 'a'])
            self.db.latest_reevaluation('nba', 'a')['version'] = 0
            self.assertEqual(self.db.latest_reevaluation('nba', 'a')['version'], 2)
            self.assertEqual(self.db.latest_reevaluation('nba', "b'")['version'], 3)
            self.assertIsNone(self.db.latest_reevaluation('nba', 'missing'))
            fetch.assert_called_once()
        self.save('missing', 4)
        self.assertEqual(self.db.latest_reevaluation('nba', 'missing')['version'], 4)

    def test_bounded_batch(self):
        with self.db.read_scope(), patch.object(self.db, '_reevaluations',
                                               wraps=self.db._reevaluations) as fetch:
            self.db.prefetch_reevaluations('nba', map(str, range(201)))
            self.assertEqual(fetch.call_count, 2)

    def test_worker_batches_reads_then_allows_writes(self):
        from backend.reeval import monitor

        for version in (1, 2):
            self.db.save('agent-decision', 'nba', {
                'league': 'nba', 'eventId': 'game', 'version': version,
                'savedAt': self.now.isoformat(),
                'kickoff': (self.now + timedelta(hours=1)).isoformat()
            }, self.now)
        self.db.save('odds', 'nba:spreads', {'quotes': []}, self.now)

        def check(db, row, quotes, now, persist):
            self.assertEqual(row['version'], 1)
            self.assertEqual(len(quotes), 1)
            db.save('worker-test', 'write', {}, now)
            return ['checked']

        with patch('backend.reeval._line_moves', side_effect=check), \
                patch('backend.reeval._injury_flips', return_value=[]), \
                patch('backend.reeval._windows', return_value=[]), \
                patch('backend.store.sqlite3.connect', wraps=sqlite3.connect) as connect, \
                patch.object(self.db, '_recent', wraps=self.db._recent) as reads:
            self.assertEqual(monitor(self.db, self.now), ['checked'])
            self.assertEqual(connect.call_count, 2)
            self.assertEqual(reads.call_count, 4)
