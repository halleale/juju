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

    def test_schema_check_never_repairs_old_database(self):
        with self.db.connect() as c:
            c.execute('DELETE FROM schema_migrations')
        db=Store(self.db.path,initialize=False)
        with self.assertRaises(ValueError):
            db.check_ready()
        with db.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM schema_migrations').fetchone()[0],0)
