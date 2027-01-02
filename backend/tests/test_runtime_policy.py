from unittest import TestCase
from unittest.mock import patch
import os

from backend.runtime_policy import validate_acquisition_policy
from backend.collection_control import live_worker
from backend.store import open_store

PILOT = {
    'JUJU_RUNTIME_ROLE':'worker', 'JUJU_DB_SCHEMA':'juju_staging_test',
    'JUJU_STAGING_ODDS_PILOT':'1', 'JUJU_LIVE_COLLECTION':'1', 'JUJU_LIVE_AI_RESEARCH':'0',
    'JUJU_WORKER_EXECUTION':'cron', 'JUJU_WORKER_INTERVAL':'1800',
    'ODDS_DAILY_CREDIT_LIMIT':'240', 'ODDS_MONTHLY_CREDIT_LIMIT':'19000',
    'DATABASE_URL':'postgresql://fixture@db.example.invalid/db?sslmode=verify-full',
}


class RuntimePolicyTests(TestCase):
    def test_explicit_pilot_preserves_only_existing_odds_budget(self):
        with patch.dict(os.environ, PILOT, clear=True), patch('backend.store.Store') as factory:
            self.assertTrue(validate_acquisition_policy('worker','juju_staging_test'))
            self.assertTrue(live_worker())
            open_store()
            factory.assert_called_once_with(url=PILOT['DATABASE_URL'], private_schema='juju_staging_test')

    def test_every_unsafe_pilot_variant_fails_closed_before_db_open(self):
        for key, value in [('JUJU_STAGING_ODDS_PILOT','0'), ('JUJU_STAGING_ODDS_PILOT','yes'),
                           ('JUJU_LIVE_AI_RESEARCH','1'), ('JUJU_WORKER_EXECUTION','continuous'),
                           ('JUJU_WORKER_INTERVAL','300'), ('ODDS_DAILY_CREDIT_LIMIT','241'),
                           ('ODDS_MONTHLY_CREDIT_LIMIT','19001'), ('ODDS_DAILY_CREDIT_LIMIT',''),
                           ('JUJU_RUNTIME_ROLE','web')]:
            with self.subTest(key=key), patch.dict(os.environ,{**PILOT,key:value},clear=True), \
                    patch('backend.store.Store') as factory:
                self.assertFalse(live_worker())
                with self.assertRaises(ValueError):
                    open_store()
                factory.assert_not_called()

    def test_staging_default_holds_and_pilot_not_valid_in_production(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertFalse(validate_acquisition_policy('worker','juju_staging_test'))
        with patch.dict(os.environ,PILOT,clear=True), self.assertRaises(ValueError):
            validate_acquisition_policy('worker','juju_prod_test')

    def test_research_requires_both_worker_flags_and_all_odds_bounds(self):
        cfg = {**PILOT, 'JUJU_STAGING_RESEARCH_PILOT':'1', 'JUJU_LIVE_AI_RESEARCH':'1'}
        with patch.dict(os.environ, cfg, clear=True):
            self.assertTrue(live_worker())
            with self.assertRaises(ValueError):
                validate_acquisition_policy('web', 'juju_staging_test')
        for key, value in [('JUJU_STAGING_ODDS_PILOT','0'), ('JUJU_LIVE_AI_RESEARCH','0'),
                           ('JUJU_WORKER_INTERVAL','300'), ('ODDS_DAILY_CREDIT_LIMIT','241'),
                           ('JUJU_DB_SCHEMA','juju_prod_test'), ('JUJU_STAGING_RESEARCH_PILOT','yes')]:
            with patch.dict(os.environ, {**cfg, key:value}, clear=True):
                self.assertFalse(live_worker())
