from datetime import datetime, timezone
from unittest import TestCase, skipUnless
from unittest.mock import patch
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import os
import uuid

from backend.private_database import scoped_url
from backend.runtime_preflight import validate_environment
from backend.store import Store, open_store, ResearchBusy

URL = 'postgresql://server:fixture@db.example.invalid:5432/postgres?sslmode=verify-full'
BASE = {
    'JUJU_RUNTIME_ROLE': 'web', 'JUJU_AUTH_MODE': 'local', 'JUJU_COOKIE_SECURE': '1',
    'JUJU_DB_SCHEMA': 'juju_staging_v1', 'DATABASE_URL': URL,
    'JUJU_OWNER_PASSWORD': 'fixture-only', 'JUJU_AUTH_SECRET': 'x' * 32,
}


class PrivateTargetTests(TestCase):
    def test_required_verified_tls_and_schema(self):
        with patch.dict(os.environ, {}, clear=True):
            safe = scoped_url(URL, 'juju_staging_v1')
            self.assertEqual(dict(parse_qsl(urlsplit(safe).query)), {
                'sslmode': 'verify-full', 'gssencmode': 'disable', 'connect_timeout': '5'})
            for schema in ('public', '', 'juju_staging_foo;drop', 'juju_staging_'):
                with self.subTest(schema=schema), self.assertRaises(ValueError):
                    scoped_url(URL, schema)
            for unsafe in (URL.replace('verify-full', 'require'), URL.replace(':5432', ':6543'),
                           URL + '&options=-csearch_path%3Dpublic', URL + '&sslmode=disable',
                           URL + '&hostaddr=127.0.0.1', URL + '&service=other'):
                with self.assertRaises(ValueError):
                    scoped_url(unsafe, 'juju_staging_v1')
        with patch.dict(os.environ, {'PGOPTIONS': '-csearch_path=public'}, clear=True):
            with self.assertRaises(ValueError):
                scoped_url(URL, 'juju_staging_v1')

    def test_runtime_does_not_create_public_tables_or_enable_staging(self):
        for env in ({**BASE, 'JUJU_DB_SCHEMA': 'public'},
                    {**BASE, 'JUJU_DB_SCHEMA': ''},
                    {**BASE, 'JUJU_LIVE_COLLECTION': '1'},
                    {**BASE, 'JUJU_LIVE_AI_RESEARCH': '1'}):
            with patch.dict(os.environ, env, clear=True), self.assertRaises(ValueError):
                open_store()
        with patch.dict(os.environ, BASE, clear=True), patch('backend.store.Store') as factory:
            open_store()
            factory.assert_called_once_with(url=URL, private_schema='juju_staging_v1')

    def test_web_worker_role_and_secret_isolation(self):
        with patch.dict(os.environ, BASE, clear=True):
            self.assertEqual(validate_environment(), 'web')
        for extra in ({'ODDS_API_KEY': 'fixture-only'}, {'OPENAI_API_KEY': 'fixture-only'},
                      {'JUJU_SAMPLE_DATA': '1'}, {'JUJU_AUTH_MODE': 'cursor'},
                      {'JUJU_COOKIE_SECURE': '0'}, {'JUJU_RUNTIME_ROLE': 'typo'},
                      {'JUJU_RUNTIME_ROLE': 'worker'}):
            with patch.dict(os.environ, {**BASE, **extra}, clear=True), self.assertRaises(ValueError):
                validate_environment()
        worker = {k: v for k, v in BASE.items() if k not in ('JUJU_OWNER_PASSWORD', 'JUJU_AUTH_SECRET')}
        worker.update(JUJU_RUNTIME_ROLE='worker', ODDS_API_KEY='fixture-only')
        with patch.dict(os.environ, worker, clear=True):
            self.assertEqual(validate_environment(), 'worker')
        with patch.dict(os.environ, {**worker, 'JUJU_WORKER_INTERVAL': '0'}, clear=True), self.assertRaises(ValueError):
            validate_environment()

    def test_email_auth_startup_and_worker_isolation(self):
        env = {**BASE, 'JUJU_AUTH_MODE': 'supabase_otp',
               'JUJU_OWNER_PASSWORD': '', 'JUJU_SUPABASE_URL': 'https://fixture.supabase.co',
               'JUJU_SUPABASE_PUBLISHABLE_KEY': 'sb_publishable_fixture',
               'JUJU_SUPABASE_OWNER_EMAIL': 'owner@example.com',
               'JUJU_SUPABASE_OWNER_ID': 'aabbccdd-1234-5678-90ab-0123456789ab'}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(validate_environment(), 'web')
        for key in ('JUJU_SUPABASE_URL', 'JUJU_SUPABASE_PUBLISHABLE_KEY',
                    'JUJU_SUPABASE_OWNER_EMAIL', 'JUJU_SUPABASE_OWNER_ID', 'JUJU_AUTH_SECRET'):
            with patch.dict(os.environ, {**env, key: ''}, clear=True), self.assertRaises(ValueError):
                validate_environment()
        worker = {k: v for k, v in env.items() if not k.startswith('JUJU_SUPABASE_')
                  and k not in ('JUJU_AUTH_SECRET', 'JUJU_OWNER_PASSWORD')}
        worker['JUJU_RUNTIME_ROLE'] = 'worker'
        with patch.dict(os.environ, worker, clear=True):
            self.assertEqual(validate_environment(), 'worker')
        with patch.dict(os.environ, {**worker, 'JUJU_SUPABASE_OWNER_ID': env['JUJU_SUPABASE_OWNER_ID']},
                        clear=True), self.assertRaises(ValueError):
            validate_environment()


