"""Dedicated CI-only PostgreSQL test, synthetic sources and unique staging schema."""
from datetime import datetime, timezone
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
import hashlib
import json
import os
import sqlite3
import tempfile
import uuid

from backend.legacy_import import ARCHIVE, TABLES
from backend.legacy_import_pg import scoped_staging_url, run_staging
from backend.store import Store, advisory_lock_key

AT='2026-12-25T12:00:00+00:00'
SOURCES={
    'readmodel':'free-source-rebuild/isolated-readmodel.sqlite',
    'situational-nba':'situational-learning-20261225/nba-isolated.sqlite',
    'situational-nfl':'situational-learning-20261225/isolated.sqlite',
    'odds-1330':'today-epoch-1330Z/ledger.sqlite',
    'odds-1600':'today-continuation-1600Z/ledger.sqlite',
}
SAFE_TEST_ENV={'JUJU_MIGRATION_MODE':'staging','JUJU_LIVE_COLLECTION':'0','JUJU_RUNTIME_ROLE':'web'}


def source_fixture(root):
    for label,path in SOURCES.items():
        src=root/path
        src.parent.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(src) as db:
            for tab,at in TABLES[label].items():
                columns=['id TEXT PRIMARY KEY','value TEXT']
                if at:
                    columns.append(at+' TEXT')
                if tab=='raw_responses':
                    columns += ['body BLOB','sha256 TEXT','quotaHeaders TEXT']
                db.execute('CREATE TABLE '+tab+'('+','.join(columns)+')')
            if label=='readmodel':
                db.execute('INSERT INTO events VALUES(?,?)',('nba:001','synthetic identity'))
                db.execute('INSERT INTO schedule_observations VALUES(?,?,?)',('schedule-001','fixture',AT))
            elif label=='odds-1330':
                b=b'[]'
                db.execute('INSERT INTO raw_responses VALUES(?,?,?,?,?,?)',
                           ('snapshot-001','synthetic odds',AT,b,hashlib.sha256(b).hexdigest(),'[]'))
    target=root/'free-source-rebuild'/'basketball-horizon-runs'/'slot'/'nba-2026-12-25'
    target.mkdir(parents=True)
    proof={'status':'verified','sourceUrl':'https://www.nba.com/games?date=2026-12-25',
           'observedAt':AT,'sha256':'a'*64,'proof':{'noPagination':True,'calendarCount':1,'cardCount':1,
           'cards':[{'gameId':'0022600010','tip':'2026-12-25T17:00:00Z','home':'NYK','away':'SAS','status':1}]}}
    (target/'proof.json').write_text(json.dumps(proof))


class StagingGuardTests(TestCase):
    def test_external_tls_and_explicit_schema(self):
        base='postgresql://fixture@db.example.invalid/staging'
        with self.assertRaisesRegex(ValueError,'verify-full'):
            scoped_staging_url(base,'juju_staging_fixture')
        for suffix in ('?sslmode=verify-full&hostaddr=127.0.0.1','?sslmode=verify-full&options=x',
                       '?sslmode=verify-full&sslmode=disable'):
            with self.assertRaises(ValueError):
                scoped_staging_url(base+suffix,'juju_staging_fixture')
        for schema in ('public','juju_staging_;DROP TABLE','juju_staging_'):
            with self.assertRaises(ValueError):
                scoped_staging_url(base+'?sslmode=verify-full',schema)
        scoped=scoped_staging_url(base+'?sslmode=verify-full','juju_staging_fixture')
        self.assertEqual(dict(parse_qsl(urlsplit(scoped).query))['options'],'-csearch_path=juju_staging_fixture')

    def test_no_ambient_dsn_fallback_or_live_worker(self):
        with patch.dict(os.environ,{**SAFE_TEST_ENV,'DATABASE_URL':'postgresql://fixture@localhost/db'},clear=True):
            with self.assertRaises(ValueError):
                run_staging(Path('/never'), 'juju_staging_fixture', confirmed=True)
        with patch.dict(os.environ,{**SAFE_TEST_ENV,'JUJU_LIVE_COLLECTION':'1'},clear=True):
            with self.assertRaises(ValueError):
                run_staging(Path('/never'),'juju_staging_fixture',confirmed=True)


@skipUnless(os.getenv('JUJU_TEST_DATABASE_URL'), 'Dedicated PostgreSQL CI URL not configured')
class StagingPostgresTests(TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.base=os.environ['JUJU_TEST_DATABASE_URL']
        self.schema='juju_staging_'+uuid.uuid4().hex
        with psycopg.connect(self.base,autocommit=True) as c:
            c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        def cleanup():
            with psycopg.connect(self.base,autocommit=True) as c:
                c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))
        self.addCleanup(cleanup)
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        source_fixture(self.root)
        parts=urlsplit(self.base)
        q=dict(parse_qsl(parts.query))
        if parts.hostname in ('localhost','127.0.0.1','::1'):
            q.setdefault('sslmode','disable')
        self.url=urlunsplit((parts.scheme,parts.netloc,parts.path,urlencode(q),''))
        self.scoped=scoped_staging_url(self.url,self.schema)

    def import_run(self):
        with patch.dict(os.environ,{**SAFE_TEST_ENV,'JUJU_MIGRATION_DATABASE_URL':self.url},clear=True):
            return run_staging(self.root,self.schema,confirmed=True)

    def test_atomic_and_idempotent_actual_postgres(self):
        first=self.import_run()
        self.assertEqual(first['archiveInserted'],4)
        self.assertEqual(first['nativeScheduleInserted'],1)
        self.assertEqual(self.import_run(),{'duplicate':5})
        store=Store(url=self.scoped)
        self.assertEqual(store.latest('nba-official-schedule','2026-12-25')['ingestedAt'],AT)
        with store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0],5)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM usage').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM provider_control').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM provider_claims').fetchone()[0],0)
        src=self.root/SOURCES['readmodel']
        with sqlite3.connect(src) as db:
            db.execute("UPDATE events SET value='conflict'")
            db.execute('INSERT INTO events VALUES(?,?)',('new','never commit this'))
        with self.assertRaisesRegex(ValueError,'immutable archive conflict'):
            self.import_run()
        with store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0],5)

    def test_active_worker_lock_refuses_migration(self):
        import psycopg
        with psycopg.connect(self.scoped,autocommit=True) as c:
            c.execute('SELECT pg_advisory_lock(87236403)')
            try:
                with self.assertRaisesRegex(ValueError,'currently owns'):
                    self.import_run()
            finally:
                c.execute('SELECT pg_advisory_unlock(87236403)')
        # Failed guard did not initialize tables.
        with psycopg.connect(self.scoped,autocommit=True) as c:
            self.assertIsNone(c.execute("SELECT to_regclass('snapshots')").fetchone()[0])

    def test_saved_research_cycle_refuses_migration(self):
        import psycopg
        lock=advisory_lock_key('agent')
        with psycopg.connect(self.scoped,autocommit=True) as c:
            c.execute('SELECT pg_advisory_lock(%s)',(lock,))
            try:
                with self.assertRaisesRegex(ValueError,'research cycle currently owns'):
                    self.import_run()
            finally:
                c.execute('SELECT pg_advisory_unlock(%s)',(lock,))
        with psycopg.connect(self.scoped,autocommit=True) as c:
            self.assertIsNone(c.execute("SELECT to_regclass('snapshots')").fetchone()[0])
