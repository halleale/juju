from datetime import datetime,timedelta,timezone
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient

from backend.store import Store
from backend.operational_status import worker_health,budget_health,archive_inventory


class OperationsTests(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db=Store(Path(temp.name)/'test.sqlite')
        self.now=datetime(2026,12,26,18,tzinfo=timezone.utc)

    def receipt(self, at, **kwargs):
        self.db.save('scheduler-receipt','worker',{'status':'ok','finishedAt':at.isoformat(),
                     'intervalHintSeconds':300,**kwargs},at)

    def test_heartbeat_missing_stale_future_and_validation_failures(self):
        self.assertEqual(worker_health(self.db,self.now)['state'],'not_run')
        self.receipt(self.now-timedelta(minutes=16))
        self.assertEqual(worker_health(self.db,self.now)['state'],'stale')
        self.receipt(self.now+timedelta(seconds=1))
        self.assertEqual(worker_health(self.db,self.now)['state'],'invalid_receipt')
        self.receipt(self.now,validationStatus='failed')
        self.assertFalse(worker_health(self.db,self.now)['healthy'])
        self.receipt(self.now,mode='provider_held',status='held',validationStatus='ok')
        self.assertEqual(worker_health(self.db,self.now)['state'],'running_collection_held')
        self.receipt(self.now,mode='saved_replay')
        self.assertTrue(worker_health(self.db,self.now)['collectionHeld'])

    def test_half_hour_dispatch_deadline_and_public_research_timing(self):
        from backend.operational_status import research_window
        self.receipt(self.now, mode='live', executionMode='cron', intervalHintSeconds=1800,
                     startedAt=(self.now-timedelta(minutes=5)).isoformat(), researchWindowMinutes=165)
        at = self.now+timedelta(minutes=35)
        self.assertEqual(research_window(worker_health(self.db,at)),165)
        later = at+timedelta(seconds=1)
        health = worker_health(self.db,later)
        self.assertEqual(health['state'],'stale')
        self.assertIsNone(research_window(health))
        self.receipt(later, mode='live', executionMode='cron', intervalHintSeconds=1800)
        self.assertIsNone(research_window(worker_health(self.db,later)))

    def test_budget_blocked_cron_reports_healthy_worker_not_live_collection(self):
        self.receipt(self.now, mode='live', status='budget_blocked',
                     executionMode='cron', intervalHintSeconds=1800, validationStatus='ok')
        health=worker_health(self.db,self.now)
        self.assertEqual(health['state'],'running_collection_held')
        self.assertTrue(health['healthy'])
        self.assertTrue(health['collectionHeld'])
        self.receipt(self.now, mode='live', status='budget_blocked',
                     executionMode='cron', intervalHintSeconds=1800, validationStatus='failed')
        self.assertFalse(worker_health(self.db,self.now)['healthy'])

    def test_market_status_hides_diagnostics_and_recovers_without_a_worker_restart(self):
        from backend.research_view import slate_summary
        def summary(at):
            with self.db.read_scope():
                return slate_summary(self.db, league='nba', now=at)
        self.receipt(self.now, mode='live', status='budget_blocked', validationStatus='ok',
                     error='private diagnostic', oddsQuotaDiagnostic={'claimId':'hidden'})
        held = summary(self.now)
        self.assertEqual(held['marketUpdates'], 'paused')
        self.assertNotIn('private diagnostic', str(held))
        self.assertNotIn('claimId', str(held))
        later = self.now + timedelta(minutes=5)
        self.receipt(later, mode='live')
        self.assertEqual(summary(later)['marketUpdates'], 'scheduled')
        self.assertEqual(summary(later + timedelta(hours=2))['marketUpdates'], 'unavailable')

    def test_collection_detects_two_missed_cron_receipts_before_heartbeat_expires(self):
        from backend.operational_status import collection_health
        self.receipt(self.now, mode='live', executionMode='cron', intervalHintSeconds=1800)
        for seconds, overdue in [(3900,False),(3901,True)]:
            now = self.now + timedelta(seconds=seconds)
            worker = worker_health(self.db, now)
            self.assertTrue(worker['healthy'])
            check = collection_health(self.db, now, worker)
            self.assertEqual(check['cronReceiptsOverdue'], overdue)
            self.assertEqual(check['healthy'], not overdue)
        self.receipt(now, mode='live', executionMode='cron', intervalHintSeconds=1800)
        self.assertTrue(collection_health(self.db, now, worker_health(self.db, now))['healthy'])

    def test_collection_remembers_two_due_misses_across_cached_cycles_then_recovers(self):
        from backend.operational_status import collection_health
        def cycle(minutes, check):
            at = self.now - timedelta(minutes=minutes)
            coverage = {'refreshCheck':check,'marketSnapshotStatus':'saved','marketSnapshotAt':at.isoformat()}
            self.receipt(at, mode='live', leagues={'nba':{'coverage':coverage}})
            return collection_health(self.db, at, worker_health(self.db, at))
        cycle(120, 'refreshed')
        self.assertTrue(cycle(90, 'no_current_pregame_spread')['healthy'])
        self.assertTrue(cycle(60, 'fresh_snapshot')['healthy'])
        check = cycle(30, 'no_new_scan')
        self.assertFalse(check['healthy'])
        self.assertEqual(check['leagues']['nba']['successfulRefreshAgeSeconds'], 5400)
        self.assertEqual(check['leagues']['nba']['recentChecks'], ['no_new_scan','no_current_pregame_spread'])
        self.assertTrue(cycle(20, 'refreshed')['healthy'])
        self.assertTrue(cycle(15, 'schedule_unavailable')['healthy'])
        self.assertTrue(cycle(10, 'no_upcoming_games')['healthy'])
        self.assertTrue(cycle(0, 'refresh_failed')['healthy'])

    def test_independent_collection_check_detects_holds_and_two_failed_refreshes(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import json
        from backend.check_operations import main

        def check(code):
            output = StringIO()
            with patch('backend.check_operations.open_store', return_value=self.db), \
                 patch('backend.check_operations.utcnow', return_value=self.now), redirect_stdout(output):
                self.assertEqual(main(['--collection']), code)
            return json.loads(output.getvalue())['collection']

        self.assertEqual(check(2)['status'], 'unavailable')
        self.receipt(self.now, mode='live', status='budget_blocked', validationStatus='ok')
        self.assertEqual(check(2)['status'], 'paused')
        self.db.save('odds','nba:spreads',{'quotes':[]},self.now-timedelta(minutes=40))
        coverage = {'nba':{'coverage':{'marketSnapshotStatus':'refresh_failed'}}}
        self.receipt(self.now, mode='live', leagues=coverage)
        self.assertTrue(check(0)['healthy'])
        self.receipt(self.now, mode='live', leagues=coverage)
        leagues = check(2)['leagues']
        self.assertTrue(leagues['nba']['repeatedFailure'])
        self.assertEqual(leagues['nba']['ageSeconds'], 2400)
        self.assertFalse(leagues['nfl']['repeatedFailure'])
        self.receipt(self.now, mode='live', leagues={'nba':{'coverage':{'marketSnapshotStatus':'saved'}}})
        self.assertTrue(check(0)['healthy'])

    def test_one_shot_or_unknown_cadence_is_not_a_healthy_worker(self):
        for interval, state in ((0,'one_shot'), (None,'cadence_unverified'), (10,'cadence_unverified'),
                                ('300','cadence_unverified'), (True,'cadence_unverified')):
            self.receipt(self.now, intervalHintSeconds=interval)
            health = worker_health(self.db,self.now)
            self.assertEqual(health['state'],state)
            self.assertFalse(health['healthy'])
        self.receipt(self.now, intervalHintSeconds=300)
        self.assertTrue(worker_health(self.db,self.now)['healthy'])

    def test_independent_worker_probe_does_not_stop_healthy_web(self):
        from backend.api import app
        with patch('backend.store.open_store',return_value=self.db) as open_db, patch('backend.api.utcnow',return_value=self.now):
            client=TestClient(app)
            self.assertEqual(client.get('/ready').status_code,200)
            self.assertEqual(client.get('/health/worker').status_code,503)
            self.receipt(self.now)
            self.assertEqual(client.get('/health/worker').json(),{'status':'ok'})
            open_db.assert_called_with(initialize=False)

    def test_budget_unknown_is_not_zero_cost_and_archival_is_not_training(self):
        with patch.dict('os.environ',{'ODDS_DAILY_CREDIT_LIMIT':'100','ODDS_MONTHLY_CREDIT_LIMIT':'1000'}):
            budget=budget_health(self.db,self.now)
            self.assertIsNone(budget['odds']['reconciledUsed'])
            self.assertIsNone(budget['ai']['accountedMicros'])
            self.assertEqual(budget['railwayBilling'],'not_connected')
            self.db.reserve('odds',80,100,1000,self.now)
            self.assertTrue(any(a['kind']=='odds_budget' for a in budget_health(self.db,self.now)['alerts']))
        self.db.save('legacy-audit-v1','test',{'archival':True},self.now)
        inv=archive_inventory(self.db)
        self.assertEqual(inv['archivalSnapshots'],1)
        self.assertEqual(inv['nativeOddsSnapshots'],0)
        self.assertFalse(inv['trainingReady'])

    def test_capacity_requires_one_whole_reservation_and_a_clear_ledger(self):
        from backend.check_operations import research_capacity
        from backend.ai_budget import RESERVATION
        ai = dict(ledgerState='enabled', pendingClaims=0, capMicros=RESERVATION+100, accountedMicros=100)
        self.assertEqual(research_capacity(ai)['state'], 'reservation_fits')
        low = research_capacity(dict(ai, accountedMicros=101))
        self.assertEqual(low['state'], 'insufficient_reservation')
        self.assertEqual(low['remainingMicros'], RESERVATION-1)
        self.assertEqual(research_capacity(dict(ai, pendingClaims=1))['state'], 'pending_reconciliation')
        self.assertIsNone(research_capacity(dict(ai, ledgerState='unverified'))['remainingMicros'])

    def test_schema_check_never_repairs_old_database(self):
        with self.db.connect() as c:
            c.execute('DELETE FROM schema_migrations')
        db=Store(self.db.path,initialize=False)
        with self.assertRaises(ValueError):
            db.check_ready()
        with db.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM schema_migrations').fetchone()[0],0)
