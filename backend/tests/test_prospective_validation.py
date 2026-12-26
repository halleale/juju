from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
import json

from backend.providers import Providers
from backend.store import Store, ResearchBusy
from backend.validation import register_due, grade_due, report
from backend.worker import cycle
from backend.shadow_cycle import in_cutoff
from backend.web_research import refresh_slate_research, research_game
from backend.research_view import ops_health


class ProspectiveTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(Path(temp.name) / 'test.sqlite')
        self.now = datetime(2026, 12, 25, 18, tzinfo=timezone.utc)
        self.tip = self.now + timedelta(minutes=70)
        self.row = dict(league='ncaab', eventId='game', decisionKey='early:k',
                        home='Home', away='Away', kickoff=self.tip.isoformat(),
                        savedAt=(self.now-timedelta(hours=2)).isoformat(),
                        basketballResearch={'neutralSite': {'status':'verified', 'site':'home',
                              'sourceUrl':'https://example.com/venue',
                              'observedAt':(self.now-timedelta(hours=2)).isoformat()}})

    def quotes(self, at):
        q = dict(eventId='game', home='Home', away='Away', league='ncaab',
                 kickoff=self.tip.isoformat(), market='Spread', bookKey='draftkings',
                 providerUpdatedAt=(at-timedelta(seconds=10)).isoformat(),
                 timestampScope='market', capturedAt=at.isoformat())
        return [{**q, 'selection':'Home', 'line':-3.5, 'odds':-110},
                {**q, 'selection':'Away', 'line':3.5, 'odds':-110}]

    def setup_game(self, history=True, future_history=False):
        self.db.save('agent-decision', 'ncaab', self.row, self.now-timedelta(hours=2))
        self.db.save('odds', 'ncaab:spreads', {'quotes':self.quotes(self.now)}, self.now)
        if history:
            finals = []
            for i in range(25):
                tip = self.now-timedelta(days=i+1)
                finals.append(dict(eventId=f'history{i}', home='Home', away='Away', league='ncaab',
                                   kickoff=tip.isoformat(), providerUpdatedAt=(tip+timedelta(hours=2)).isoformat(),
                                   homeScore=80+i%4, awayScore=70+i%3, neutral=False, neutralSourceUrl='https://example.com/venue'))
            self.db.save('odds-finals','ncaab',{'results':finals},
                         self.now+timedelta(minutes=1) if future_history else self.now-timedelta(hours=1))

    def test_cutoff_registers_one_separate_actual_forecast_and_grades_exact_offer(self):
        self.setup_game()
        registered = register_due(self.db, self.now)
        self.assertEqual(len(registered), 1)
        self.assertIn(registered[0]['status'], {'test_lean','test_pass'})
        self.assertEqual(register_due(self.db, self.now+timedelta(minutes=1)), [])
        self.assertEqual(self.db.latest('agent-decision','ncaab')['data'], self.row)
        later = self.tip+timedelta(hours=3)
        final = dict(self.row, homeScore=90, awayScore=70, providerUpdatedAt=later.isoformat())
        self.db.save('odds-finals','ncaab',{'results':[dict(final, away='Other')]},later)
        grade_due(self.db, later)
        self.assertEqual(report(self.db,'ncaab',later)['pendingGrades'],1)
        self.db.save('odds-finals','ncaab',{'results':[final]},later)
        self.db.save('odds-finals','ncaab',{'results':[]},later)
        grade_due(self.db, later)
        grade_due(self.db, later)
        result = report(self.db,'ncaab',later)
        self.assertEqual(result['registeredGames'],1)
        self.assertEqual(result['forecastedGames'],1)
        self.assertEqual(result['models'][0]['samples'],1)
        self.assertEqual(result['models'][0]['marketBrier'],.25)
        self.assertEqual(len(self.db.recent('agent-validation-grade-ncaab','game')),1)

    def test_late_arriving_training_data_is_not_backfilled(self):
        self.setup_game(future_history=True)
        result = register_due(self.db,self.now)[0]
        self.assertEqual(result['reason'],'insufficient_verified_finals')
        later = self.tip+timedelta(hours=3)
        result = report(self.db,'ncaab',later)
        self.assertEqual(result['abstentionReasons'],{'insufficient_verified_finals':1})
        self.assertEqual(result['forecastedGames'],0)

    def test_missed_cutoff_abstains_and_refuses_late_freeze(self):
        self.setup_game()
        late = self.tip-timedelta(minutes=59)
        self.assertFalse(in_cutoff({**self.row,'savedAt':self.now.isoformat()},late))
        self.assertEqual(register_due(self.db, late)[0]['reason'],'cutoff_window_missed')

    def test_worker_busy_does_not_collect_or_replace_receipt(self):
        self.db.save('scheduler-receipt','worker',{'status':'ok'},self.now)
        other = Store(self.db.path)
        client = Providers(other, lambda *_: self.fail('network'), lambda: self.now)
        with self.db.exclusive('agent'):
            with self.assertRaises(ResearchBusy):
                with other.exclusive('agent'):
                    pass
            self.assertEqual(cycle(client,collect=True)['status'],'busy')
        self.assertEqual(self.db.latest('scheduler-receipt','worker')['data']['status'],'ok')
        with other.exclusive('agent'):
            pass

    def test_stale_worker_receipt_is_not_healthy(self):
        self.db.save('scheduler-receipt','worker',{'status':'ok',
                    'finishedAt':(self.now-timedelta(hours=2)).isoformat()},self.now-timedelta(hours=2))
        self.assertTrue(any('30 minutes' in a['detail'] for a in ops_health(self.db,self.now)['alerts']))

    def test_research_batch_advances_past_cached_games_and_checks_identity(self):
        games = [{**self.row,'eventId':str(i),'line':-3.5} for i in range(8)]
        calls = []
        def transport(body,key):
            calls.append(body)
            return {'output_text':json.dumps({'summary':'Checked.','sources':['https://example.com/a']}),
                    'output':[{'content':[{'annotations':[{'url':'https://example.com/a'}]}]}]}
        with patch.dict(os.environ,{'OPENAI_API_KEY':'test'},clear=False):
            self.assertEqual(len(refresh_slate_research(self.db,games,self.now,transport)),6)
            self.assertEqual(len(refresh_slate_research(self.db,games,self.now,transport)),2)
            self.assertEqual(len(refresh_slate_research(self.db,games,self.now,transport)),0)
            research_game(self.db,{**games[0],'away':'Different'},self.now,transport)
        self.assertEqual(len(calls),9)
