from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
import os

from backend.store import BudgetExceeded, ResearchBusy, Store, is_postgres_url


class StoreBackendTests(TestCase):
    def test_sqlite_snapshots_are_append_only(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(Path(temp.name) / 'test.sqlite')
        now = datetime(2026, 12, 10, 18, tzinfo=timezone.utc)
        store.save('odds', 'nfl:spreads', {'quotes': [1]}, now)
        store.save('odds', 'nfl:spreads', {'quotes': [2]}, now)
        recent = store.recent('odds', 'nfl:spreads')
        self.assertEqual([row['data']['quotes'] for row in recent], [[2], [1]])
        self.assertEqual(store.latest('odds', 'nfl:spreads')['data']['quotes'], [2])

    def test_budget_reservation_is_atomic(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(Path(temp.name) / 'budget.sqlite')
        now = datetime(2026, 12, 10, 18, tzinfo=timezone.utc)
        store.reserve('odds', 2, 3, 10, now)
        with self.assertRaises(BudgetExceeded):
            store.reserve('odds', 2, 3, 10, now)

    @skipUnless(os.getenv('JUJU_TEST_DATABASE_URL') or os.getenv('DATABASE_URL', '').startswith('postgres'),
                'PostgreSQL URL not configured')
    def test_postgres_round_trip(self):
        url = os.getenv('JUJU_TEST_DATABASE_URL') or os.getenv('DATABASE_URL')
        self.assertTrue(is_postgres_url(url))
        store = Store(url=url)
        now = datetime(2026, 12, 10, 18, tzinfo=timezone.utc)
        store.save('odds', 'nba:spreads', {'quotes': ['pg']}, now)
        self.assertEqual(store.latest('odds', 'nba:spreads')['data']['quotes'], ['pg'])
        # Separate connections must coordinate via a database session lock.
        other = Store(url=url)
        with store.exclusive('ci-lock-test'):
            with self.assertRaises(ResearchBusy):
                with other.exclusive('ci-lock-test'):
                    pass
        with other.exclusive('ci-lock-test'):
            pass
