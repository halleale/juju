import unittest
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace

from backend.phone_refresh import refresh
from backend.store import Store

AT=datetime(2026,12,10,21,0,tzinfo=timezone.utc)


class RefreshTest(unittest.TestCase):
    def test_failed_slot_never_retries_or_overwrites_published_page(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            client=SimpleNamespace(store=Store(root/'db'),clock=lambda:AT)
            out=root/'saved-today.html'
            out.write_text('last good version')
            calls=[]
            def fake(*_,**__):
                calls.append(1)
                return {'leagueChecks':{}}
            args=(client,'2026-12-10-test',out)
            hooks=dict(nba_report=lambda *_:None,collector=fake)
            with self.assertRaises(ValueError):
                refresh(*args,**hooks)
            with self.assertRaises(FileExistsError):
                refresh(*args,**hooks)
            self.assertEqual(calls,[1])
            self.assertEqual(out.read_text(),'last good version')
