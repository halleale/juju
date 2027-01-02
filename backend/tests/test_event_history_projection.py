"""Projection contract shared by local SQLite and disposable PostgreSQL CI."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from uuid import uuid4

from backend.clv import attach_settlement_clv, grade_clv
from backend.market_analysis import analyze_market
from backend.store import Store


NOW = datetime(2026, 12, 30, 20, tzinfo=timezone.utc)


class ProjectionCases:
    def save(self, data, at=NOW, market='spreads'):
        self.db.save('odds', f'nba:{market}', data, at)

    def test_limit_precedes_filter_and_preserves_order_duplicates_and_empty_boundaries(self):
        self.save({'quotes': [{'eventId':'a','odds':-120}]}, NOW-timedelta(hours=3))
        self.save({'quotes': None}, NOW-timedelta(hours=2))
        # Duplicate valid observations and malformed entries, including a float
        # odds value that strict downstream validators must still reject.
        wanted = [{'eventId':'a','odds':-110.0}, {'eventId':'a','odds':-110},
                  {'eventId':'a','odds':-110}]
        self.save({'quotes': [wanted[0], {'eventId':1}, None, wanted[1],
                             {'eventId':'other'}, wanted[2]]}, NOW-timedelta(hours=1))
        self.save({'quotes': [{'eventId':'other','odds':-110}]})
        full = self.db.recent('odds','nba:spreads',3)
        projected = self.db.event_odds_history('nba','a',3)
        self.assertEqual([s['snapshotId'] for s in projected], [s['snapshotId'] for s in full])
        self.assertEqual([s['ingestedAt'] for s in projected], [s['ingestedAt'] for s in full])
        self.assertEqual([s['data']['quotes'] for s in projected], [[], wanted, []])
        self.assertIs(type(projected[1]['data']['quotes'][0]['odds']), float)
        self.assertIs(type(projected[1]['data']['quotes'][1]['odds']), int)
        self.assertEqual([s['data']['quotes'] for s in self.db.event_odds_history('nba','1',3)],
                         [[], [], []])
        self.assertEqual(self.db.event_odds_history('nba',1,3), [])
        with self.db.read_scope():
            scoped = self.db.event_odds_history('nba','a',3)
            self.assertEqual(scoped, [projected[1]])
            scoped[0]['data']['quotes'][0]['odds'] = 999
            self.assertEqual(self.db.event_odds_history('nba','a',3), [projected[1]])
            self.assertEqual(self.db.event_odds_history('nba','missing',3), [])
        with self.db.read_scope():
            self.db.prefer_bulk_event_odds_history()
            with patch.object(self.db, '_recent', wraps=self.db._recent) as recent:
                self.assertEqual(self.db.event_odds_history('nba','a',3), [projected[1]])
                self.assertEqual(self.db.event_odds_history('nba','missing',3), [])
                self.assertEqual(recent.call_count, 1)
        self.assertEqual(self.db.recent('odds','nba:spreads',3), full)
        self.save({'quotes': [{'eventId':'a','odds':-100}]}, NOW+timedelta(minutes=1))
        with self.db.read_scope():
            self.assertEqual(self.db.event_odds_history('nba','a',3)[0]['data']['quotes'][0]['odds'],-100)

    def test_market_and_clv_match_original_full_history(self):
        tip = NOW+timedelta(hours=1)
        close_at = tip-timedelta(minutes=3)
        def pair(at, line, odds):
            base = {'eventId':'a','market':'Spread','home':'Home','away':'Away',
                    'bookKey':'draftkings','kickoff':tip.isoformat(),'timestampScope':'market',
                    'providerUpdatedAt':(at-timedelta(seconds=20)).isoformat(),
                    'capturedAt':at.isoformat()}
            return [{**base,'selection':'Home','line':line,'odds':odds},
                    {**base,'selection':'Away','line':-line,'odds':-110}]
        entry = pair(NOW,-3.5,-110)
        close = pair(close_at,-4,-105)
        self.save({'quotes': entry+[{**entry[0],'eventId':'other'}]}, NOW)
        self.save({'quotes': close+[{**close[0],'eventId':'other'}]}, close_at, 'close')
        self.save({'quotes': [{**entry[0],'eventId':'other'}]}, NOW+timedelta(minutes=10))
        args = dict(league='nba',event_id='a',kickoff=tip,home='Home',away='Away',cutoff=NOW)
        self.assertEqual(analyze_market(self.db.event_odds_history('nba','a'),**args),
                         analyze_market(self.db.recent('odds','nba:spreads',80),**args))
        all_quotes = self.db.recent('odds','nba:close',20) + self.db.recent('odds','nba:spreads',80)
        expected = grade_clv(all_quotes, entry[0], tip)
        self.assertEqual(expected['state'], 'near_close_saved')
        decision = {'eventId':'a','home':'Home','away':'Away','kickoff':tip.isoformat(),'offers':entry}
        settled = {'offers':[entry[0]]}
        actual = attach_settlement_clv(self.db,'nba',decision,settled,tip+timedelta(hours=2))
        self.assertEqual(actual['offers'][0]['clv'],expected)


class SQLiteProjectionTests(ProjectionCases, TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(Path(tmp.name) / 'projected.sqlite')


@skipUnless(os.getenv('JUJU_TEST_DATABASE_URL'), 'Dedicated PostgreSQL CI URL not configured')
class PostgresProjectionTests(ProjectionCases, TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        dsn = os.environ['JUJU_TEST_DATABASE_URL']
        schema = 'juju_projection_test_' + uuid4().hex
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

    def test_single_fixture_query_does_not_call_full_recent(self):
        self.save({'quotes':[{'eventId':'a','odds':-110}]})
        with patch.object(self.db,'_recent',side_effect=AssertionError('full history queried')):
            self.assertEqual(len(self.db.event_odds_history('nba','a')),1)
            with self.db.read_scope():
                with patch.object(self.db,'_postgres_event_odds_history',
                                  wraps=self.db._postgres_event_odds_history) as projected:
                    self.assertEqual(len(self.db.event_odds_history('nba','a')),1)
                    self.assertEqual(len(self.db.event_odds_history('nba','a')),1)
                    self.assertEqual(projected.call_count,1)
