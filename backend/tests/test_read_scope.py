from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from datetime import datetime, timezone
import sqlite3

from backend.store import Store
from backend.research_view import slate

class ReadScopeTests(TestCase):
    def test_one_connection_and_fresh_request_local_cache(self):
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp) / 'saved.sqlite')
            now = datetime(2026, 12, 26, 15, tzinfo=timezone.utc)
            db.save('fixture', 'now', {'value': 1}, now)
            with patch('sqlite3.connect', wraps=sqlite3.connect) as connect:
                with db.read_scope():
                    self.assertEqual(db.latest('fixture')['data']['value'], 1)
                    first = db.latest('fixture')
                    first['data']['value'] = 99
                    self.assertEqual(db.latest('fixture')['data']['value'], 1)
                    with patch('backend.legacy_schedule._read_records', wraps=__import__('backend.legacy_schedule', fromlist=['_read_records'])._read_records) as read_records:
                        result = slate(db, now=now)
                    self.assertEqual(read_records.call_count, 1)
                    self.assertEqual(set(result['leagues']), {'nfl', 'nba', 'ncaab'})
                    self.assertFalse(result['recommendationsEnabled'])
                    with self.assertRaises(sqlite3.OperationalError):
                        db.save('fixture', 'now', {'value': 2}, now)
                self.assertEqual(connect.call_count, 1)
            db.save('fixture', 'now', {'value': 2}, now)
            with db.read_scope():
                self.assertEqual(db.latest('fixture')['data']['value'], 2)
