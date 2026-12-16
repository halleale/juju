from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.pregame_scheduler import DryScheduler, plan


class PregameSchedulerTests(TestCase):
    tip=datetime(2026,12,20,21,25,tzinfo=timezone.utc)

    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now=self.tip-timedelta(minutes=73)
        self.path=Path(self.tmp.name)/'dry.sqlite'
        self.calls=[]
        self.rows=[dict(league=k,eventId=k,home='Home',away='Away',kickoff=self.tip.isoformat(),
                        scheduleSource='synthetic-independent-schedule') for k in ('nfl','nba','ncaab')]
        self.groups=plan(self.rows)

    def load(self,g):
        self.calls.append(g.league)
        if g.league=='nba':
            raise RuntimeError('unavailable input')
        if g.league=='ncaab':
            return []
        snap=(self.tip-timedelta(minutes=73)).isoformat()
        q={**self.rows[0],'market':'Spread','line':-3,'odds':-110,'bookKey':'sample',
           'selection':'Home','capturedAt':snap,'providerUpdatedAt':snap}
        return [{**self.rows[0],'frozenAt':snap,'quote':q,
                 'oppositeQuote':{**q,'selection':'Away','line':3},
                 'model':{'cover':.51,'push':.04,'loss':.45},
                 'modelContext':{'league':'nfl','eventId':'nfl','homeLine':-3,
                                 'cutoff':(self.tip-timedelta(minutes=60)).isoformat(),'modelVersion':'fixture'}}]

    def test_independent_groups_and_restart_never_repeat_claim(self):
        d=DryScheduler(self.path,lambda:self.now)
        self.assertEqual(d.tick(self.groups,self.load),[])
        self.now+=timedelta(minutes=1)
        self.assertEqual(len(d.tick(self.groups,self.load)),3)
        restarted=DryScheduler(self.path,lambda:self.now)
        self.assertEqual(restarted.tick(self.groups,self.load),[])
        self.assertEqual(sorted(self.calls),['nba','ncaab','nfl'])
        r={x['league']:x for x in restarted.receipts()}
        self.assertEqual(r['nfl']['games'][0]['state'],'forecast_saved')
        self.assertEqual(r['nba']['games'][0]['reason'],'offline_input_error')
        self.assertEqual(r['ncaab']['games'][0]['reason'],'no_qualifying_forecast')
        self.assertTrue(all(x['dryRun'] and not x['publishPicks'] for x in r.values()))

    def test_late_marks_every_game_without_dispatch(self):
        self.now=self.tip-timedelta(minutes=63)
        d=DryScheduler(self.path,lambda:self.now)
        out=d.tick(self.groups,self.load)
        self.assertEqual(self.calls,[])
        self.assertEqual(sum(x['expectedGames'] for x in out),3)
        self.assertTrue(all(x['games'][0]['state']=='not_run' for x in out))

    def test_runs_finishing_after_cutoff_do_not_publish_forecasts(self):
        self.now=self.tip-timedelta(minutes=70)
        def slow(g):
            rows=self.load(g)
            self.now=self.tip-timedelta(minutes=59)
            return rows
        d=DryScheduler(self.path,lambda:self.now)
        out=d.tick([g for g in self.groups if g.league=='nfl'],slow)
        self.assertEqual(out[0]['games'][0]['reason'],'capture_window_missed')

    def test_rescheduled_duplicates_must_be_reconciled_before_planning(self):
        self.assertEqual(len(plan(self.rows+self.rows)),3)
        later=(self.tip+timedelta(hours=1)).isoformat()
        with self.assertRaisesRegex(ValueError,'Conflicting'):
            plan(self.rows+[{**self.rows[0],'kickoff':later}])

    def test_restart_leaves_an_interrupted_claim_visible_and_never_replays_it(self):
        import sqlite3
        import json
        group=self.groups[-1]
        d=DryScheduler(self.path,lambda:self.now)
        with sqlite3.connect(self.path) as db:
            db.execute('INSERT INTO pregame_dry_jobs VALUES (?,?,?,?)',
                       (group.key,self.now.isoformat(),'claimed',json.dumps(
                           d.result(group,'not_run','attempt_without_receipt'))))
        self.now+=timedelta(minutes=1)
        self.assertEqual(d.tick([group],self.load),[])
        self.assertEqual(self.calls,[])
        self.assertEqual(d.receipts()[0]['games'][0]['reason'],'attempt_without_receipt')
