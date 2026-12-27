from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
from backend.providers import Providers
from backend.store import Store
from backend.legacy_schedule import provider_schedule


class ProviderScheduleTests(TestCase):
    def test_event_metadata_saved_without_odds_then_read_from_store(self):
        now = datetime(2026, 12, 25, 18, tzinfo=timezone.utc)
        calls=[]
        def fake(url):
            calls.append(url)
            return json.dumps([{'id':'event-1','sport_key':'basketball_nba',
                  'commence_time':(now+timedelta(hours=3)).isoformat(),
                  'home_team':'Home','away_team':'Away'}]).encode(),{}
        with TemporaryDirectory() as tmp, patch.dict('os.environ',{'ODDS_API_KEY':'test-only'},clear=True):
            db=Store(str(Path(tmp)/'store.sqlite'))
            client=Providers(db,transport=fake,clock=lambda:now)
            self.assertEqual(client.events('nba'),client.events('nba'))
            self.assertEqual(len(calls),1)
            rows=provider_schedule(db,'nba',now)
            self.assertEqual(len(rows),1)
            self.assertTrue(rows[0]['scheduleOnly'])
            self.assertIsNone(rows[0]['pick'])
            self.assertEqual(rows[0]['offers'],[])
            self.assertEqual(provider_schedule(db,'nba',now+timedelta(hours=12)),[])
            self.assertIsNone(db.latest('odds'))
