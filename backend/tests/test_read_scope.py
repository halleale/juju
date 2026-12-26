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

# Disposable CI schema only, not the managed staging database.
import os
from unittest import skipUnless
from uuid import uuid4
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

@skipUnless(os.getenv('JUJU_TEST_DATABASE_URL'), 'Dedicated PostgreSQL CI URL not configured')
class PostgresReadScopeTests(TestCase):
    def test_scoped_snapshot_read_only_and_fresh(self):
        import psycopg
        from psycopg import sql
        dsn = os.environ['JUJU_TEST_DATABASE_URL']
        schema = 'juju_read_test_' + uuid4().hex
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        def cleanup():
            with psycopg.connect(dsn, autocommit=True) as conn:
                conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
        self.addCleanup(cleanup)
        uri = urlsplit(dsn)
        params = dict(parse_qsl(uri.query))
        params['options'] = '-csearch_path=' + schema
        scoped = urlunsplit((uri.scheme, uri.netloc, uri.path, urlencode(params), ''))
        db = Store(url=scoped)
        now = datetime(2026, 12, 26, 15, tzinfo=timezone.utc)
        db.save('fixture', 'now', {'value': 1}, now)
        with patch('psycopg.connect', wraps=psycopg.connect) as connect:
            with db.read_scope():
                with db.connect() as conn:
                    self.assertEqual(conn.execute('SHOW transaction_read_only').fetchone()[0], 'on')
                self.assertEqual(db.latest('fixture')['data']['value'], 1)
                self.assertFalse(slate(db, now=now)['recommendationsEnabled'])
                with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
                    db.save('fixture', 'now', {'value': 2}, now)
            self.assertEqual(connect.call_count, 1)
        db.save('fixture', 'now', {'value': 2}, now)
        with db.read_scope():
            self.assertEqual(db.latest('fixture')['data']['value'], 2)
