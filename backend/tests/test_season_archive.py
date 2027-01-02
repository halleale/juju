from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import pyarrow as pa
import pyarrow.parquet as pq

from backend.historical_finals import as_of_finals
from backend.providers import Providers, timestamp
from backend.season_archive import FILES, SOURCE, collect, completed, supplement
from backend.store import Store


class SeasonArchiveTest(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(Path(temp.name) / 'db')
        self.now = timestamp('2026-12-21T00:00:00Z')
        tip = '2026-12-19T01:00:00Z'
        self.row = dict(id=12, game_id=12, uid='s:40~l:46~e:12~c:12', season=2027,
                        season_type=2, date=tip, start_date=tip, neutral_site=False,
                        status_type_completed=True, status_type_state='post',
                        status_type_name='STATUS_FINAL', home_id=1, away_id=2,
                        home_display_name='Team One', away_display_name='Team Two',
                        home_score=101, away_score=102)
        out = BytesIO()
        pq.write_table(pa.Table.from_pylist([self.row]), out)
        body = out.getvalue()
        self.transport = Mock(return_value=(body, {}))
        self.client = Providers(self.db, self.transport, lambda: self.now)
        pins = patch.dict(FILES, nba=(*FILES['nba'][:3], sha256(body).hexdigest()))
        pins.start()
        self.addCleanup(pins.stop)

    def test_explicit_scheduled_site_only_without_scores(self):
        from backend.season_archive import scheduled
        tip = (self.now + timedelta(hours=2)).isoformat()
        row = dict(self.row, date=tip, start_date=tip, status_type_completed=False,
                   status_type_state='pre', status_type_name='STATUS_SCHEDULED')
        site, = scheduled([row], 'nba', self.now)
        self.assertIs(site['neutralSite'], False)
        self.assertNotIn('homeScore', site)
        self.assertFalse(scheduled([row, row], 'nba', self.now))
        for change in (dict(uid='wrong'), dict(neutral_site=0), dict(status_type_completed=True),
                       dict(status_type_name='STATUS_POSTPONED'), dict(home_id=2), dict(start_date=None)):
            self.assertFalse(scheduled([dict(row, **change)], 'nba', self.now))

    def test_refresh_keeps_previous_archive_at_cutoff(self):
        from backend.season_archive import PREVIOUS, url
        previous = PREVIOUS['nba']
        games = completed([self.row], 'nba', self.now)
        self.db.save(SOURCE, 'nba', dict(league='nba', games=games, digest=previous[3],
                     sourceUrl=url('nba', previous[2])), self.now-timedelta(hours=1))
        collect(self.client, 'nba')
        history = []
        self.assertEqual(supplement(self.db, 'nba', self.now, 90, history), 1)
        self.assertEqual(history[0]['sourceUrl'], url('nba', previous[2]))

    def test_observation_boundary_and_overlap(self):
        self.assertEqual(collect(self.client, 'nba'), {'status':'imported', 'games':1})
        self.assertEqual(collect(self.client, 'nba')['status'], 'saved')
        self.transport.assert_called_once()
        self.assertFalse(as_of_finals(self.db, 'nba', self.now, 90)[0])
        later = self.now + timedelta(seconds=1)
        games, meta = as_of_finals(self.db, 'nba', later, 90)
        self.assertEqual(meta['archiveGames'], 1)
        self.assertEqual(games[0]['resultObservedAt'], self.now.isoformat())
        self.assertEqual(supplement(self.db, 'nba', later, 90, [dict(games[0], eventId='native')]), 0)
        self.assertEqual(supplement(self.db, 'nba', later, 90, [dict(games[0], kickoff=later.isoformat())]), 0)
        self.assertFalse(as_of_finals(self.db, 'nba', later, 1)[0])

    def test_digest_failure_precedes_parse_and_backs_off(self):
        self.transport.return_value = (b'bad', {})
        with patch.object(pq, 'ParquetFile') as parser:
            self.assertEqual(collect(self.client, 'nba')['status'], 'unavailable')
            parser.assert_not_called()
        self.assertIsNone(self.db.latest(SOURCE, 'nba'))
        self.assertEqual(collect(self.client, 'nba')['status'], 'cooldown')
        self.transport.assert_called_once()

    def test_conflicts_and_invalid_results(self):
        for change in [dict(uid='other'), dict(status_type_completed=False), dict(home_score=102),
                       dict(neutral_site=None), dict(season_type=1), dict(home_id=2)]:
            self.assertFalse(completed([dict(self.row, **change)], 'nba', self.now))
        self.assertFalse(completed([self.row], 'ncaab', self.now))
        self.assertFalse(completed([self.row], 'nba', self.now-timedelta(days=5)))
        for other in [self.row, dict(self.row, id=13, game_id=13, uid='s:40~l:46~e:13~c:13')]:
            self.assertFalse(completed([self.row, other], 'nba', self.now))
