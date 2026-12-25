from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from backend.legacy_import import ARCHIVE, archive_records, run, schedule_records
from backend.store import Store

AT='2026-12-25T12:00:00+00:00'
def proof(root):
    target=root/'basketball-horizon-runs'/'slot'/'nba-2026-12-25'
    target.mkdir(parents=True)
    d={'status':'verified','sourceUrl':'https://www.nba.com/games?date=2026-12-25',
       'observedAt':AT,'sha256':'a'*64,'proof':{'noPagination':True,'calendarCount':1,'cardCount':1,
       'cards':[{'gameId':'0022600010','tip':'2026-12-25T17:00:00Z','home':'NYK','away':'SAS','status':1}]}}
    (target/'proof.json').write_text(json.dumps(d))

class MigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.store=Store(self.root/'store.sqlite')
        proof(self.root/'free-source-rebuild')
    def test_native_history_preserves_time_and_idempotent(self):
        with patch('backend.legacy_import.archive_records',return_value=[]):
            self.assertEqual(run(self.store,self.root)['nativeScheduleInserted'],1)
            row=self.store.latest('nba-official-schedule','2026-12-25')
            self.assertEqual(row['ingestedAt'],AT)
            self.assertTrue(row['data']['notLiveRefresh'])
            self.assertEqual(run(self.store,self.root)['duplicate'],2)
            self.assertIsNone(self.store.latest('odds'))
            self.assertEqual(self.store.usage('odds',datetime.fromisoformat(AT))['dailyReservedCredits'],0)
    def test_newer_native_unmodified(self):
        new=datetime(2026,12,25,14,tzinfo=timezone.utc)
        self.store.save('nba-official-schedule','2026-12-25',{'games':[]},new)
        with patch('backend.legacy_import.archive_records',return_value=[]):
            self.assertEqual(run(self.store,self.root)['nativeSkippedExistingNewer'],1)
            self.assertEqual(self.store.latest('nba-official-schedule','2026-12-25')['ingestedAt'],new.isoformat())
    def test_raw_bad_digest_fails_closed(self):
        src=self.root/'raw.sqlite'
        with sqlite3.connect(src) as db:
            db.execute('CREATE TABLE raw_responses(id TEXT PRIMARY KEY, observedAt TEXT, body BLOB, sha256 TEXT, quotaHeaders TEXT)')
            db.execute('INSERT INTO raw_responses VALUES(?,?,?,?,?)',('x',AT,b'abc','bad','[]'))
        with patch.dict('backend.legacy_import.TABLES',{'fake':{'raw_responses':'observedAt'}}):
            with self.assertRaisesRegex(ValueError,'digest mismatch'):
                list(archive_records('fake',src))
    def test_archive_conflict_atomic(self):
        a=(ARCHIVE,'stable',AT,{'source':'x','table':'x','record':{'a':1}})
        b=(ARCHIVE,'stable',AT,{'source':'x','table':'x','record':{'a':2}})
        with patch('backend.legacy_import.archive_records',return_value=[a,b]):
            with self.assertRaisesRegex(ValueError,'immutable archive conflict'):
                run(self.store,self.root)
        self.assertIsNone(self.store.latest(ARCHIVE))
