from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.research_view import game, slate_summary
from backend.sample_data import ensure_sample_data
from backend.store import Store

class SlateSummaryTests(TestCase):
    def test_lightweight_saved_cards_without_research_composition(self):
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp) / 'fixtures.sqlite')
            now = datetime(2026, 12, 26, 15, tzinfo=timezone.utc)
            with patch.dict('os.environ', {'JUJU_SAMPLE_DATA': '1'}, clear=True):
                ensure_sample_data(db, now)
            template = db.latest('agent-decision', 'nba')['data']
            for i in range(30):
                row = deepcopy(template)
                row.update(eventId=f'game-{i}', decisionKey=f'game-{i}', sample=False)
                db.save('agent-decision', 'nba', row, now)
            with patch.dict('os.environ', {'JUJU_SAMPLE_DATA':'0'}, clear=True):
                with db.read_scope(), patch('backend.research_view.compose_decision', side_effect=AssertionError('Full composition not allowed')):
                    summary = slate_summary(db, league='nba', now=now)
            self.assertFalse(summary['recommendationsEnabled'])
            cards = [r for r in summary['leagues']['nba']['games'] if r['eventId'].startswith('game-')]
            self.assertEqual(len(cards), 30)
            for card in cards:
                self.assertFalse(card['publishPicks'])
                self.assertNotIn('researchTrace', card)
                self.assertNotIn('sizing', card)
                self.assertNotIn('bankroll', card)

    def test_pending_quote_schedule_is_openable_and_not_presented_as_current_price(self):
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp) / 'fixtures.sqlite')
            now = datetime(2026, 12, 26, 15, tzinfo=timezone.utc)
            saved = now - timedelta(hours=7)
            q = {'eventId':'pending', 'home':'Home', 'away':'Away',
                 'kickoff': (now+timedelta(hours=3)).isoformat(), 'line':-3.5, 'odds':-110}
            db.save('odds','nba:spreads',{'quotes':[q]},saved)
            with patch.dict('os.environ', {'JUJU_SAMPLE_DATA':'0'}, clear=True):
                with db.read_scope():
                    summary = slate_summary(db, league='nba', now=now)
                    detail = game(db,'nba','pending',now=now)
            group = summary['leagues']['nba']
            self.assertEqual(group['coverage']['marketSnapshotStatus'], 'stale')
            self.assertEqual(len(group['games']), 1)
            self.assertTrue(group['games'][0]['scheduleOnly'])
            self.assertTrue(detail['scheduleOnly'])
            self.assertEqual(detail['offers'], [])
            self.assertFalse(detail['recommendationsEnabled'])
            self.assertEqual(detail['eventId'], 'pending')

    def test_missing_schedule_never_implies_complete(self):
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp) / 'fixtures.sqlite')
            with patch.dict('os.environ', {'JUJU_SAMPLE_DATA':'0'}, clear=True), db.read_scope():
                summary = slate_summary(db)
            for group in summary['leagues'].values():
                self.assertFalse(group['scheduleCoverage']['officialComplete'])
                self.assertEqual(group['scheduleCoverage']['state'], 'unavailable')
