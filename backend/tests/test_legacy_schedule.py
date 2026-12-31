from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import unittest
from backend.legacy_schedule import _digest, _schedule_rows

NOW=datetime(2026,12,25,20,tzinfo=timezone.utc)

def fixtures(league='nba', count=1, excluded=0, age=1):
    r=defaultdict(list)
    at=(NOW-timedelta(hours=age)).isoformat()
    e={'eventId':league+':game','league':league,'sourceId':'game','home':'Home','away':'Away',
       'kickoff':(NOW+timedelta(hours=2)).isoformat()}
    src={'id':'official','url':'https://example.com/schedule'}
    slate={'league':league,'slateDate':'2026-12-25','observedAt':at,'source':src,
           'status':'complete','scheduledGames':count,'excludedGames':excluded}
    r['readmodel','events'].append({'event_id':e['eventId'],'identity':json.dumps(e)})
    r['readmodel','schedule_observations'].append({'event_id':e['eventId'],'observed_at':at,
         'source':json.dumps(src),'digest':_digest({'event':e,'observedAt':at,'source':src})})
    r['readmodel','slate_observations'].append({'league':league,'slate_date':'2026-12-25',
        'observed_at':at,'receipt':json.dumps(slate),
        'digest':_digest({'slate':slate,'fixtures':[e],'excluded':[]})})
    return r,e

class LegacyScheduleTests(unittest.TestCase):
    def test_all_leagues_no_market_or_forecast(self):
        for league in ('nfl','nba','ncaab'):
            r,e=fixtures(league)
            row,=_schedule_rows(r,league,NOW,[])
            self.assertEqual(row['eventId'],e['eventId'])
            self.assertTrue(row['scheduleOnly'])
            self.assertFalse(row['publishPicks'])
            self.assertIsNone(row['pick'])
            self.assertEqual(row['offers'],[])
    def test_expired_incomplete_or_bad_digest_never_used(self):
        for opts in ({'age':12},{'count':2},{'excluded':1},{'age':-1}):
            r,e=fixtures(**opts)
            self.assertEqual(_schedule_rows(r,'nba',NOW,[]),[])
        r,e=fixtures();r['readmodel','schedule_observations'][0]['digest']='bad'
        self.assertEqual(_schedule_rows(r,'nba',NOW,[]),[])
    def test_latest_incomplete_no_fallback(self):
        r,e=fixtures()
        old=r['readmodel','slate_observations'][0]
        later={**old,'observed_at':(NOW-timedelta(minutes=10)).isoformat()}
        slate=json.loads(later['receipt']);slate['status']='unavailable';slate['observedAt']=later['observed_at']
        later['receipt']=json.dumps(slate)
        r['readmodel','slate_observations'].append(later)
        self.assertEqual(_schedule_rows(r,'nba',NOW,[]),[])
    def test_native_dedupe_requires_exact_verified_id(self):
        r,e=fixtures()
        r['odds-1330','identity'].append({'league':'nba','fixture':'game','provider':'book-id',
             'home':e['home'],'away':e['away'],'kickoff':e['kickoff']})
        native={**e,'eventId':'book-id'}
        self.assertEqual(_schedule_rows(r,'nba',NOW,[native]),[])
        native['kickoff']=(NOW+timedelta(hours=2,minutes=1)).isoformat()
        row,=_schedule_rows(r,'nba',NOW,[native])
        self.assertEqual(row['eventId'],e['eventId'])
        self.assertEqual(row['offers'],[])
        native={**e,'eventId':'unverified-other-id'}
        row,=_schedule_rows(r,'nba',NOW,[native])
        self.assertEqual(row['eventId'],e['eventId'])


# Exercise the actual read path, not only _schedule_rows with in-memory fixtures.
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from unittest import skipUnless
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from uuid import uuid4
import os
import sqlite3

from backend.legacy_import import ARCHIVE
from backend.legacy_schedule import upcoming_schedule
from backend.research_view import slate
from backend.store import Store


def save_archive(db, records):
    for (source, table), rows in records.items():
        for i, record in enumerate(rows):
            # Snapshot ingestion is intentionally unrelated to freshness.
            db.save(ARCHIVE, f'{source}:{table}:{i}',
                    {'source': source, 'table': table, 'record': record}, NOW)


