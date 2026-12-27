from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from backend.check_operations import main
from backend.release_verification import release_revision, record_worker_receipt, verify_staging_release
from backend.store import Store

SHA = 'a' * 40
ANOTHER_SHA = 'b' * 40
NOW = datetime(2026, 12, 26, 20, tzinfo=timezone.utc)
SINCE = NOW - timedelta(minutes=15)
NO_ACTIVITY = dict(oddsClaimsSince=0, aiClaimsSince=0, positiveUsageRowsSince=0,
                   pendingOddsClaims=0, pendingAIClaims=0)


class ReleaseGateTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(Path(temp.name) / 'test.sqlite')
        # Simulate the hosted target for pure gate checks. Dedicated PG
        # integration tests below verify actual SQL and read-only behavior.
        self.hosted = Mock(wraps=self.db)
        self.hosted.backend = 'postgres'
        self.hosted.private_schema = 'juju_staging_test'
        self.environment = {'RAILWAY_GIT_COMMIT_SHA': SHA, 'JUJU_LIVE_COLLECTION': '0',
                            'JUJU_LIVE_AI_RESEARCH': '0'}

    def receipt(self, *, previous=True, **overrides):
        data = dict(status='ok', startedAt=(NOW-timedelta(minutes=2)).isoformat(),
                    finishedAt=(NOW-timedelta(minutes=1)).isoformat(),
                    mode='saved_replay', intervalHintSeconds=300, validationStatus='ok')
        with patch.dict(os.environ, self.environment, clear=True):
            if previous:
                record_worker_receipt(self.db, dict(data, startedAt=(NOW-timedelta(minutes=8)).isoformat(),
                    finishedAt=(NOW-timedelta(minutes=7)).isoformat()), NOW-timedelta(minutes=7))
            data.update(releaseSha=SHA, liveCollection=False, liveAIResearch=False)
            data.update(overrides)
            self.db.save('scheduler-receipt', 'worker', data, NOW)

    def gate(self, activity=None, env=None):
        with patch.dict(os.environ, self.environment if env is None else env, clear=True), \
             patch('backend.release_verification.validate_environment', return_value='web'), \
             patch('backend.release_verification._paid_activity', return_value=activity or NO_ACTIVITY):
            return verify_staging_release(self.hosted, SHA, SINCE, NOW)

    def test_release_identity_validates_both_sources(self):
        for env, expected in [
            ({}, None), ({'RAILWAY_GIT_COMMIT_SHA': 'main'}, None),
            ({'JUJU_RELEASE_SHA': SHA}, SHA), ({'RAILWAY_GIT_COMMIT_SHA': SHA.upper()}, SHA),
            ({'RAILWAY_GIT_COMMIT_SHA': SHA, 'JUJU_RELEASE_SHA': ANOTHER_SHA}, None),
            ({'RAILWAY_GIT_COMMIT_SHA': SHA, 'JUJU_RELEASE_SHA': 'invalid'}, None),
        ]:
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                self.assertEqual(release_revision(), expected)

    def test_good_release_and_each_worker_blocker(self):
        self.receipt()
        self.assertTrue(self.gate()['passed'])
        for override, check in [
            ({'releaseSha': ANOTHER_SHA}, 'workerRevisionMatches'),
            ({'releaseSha': None}, 'workerRevisionMatches'),
            ({'startedAt': (SINCE-timedelta(seconds=1)).isoformat()}, 'workerCompletedAfterRollout'),
            ({'finishedAt': (NOW-timedelta(minutes=16)).isoformat()}, 'workerHealthy'),
            ({'validationStatus': None}, 'workerValidationPassed'),
            ({'validationStatus': 'failed'}, 'workerValidationPassed'),
            ({'mode': 'live'}, 'workerSavedReplay'),
            ({'liveAIResearch': True}, 'workerPaidFlagsDisabled'),
            ({'liveCollection': None}, 'workerPaidFlagsDisabled'),
            ({'intervalHintSeconds': 0}, 'workerRecurringAfterRollout'),
            ({'intervalHintSeconds': 600}, 'workerRecurringAfterRollout'),
        ]:
            with self.subTest(check=check, override=override):
                self.receipt(**override)
                result = self.gate()
                self.assertFalse(result['passed'])
                self.assertFalse(result['checks'][check])

    def test_two_receipts_must_demonstrate_a_real_recurring_gap(self):
        self.receipt(previous=False)
        self.assertFalse(self.gate()['checks']['workerRecurringAfterRollout'])
        self.receipt(previous=False)
        self.assertFalse(self.gate()['checks']['workerRecurringAfterRollout'])
        self.receipt()
        self.assertTrue(self.gate()['passed'])

    def test_web_mismatch_no_worker_and_paid_activity_block_release(self):
        self.assertFalse(self.gate()['checks']['workerHealthy'])
        self.receipt()
        self.assertFalse(self.gate(env={'RAILWAY_GIT_COMMIT_SHA': ANOTHER_SHA})['checks']['webRevisionMatches'])
        for key in NO_ACTIVITY:
            with self.subTest(key=key):
                self.assertFalse(self.gate(activity={**NO_ACTIVITY, key:1})['passed'])

    def test_only_staging_web_can_certify_release(self):
        self.receipt()
        self.hosted.private_schema = 'juju_prod_test'
        with self.assertRaises(ValueError):
            self.gate()

    def test_probe_uses_read_scope_without_expensive_inventory(self):
        self.receipt()
        output = StringIO()
        with patch('backend.check_operations.open_store', return_value=self.db) as factory, \
             patch('backend.check_operations.utcnow', return_value=NOW), \
             patch('backend.check_operations.budget_health', side_effect=AssertionError), \
             patch('backend.check_operations.pregame_alerts', side_effect=AssertionError), \
             redirect_stdout(output):
            self.assertEqual(main(['--probe']), 0)
        factory.assert_called_once_with(None, initialize=False)
        self.assertTrue(json.loads(output.getvalue())['worker']['healthy'])

    def test_unavailable_configuration_is_redacted(self):
        output = StringIO()
        with patch('backend.check_operations.open_store', side_effect=RuntimeError('internal value')), \
             redirect_stdout(output):
            self.assertEqual(main(['--probe']), 1)
        self.assertNotIn('internal value', output.getvalue())

    def test_odds_pilot_requires_two_scheduled_cycles_and_no_new_ai(self):
        since = NOW - timedelta(hours=1)
        row = dict(status='ok',mode='live',intervalHintSeconds=1800,validationStatus='ok',
                   executionMode='cron',releaseSha=SHA,liveCollection=True,liveAIResearch=False,
                   stagingOddsPilot=True,budget={'dailyLimit':240,'monthlyLimit':19000})
        for offset in (31,1):
            started = NOW-timedelta(minutes=offset)
            finished = started+timedelta(seconds=5)
            self.db.save('scheduler-receipt','worker',dict(row,startedAt=started.isoformat(),
                         finishedAt=finished.isoformat()),finished)
        with patch.dict(os.environ,self.environment,clear=True), \
                patch('backend.release_verification.validate_environment',return_value='web'), \
                patch('backend.release_verification._paid_activity',return_value={**NO_ACTIVITY,'oddsClaimsSince':2,'pendingAIClaims':1}) as activity:
            self.assertTrue(verify_staging_release(self.hosted,SHA,since,NOW,odds_pilot=True)['passed'])
            self.assertFalse(verify_staging_release(self.hosted,SHA,since,NOW)['passed'])
            activity.return_value = {**NO_ACTIVITY,'aiClaimsSince':1}
            self.assertFalse(verify_staging_release(self.hosted,SHA,since,NOW,odds_pilot=True)['passed'])
