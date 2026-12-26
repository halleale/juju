import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.nfl_pregame_manifest import normalize_week
from backend.pregame_scheduler import DryScheduler, plan_manifest


class NflPregameManifestTests(TestCase):
    first = dict(season='2026', week='14', game_type='REG', gameday='2026-12-13',
                 gametime='16:25', game_id='2026_14_GB_CHI', away_team='GB', home_team='CHI',
                 home_score='55')

    def test_kickoff_revision_retains_schedule_identity(self):
        original, = normalize_week([self.first], 2026, 14)
        moved, = normalize_week([{**self.first, 'gametime': '20:20'}], 2026, 14)
        self.assertEqual(original['kickoff'], '2026-12-13T21:25:00+00:00')
        self.assertEqual(moved['kickoff'], '2026-12-14T01:20:00+00:00')
        self.assertEqual(original['eventId'], moved['eventId'])
        self.assertNotIn('home_score', original)

    def test_ambiguous_missing_and_invalid_identity_fail_closed(self):
        for rows in (
            [self.first, self.first],
            [self.first, {**self.first, 'gametime': ''}],
            [{**self.first, 'gametime': '16:25-05:00'}],
            [{**self.first, 'home_team': 'GB'}],
            [{**self.first, 'week': '15'}],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                normalize_week(rows, 2026, 14)

    def test_cli_output_plans_missing_odds_without_guessing_an_event(self):
        with TemporaryDirectory() as root:
            f = Path(root) / 'schedule.csv'
            with f.open('w', newline='') as h:
                writer = csv.DictWriter(h, fieldnames=self.first.keys())
                writer.writeheader()
                writer.writerow(self.first)
            command = [sys.executable, '-m', 'backend.nfl_pregame_manifest',
                       str(f), '--season', '2026', '--week', '14']
            out = subprocess.check_output(command, timeout=10, text=True)
            (group,), rejected = plan_manifest(json.loads(out))
            self.assertEqual(rejected, {})
            now = datetime.fromisoformat('2026-12-13T21:25:00+00:00') - timedelta(minutes=72)
            d = DryScheduler(Path(root) / 'dry.sqlite', lambda: now)
            receipt, = d.tick([group], lambda _: [{'eventId': 'unverified-odds-id'}])
            self.assertEqual(receipt['expectedGames'], 1)
            item, = receipt['games']
            self.assertEqual(item['eventId'], self.first['game_id'])
            self.assertEqual(item['reason'], 'no_qualifying_forecast')