class LegacyArchiveReadCases:
    def test_expired_archive_is_not_downloaded(self):
        r, _ = fixtures(age=12)
        # Large archive of expired migrated records. The oversized revision
        # data must never be decoded or fetched when the slate is stale.
        r['readmodel','revisions'] = [{'revision': i, 'metadata': 'x' * 500}
                                      for i in range(2180)]
        save_archive(self.db, r)
        from backend import legacy_schedule
        with patch.object(legacy_schedule, '_possibly_fresh_slate',
                          wraps=legacy_schedule._possibly_fresh_slate) as preflight:
            with patch.dict(os.environ, {'JUJU_SAMPLE_DATA': '0'}), self.db.read_scope():
                payload = slate(self.db, now=NOW)
            self.assertEqual(preflight.call_count, 1)
            self.assertEqual(len(preflight.call_args.args[0]), 1)
        self.assertEqual(payload['leagues']['nba']['games'], [])
        with self.db.connect() as conn:
            self.assertEqual(conn.execute(self.db._sql(
                'SELECT COUNT(*) FROM snapshots WHERE provider=?'), (ARCHIVE,)).fetchone()[0],
                2183)

    def test_fresh_archive_matches_existing_selection_and_dedupe(self):
        r, e = fixtures()
        r['odds-1330','identity'].append({'league':'nba','fixture':'game',
             'provider':'book-id','home':e['home'],'away':e['away'],'kickoff':e['kickoff']})
        save_archive(self.db, r)
        for native in ([], [{**e, 'eventId':'book-id'}]):
            self.assertEqual(upcoming_schedule(self.db, 'nba', NOW, native),
                             _schedule_rows(r, 'nba', NOW, native))
        # Freshness is determined at question time, not a persisted cache.
        with self.db.read_scope():
            self.assertEqual(len(upcoming_schedule(self.db, 'nba', NOW)), 1)
            self.assertEqual(upcoming_schedule(self.db, 'nba', NOW + timedelta(hours=12)), [])

    def test_fresh_latest_partial_does_not_reuse_older_complete_slate(self):
        r, _ = fixtures()
        old = r['readmodel','slate_observations'][0]
        later = {**old, 'observed_at': (NOW-timedelta(minutes=1)).isoformat()}
        later['receipt'] = json.dumps({'status':'unavailable'})
        r['readmodel','slate_observations'].append(later)
        save_archive(self.db, r)
        self.assertEqual(upcoming_schedule(self.db, 'nba', NOW), [])

    def test_future_or_invalid_observation_does_not_create_fixture(self):
        r, _ = fixtures(age=-1)
        old = dict(r['readmodel','slate_observations'][0], observed_at='invalid')
        r['readmodel','slate_observations'].append(old)
        save_archive(self.db, r)
        self.assertEqual(upcoming_schedule(self.db, 'nba', NOW), [])

    def test_malformed_fresh_digest_never_creates_fixture(self):
        r, _ = fixtures()
        r['readmodel','schedule_observations'][0]['digest'] = 'bad'
        save_archive(self.db, r)
        self.assertEqual(upcoming_schedule(self.db, 'nba', NOW), [])


class SQLiteArchiveReadTests(LegacyArchiveReadCases, unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(Path(tmp.name) / 'archive.sqlite')

    def test_expired_archive_executes_only_the_small_probe(self):
        r, _ = fixtures(age=13)
        save_archive(self.db, r)
        statements = []
        real_connect = sqlite3.connect

        def connect(*args, **kwargs):
            conn = real_connect(*args, **kwargs)
            conn.set_trace_callback(statements.append)
            return conn

        with patch('sqlite3.connect', side_effect=connect):
            with self.db.read_scope():
                for league in ('nfl', 'nba', 'ncaab'):
                    self.assertEqual(upcoming_schedule(self.db, league, NOW), [])
        archive_reads = [query for query in statements if query.startswith('SELECT')
                         and ARCHIVE in query]
        self.assertEqual(len(archive_reads), 1)
        self.assertIn("readmodel:slate!_observations:%", archive_reads[0])
        self.assertNotIn('odds-1330:identity:', archive_reads[0])


@skipUnless(os.getenv('JUJU_TEST_DATABASE_URL'), 'Dedicated PostgreSQL CI URL not configured')
class PostgresArchiveReadTests(LegacyArchiveReadCases, unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        dsn = os.environ['JUJU_TEST_DATABASE_URL']
        schema = 'juju_archive_read_test_' + uuid4().hex
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        def cleanup():
            with psycopg.connect(dsn, autocommit=True) as conn:
                conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
        self.addCleanup(cleanup)
        uri = urlsplit(dsn)
        params = dict(parse_qsl(uri.query))
        params['options'] = '-csearch_path=' + schema
        self.db = Store(url=urlunsplit((uri.scheme, uri.netloc, uri.path, urlencode(params), '')))
