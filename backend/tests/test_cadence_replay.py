from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.cadence_replay import cadence_replay, _scenario, MINUTE
from backend.check_operations import main
from backend.store import Store
from backend.validation import PROTOCOL


class CadenceTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(Path(tmp.name) / 'fixture.sqlite')
        self.now = datetime(2026, 12, 28, 22, tzinfo=timezone.utc)
        self.tip = self.now - 60 * MINUTE

    def observe(self, event='a', team='Home', tip=None, lead=180, league='nba'):
        tip = tip or self.tip
        at = tip - lead * MINUTE
        row = dict(eventId=event, league=league, home=team, away='Away', kickoff=tip.isoformat())
        self.db.save('agent-fixture-' + league, event, dict(row, observedAt=at.isoformat()), at)
        return row

    def register(self, row, lead=65, age=90, lag=1, wrong=False):
        at = self.tip - lead * MINUTE
        offer = dict(row, market='Spread', bookKey='fanduel', odds=-110,
                     timestampScope='market', capturedAt=(at - lag * MINUTE).isoformat(),
                     providerUpdatedAt=(at - timedelta(seconds=age)).isoformat())
        offers = [dict(offer, selection=row['home'], line=-5),
                  dict(offer, selection='Away', line=5, eventId='wrong' if wrong else row['eventId'])]
        self.db.save('agent-validation-nba', row['eventId'], dict(row, protocol=PROTOCOL,
                     registeredAt=at.isoformat(), offers=offers), at)

    def test_timing_groups_by_league_at_one_start_and_charges_even_if_late(self):
        self.observe()
        self.observe('b', 'Other')
        self.observe('c', league='ncaab')
        result = cadence_replay(self.db, self.now)
        self.assertEqual(result['games'], 3)
        def scenario(strategy, delay, retry=False):
            return next(s for s in result['simulation']['scenarios'] if s['strategy'] == strategy
                        and s['delayMinutes'] == delay and s['firstAttemptFailed'] == retry)
        self.assertEqual(scenario('halfHour', 0)['reachableGames'], 3)
        self.assertEqual(scenario('halfHour', 2)['reachableGames'], 0)
        self.assertEqual(scenario('target67', 5)['spreadCredits'], 4)
        self.assertEqual(scenario('target67', 8)['misses'], {'outsideWindow': 3})
        self.assertEqual(scenario('target67', 8)['spreadCredits'], 4)
        self.assertEqual(scenario('target67', 5, True)['misses'], {'retryTooLate': 3})
        self.assertEqual(scenario('target70', 5, True)['spreadCredits'], 8)
        self.assertEqual(scenario('target70', 5, True)['reachableGames'], 3)

    def test_first_observation_conflicts_reschedules_and_unknown_starts(self):
        self.observe()
        self.observe('alias')
        self.observe('b', 'Rescheduled')
        self.observe('b', 'Rescheduled', self.now + 10 * MINUTE)
        self.observe('c', 'Late', lead=59)
        self.observe('d', 'Unknown', lead=61)
        self.observe('e', 'Future', tip=self.now + 3 * MINUTE)
        self.observe('f', 'Old', tip=self.now - timedelta(days=7))
        result = cadence_replay(self.db, self.now)
        self.assertEqual(result['leagues']['nba']['ambiguousMatchupsExcluded'], 2)
        self.assertEqual(result['games'], 2)
        self.assertEqual(next(r for r in result['simulation']['scenarios'] if r['strategy'] == 'target67')
                         ['misses'], {'lateDiscovery': 1, 'unknownAtDispatch': 1})

    def test_retry_midnight_and_exact_boundaries(self):
        tip = self.tip.replace(hour=1, minute=5)
        games = [('nba', tip, tip - 67 * MINUTE)]
        result = _scenario(games, 67, 0 * MINUTE, True)
        self.assertEqual((result['spreadCredits'], result['peakUtcDaySpreadCredits']), (4, 2))
        self.assertEqual(_scenario(games, 67, 7 * MINUTE)['reachableGames'], 1)
        self.assertEqual(_scenario(games, 67, 7 * MINUTE + timedelta(seconds=1))['reachableGames'], 0)

    def test_registered_pair_age_is_checked_at_freeze_and_capture(self):
        self.register(self.observe(), lead=60, age=120)
        self.register(self.observe('b', 'Stale'), lead=60, age=121)
        self.register(self.observe('c', 'Wrong'), wrong=True)
        self.register(self.observe('d', 'Late'), lead=59)
        self.register(self.observe('e', 'Future capture'), lag=-1)
        self.register(self.observe('f', 'Too early'), lead=75)
        self.register(self.observe('g', 'Future price'), age=30)
        double = self.observe('h', 'Repeat')
        self.register(double)
        self.register(double)
        self.observe('i', 'Absent')
        row = cadence_replay(self.db, self.now)['leagues']['nba']
        self.assertEqual(row['registeredEvidence'], dict(currentSpreadPair=1, noCurrentPair=3,
                         outsideWindow=1, invalidCapture=2, duplicateRegistration=1, missingRegistration=1))
        self.assertEqual(row['maxAgeSecondsOfBestPairAtFreeze'], 120)

    def test_cli_reads_only_and_reports_short_or_truncated_history(self):
        def check(expected):
            output = StringIO()
            with patch('backend.check_operations.open_store', return_value=self.db), \
                 patch('backend.check_operations.utcnow', return_value=self.now), \
                 patch('backend.providers.request', side_effect=AssertionError), \
                 patch.object(self.db, 'save', side_effect=AssertionError), redirect_stdout(output):
                self.assertEqual(main(['--cadence']), expected)
            return json.loads(output.getvalue())
        self.assertEqual(check(2)['games'], 0)
        for league in ('nfl', 'nba', 'ncaab'):
            self.observe(league=league, lead=7 * 1440)
        self.assertFalse(check(0)['officialComplete'])
        with patch('backend.cadence_replay.LIMIT', 1):
            self.assertTrue(check(2)['leagues']['nba']['historyLimitReached'])
