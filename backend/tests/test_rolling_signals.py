from datetime import timedelta
from hashlib import sha1
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from backend import basketball_signals as ratings
from backend import college_availability as college
from backend.pregame_features import Reader
from backend.providers import timestamp
from backend.signal_evaluation import daily
from backend.store import Store


class RollingSignalsTest(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(Path(temp.name)/'db')
        self.now = timestamp('2026-12-31T01:00:00Z')
        self.client = Mock(store=self.db,clock=lambda:self.now)
        self.game = dict(home='North Hawks',away='South Tigers',eventId='event',
                         kickoff='2026-12-31T02:10:00Z',league='ncaab')
        self.data = dict(rolling=True,revision='a'*40,teams={'North Hawks':dict(games=10)},
                         observedAt=(self.now-timedelta(days=2)).isoformat(),
                         through=(self.now-timedelta(days=3)).isoformat(),sourceUrl='https://example.org/ratings',
                         venues=[dict(self.game,homeSchool='North',awaySchool='South')])
        self.db.save('ncaab-ratings','ncaab',self.data,self.now-timedelta(days=2))
        self.card = b'''Last updated <time datetime="2026-12-31T00:50:00Z">
<a class="card game" href="/games/2026-12-30-south-at-north/">
<div class="meta"><span>ACC \xc2\xb7 Wed Dec 30 \xc2\xb7 6:00 PM PT</span><span class="stage">Game Day \xc2\xb7 Wed 3:40 PM PT</span></div>
<div class="team-line"><span class="nm">South</span><span class="counts"><span class="pill s-available">none listed</span></span></div>
<div class="team-line"><span class="nm">@ North</span><span class="counts"><span class="pill s-out">2 Out</span></span></div></a>'''

    def test_secondary_counts_require_matching_pregame_receipts(self):
        self.client.transport.return_value = (self.card,{})
        self.assertEqual(college.collect(self.client)['games'],1)
        reader = Reader(self.db,'ncaab')
        out = reader.availability(self.game,self.now)
        self.assertEqual(out['counts'],dict(home={'Out':2},away={'Out':0}))
        self.assertFalse(out['fullRosterVerified'])
        self.assertEqual(len(out['receipts']),2)
        for delta in (-1,60,90):
            self.assertEqual(reader.availability(self.game,self.now+timedelta(minutes=delta))['status'],'unavailable')
        self.assertEqual(reader.availability(dict(self.game,home='South Tigers'),self.now)['status'],'unavailable')

    def test_pending_missing_unknown_stale_and_duplicate(self):
        for word in (b'Pending',b'Initial'):
            self.assertFalse(college.parse(self.card.replace(b'Game Day',word),self.now)['games'])
        self.assertFalse(college.parse(self.card.replace(b'none listed',b'not reported'),self.now)['games'])
        with self.assertRaises(ValueError):
            college.parse(self.card,self.now+timedelta(hours=1))
        duplicate = self.card+self.card[self.card.index(b'<a '):]
        self.client.transport.return_value = (duplicate,{})
        college.collect(self.client)
        self.assertEqual(Reader(self.db,'ncaab').availability(self.game,self.now)['status'],'unavailable')

    def test_metadata_and_blob_guard(self):
        rev = 'b'*40
        blob = sha1(b'blob 3\0abc',usedforsecurity=False).hexdigest()
        files = [dict(path='mbb/'+path,type='blob',mode='100644',sha=blob,size=3)
                 for path in ('schedules/parquet/mbb_schedule_2027.parquet','team_box/parquet/team_box_2027.parquet')]
        tree = dict(sha=rev,truncated=False,tree=files)
        self.client.transport.side_effect = [(json.dumps([dict(sha=rev)]),{}),(json.dumps(tree),{}),(b'bad',{}),(b'abc',{})]
        with patch('pyarrow.parquet.ParquetFile') as parser:
            result = ratings.collect(self.client,'ncaab')
            parser.assert_not_called()
        self.assertEqual(result['refresh'],'unavailable')
        self.assertEqual(self.client.transport.call_count,4)
        self.assertEqual(ratings.collect(self.client,'ncaab')['refresh'],'cooldown')
        self.assertEqual(self.db.latest('ncaab-ratings','ncaab')['data'],self.data)

    def test_rolling_update_rejects_regression(self):
        for delta in (-1,1):
            new = dict(self.data,through=(timestamp(self.data['through'])+timedelta(days=delta)).isoformat())
            self.client.transport.return_value = (b'test',{})
            with patch.object(ratings,'discover',return_value=('b'*40,'x','y')), \
                 patch.object(ratings,'verified_table',return_value=[]),patch.object(ratings,'summarize',return_value=new):
                result = ratings.collect(self.client,'ncaab')
            self.assertEqual(result['status'],'saved' if delta<0 else 'imported')
            self.now += timedelta(hours=13)
        self.assertEqual(ratings.collect(self.client,'ncaab')['refresh'],'current')
        self.assertEqual(self.db.latest('ncaab-ratings','ncaab')['data']['revision'],'b'*40)

    def test_no_blanket_health_claim(self):
        from backend.web_research import _allowed_fact,_evidence_prompt
        self.assertFalse(_allowed_fact('North reports no player injuries.',college.SOURCE))
        self.assertIn('conference game-day',_evidence_prompt(self.game))

    def test_old_audit_starts_new_protocol_once(self):
        self.db.save('private-signal-audit','ncaab',{},self.now-timedelta(hours=2))
        daily(self.db,'ncaab',self.now)
        daily(self.db,'ncaab',self.now+timedelta(hours=25))
        current = self.db.latest('private-signal-audit','ncaab')['data']
        self.assertEqual(current['spreadDiagnostics']['startedAt'],self.now.isoformat())
        self.assertFalse(current['spreadDiagnostics']['recommendationsEnabled'])

    def test_daily_aggregate_stays_private(self):
        self.assertEqual(daily(self.db,'ncaab',self.now)['status'],'insufficient_history')
        self.assertEqual(daily(self.db,'ncaab',self.now)['status'],'cached')
        data = self.db.latest('private-signal-audit','ncaab')['data']
        self.assertFalse(data['recommendationsEnabled'])
        self.assertNotIn('rows',data)