@skipUnless(os.getenv('JUJU_TEST_DATABASE_URL'), 'Dedicated PostgreSQL CI URL not configured')
class PrivateSchemaPostgresTests(TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.base = os.environ['JUJU_TEST_DATABASE_URL']
        parts = urlsplit(self.base)
        query = dict(parse_qsl(parts.query))
        if parts.hostname in ('localhost', '127.0.0.1', '::1'):
            query.setdefault('sslmode', 'disable')
        self.url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ''))
        self.schema = 'juju_staging_' + uuid.uuid4().hex
        with psycopg.connect(self.base, autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))

        def cleanup():
            with psycopg.connect(self.base, autocommit=True) as conn:
                conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))
        self.addCleanup(cleanup)

    def store(self):
        return Store(url=self.url, private_schema=self.schema, isolated_test=True)

    def test_training_dates_are_scoped_to_private_schema(self):
        from backend.training_results import _dates
        from backend.tests.test_schedule_feed import NOW
        db = self.store()
        day = '2026-12-25'
        db.save('training-finals-nba',day,dict(day=day,ok=True,games=[]),NOW)
        pending, retries, tried, successful = _dates(db,'nba',NOW)
        self.assertNotIn(day,pending)
        self.assertEqual((len(pending),retries,tried,successful),(89,[],1,1))

    def test_private_tables_rls_and_shared_worker_lock(self):
        first, second = self.store(), self.store()
        first.save('fixture', 'test', {'fixture': True}, datetime.now(timezone.utc))
        self.assertEqual(second.latest('fixture', 'test')['data'], {'fixture': True})
        with first.connect() as conn:
            self.assertEqual(conn.execute('SELECT current_schema()').fetchone()[0], self.schema)
            rows = conn.execute("""
                SELECT relname,relrowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname=%s AND c.relkind='r'
            """, (self.schema,)).fetchall()
            self.assertEqual(len(rows), 12)
            self.assertTrue(all(row[1] for row in rows))
        first.check_ready()
        with first.exclusive('private-test'):
            with self.assertRaises(ResearchBusy):
                with second.exclusive('private-test'):
                    self.fail('second session acquired lock')

    def test_read_scope_keeps_private_target_and_read_only_transaction(self):
        import psycopg
        db = self.store()
        now = datetime.now(timezone.utc)
        db.save('fixture', 'read-only', {'value': 1}, now)
        with patch('psycopg.connect', wraps=psycopg.connect) as connect:
            with db.read_scope():
                with db.connect() as conn:
                    self.assertEqual(conn.execute('SELECT current_schema()').fetchone()[0], self.schema)
                    self.assertEqual(conn.execute('SHOW transaction_read_only').fetchone()[0], 'on')
                self.assertEqual(db.latest('fixture', 'read-only')['data']['value'], 1)
                with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
                    db.save('fixture', 'read-only', {'value': 2}, now)
            self.assertEqual(connect.call_count, 1)
        db.check_ready()

    def test_release_gate_counts_only_post_cutoff_activity_and_rejects_pending(self):
        from datetime import timedelta
        from backend.release_verification import record_worker_receipt, verify_staging_release
        db = self.store()
        now = datetime.now(timezone.utc)
        since = now - timedelta(minutes=15)
        sha = 'a' * 40
        with patch.dict(os.environ, {'JUJU_RELEASE_SHA': sha}, clear=True):
            receipt = {'status': 'ok', 'mode': 'saved_replay',
                       'intervalHintSeconds': 300, 'validationStatus': 'ok'}
            record_worker_receipt(db, dict(receipt,
                startedAt=(now-timedelta(minutes=7)).isoformat(),
                finishedAt=(now-timedelta(minutes=6)).isoformat()), now-timedelta(minutes=6))
            record_worker_receipt(db, dict(receipt,
                startedAt=(now-timedelta(minutes=1)).isoformat(),
                finishedAt=now.isoformat()), now)
        with db.connect() as conn:
            conn.execute("INSERT INTO provider_claims VALUES (%s,'odds','fixture',%s,1,'complete',1)",
                         ('prior', (since-timedelta(seconds=1)).isoformat()))
        with patch.dict(os.environ, {'JUJU_RELEASE_SHA': sha}, clear=True), \
                patch('backend.release_verification.validate_environment', return_value='web'):
            with db.read_scope():
                self.assertTrue(verify_staging_release(db, sha, since, now)['passed'])
            with db.connect() as conn:
                conn.execute("INSERT INTO provider_claims VALUES (%s,'odds','fixture',%s,1,'pending',NULL)",
                             ('new', now.isoformat()))
            with db.read_scope():
                result = verify_staging_release(db, sha, since, now)
                self.assertFalse(result['passed'])
                self.assertEqual(result['paidActivity']['oddsClaimsSince'], 1)
                self.assertEqual(result['paidActivity']['pendingOddsClaims'], 1)

    def test_missing_or_publicly_granted_schema_refuses_initialization(self):
        import psycopg
        from psycopg import sql
        with self.assertRaisesRegex(ValueError, 'missing or inaccessible'):
            Store(url=self.url, private_schema=self.schema + 'x', isolated_test=True)
        with psycopg.connect(self.base, autocommit=True) as conn:
            conn.execute(sql.SQL('GRANT USAGE ON SCHEMA {} TO PUBLIC').format(sql.Identifier(self.schema)))
        with self.assertRaisesRegex(ValueError, 'public/API role'):
            self.store()
        with psycopg.connect(self.base) as conn:
            self.assertIsNone(conn.execute('SELECT to_regclass(%s)', (self.schema + '.snapshots',)).fetchone()[0])
