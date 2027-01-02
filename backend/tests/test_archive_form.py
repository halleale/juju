from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from backend.archive_form import index, project
from backend.schedule_feed import ET
from backend.season_archive import FILES, SOURCE, url
from backend.store import Store


class ArchiveFormTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(Path(temp.name)/'test.sqlite')
        self.now = datetime(2026,12,30,14,tzinfo=timezone.utc)
        self.at = self.now - timedelta(hours=1)
        self.game = dict(league='ncaab', home='Army Knights', away='American Eagles',
                         kickoff=(self.now+timedelta(hours=5)).isoformat())
        self.games = []
        for i in range(6):
            tip = self.now - timedelta(days=i+1)
            self.games.append(dict(eventId=f'espn:ncaab:{i+1}', home='Army Black Knights',
                away='American University Eagles', homeScore=70 if i else 60, awayScore=65,
                kickoff=tip.isoformat(),sourceDay=tip.astimezone(ET).date().isoformat()))
        self.packet = dict(league='ncaab',sourceUrl=url('ncaab'),digest=FILES['ncaab'][3],games=self.games)
        self.db.save(SOURCE,'ncaab',self.packet,self.at)

    def test_latest_five_and_source_separation(self):
        form = index(self.db,'ncaab',self.now)
        project(self.game,form,self.now,detail=True)
        self.assertEqual(self.game['archiveForm']['home']['wins'],4)
        self.assertEqual(self.game['archiveForm']['away']['wins'],1)
        self.assertEqual(self.game['archiveHistory']['teams']['away']['totalSaved'],6)
        self.assertEqual(self.game['archiveHistory']['teams']['away']['games'][0]['points'],65)
        self.assertFalse(self.game['archiveHistory']['coverageComplete'])
        self.assertNotIn('pick',self.game)

    def test_rejects_conflicts_wrong_time_and_unmatched_schools(self):
        form = index(self.db,'ncaab',self.now)
        for change in [dict(sample=True), dict(league='nba'), dict(scheduleChanged=True),
                       dict(home='Other Knights'),dict(kickoff=self.now.isoformat())]:
            row = dict(self.game,**change)
            project(row,form,self.now,detail=True)
            self.assertNotIn('archiveHistory',row)
        self.assertFalse(index(self.db,'ncaab',self.at))
        for packet in [dict(self.packet,digest='wrong'),dict(self.packet,games=self.games[:4]),
                       dict(self.packet,games=self.games+[dict(self.games[0],eventId='espn:ncaab:100')])]:
            self.db.save(SOURCE,'ncaab',packet,self.at)
            project(self.game,index(self.db,'ncaab',self.now),self.now,detail=True)
            self.assertNotIn('archiveHistory',self.game)

    def test_summary_is_owner_only(self):
        from backend.api import api_slate, _research_reader_view
        def request(mode,subject):
            return SimpleNamespace(state=SimpleNamespace(auth=dict(mode=mode,subject=subject)))
        def summary(*args):
            return {'leagues':{'ncaab':{'games':[dict(self.game)]}}}
        with patch('backend.api.read_saved_view',side_effect=lambda f:f(self.db)), \
                patch('backend.api.slate_summary',side_effect=summary), patch('backend.api.utcnow',return_value=self.now):
            owner=api_slate(request('loopback','local-dev'),summary=True)
            reader=request('user','unrelated-reader')
            self.assertIn('archiveForm',str(owner))
            self.assertNotIn('archiveHistory',str(owner))
            self.assertNotIn('archiveForm',str(api_slate(reader,summary=True)))
            self.assertNotIn('archiveForm',str(_research_reader_view(reader,owner)))
