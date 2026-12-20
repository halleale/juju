from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase

from backend.pregame_scheduler import DryScheduler, FixtureLoader, plan, plan_manifest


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

    def test_rescheduled_claim_does_not_run_again_but_new_sibling_does(self):
        self.now=self.tip-timedelta(minutes=72)
        first=self.rows[0]
        d=DryScheduler(self.path,lambda:self.now)
        d.tick(plan([first]),self.load)
        original=d.receipts()[0]
        self.assertEqual(original['games'][0]['state'],'forecast_saved')
        later=self.tip+timedelta(hours=1)
        moved={**first,'kickoff':later.isoformat()}
        new={**moved,'eventId':'new-nfl-event'}
        other={**moved,'league':'nba'}
        self.now=later-timedelta(minutes=72)
        dispatched=[]
        def load(g):
            dispatched.append((g.league,tuple(f[0] for f in g.fixtures)))
            return []
        restart=DryScheduler(self.path,lambda:self.now)
        out=restart.tick(plan([moved,new,other]),load)
        self.assertCountEqual(dispatched,[('nfl',('new-nfl-event',)),('nba',('nfl',))])
        notes=[r for r in out if r.get('scheduleRevision')]
        self.assertEqual([(r['games'][0]['eventId'],r['games'][0]['reason']) for r in notes],
                         [('nfl','schedule_changed_after_claim')])
        receipts=restart.receipts()
        self.assertIn(original,receipts)
        self.assertEqual(restart.tick(plan([moved,new,other]),load),[])
        self.assertEqual(restart.receipts(),receipts)

    def test_additions_and_identity_corrections_after_claim_are_visible_without_rerun(self):
        self.now=self.tip-timedelta(minutes=72)
        first=self.rows[0]
        runner=DryScheduler(self.path,lambda:self.now)
        runner.tick(plan([first]),self.load)
        original=runner.receipts()[0]
        changed=[{**first,'away':'Revised Opponent'},{**first,'eventId':'added'}]
        out=runner.tick(plan(changed),self.load)
        self.assertEqual(self.calls,['nfl'])
        self.assertEqual({r['games'][0]['reason'] for r in out},
                         {'schedule_identity_changed','added_after_group_claim'})
        self.assertTrue(all(r['state']=='not_run' and r['scheduleRevision'] for r in out))
        self.assertIn(original,runner.receipts())
        self.assertEqual(runner.tick(plan(changed),self.load),[])

    def test_restart_leaves_an_interrupted_claim_visible_and_never_replays_it(self):
        import sqlite3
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

    def test_unresponsive_loader_cannot_hold_siblings_or_overwrite_timeout(self):
        self.now=self.tip-timedelta(minutes=72)
        release=Event()
        exited=Event()
        observed=[]
        d=DryScheduler(self.path,lambda:self.now,wait_seconds=.5)
        def load(g):
            if g.league=='nba':
                try:
                    release.wait(5)
                    return []
                finally:
                    exited.set()
            observed.append((g.league,len(d.receipts()),release.is_set()))
            return self.load(g)
        try:
            out=d.tick(self.groups,load)
            self.assertEqual(sorted(observed),[('ncaab',3,False),('nfl',3,False)])
            saved={r['league']:r['games'][0] for r in out}
            self.assertEqual(saved['nfl']['state'],'forecast_saved')
            self.assertEqual(saved['nba']['reason'],'offline_input_timeout')
            self.assertFalse(exited.is_set())
            restart=DryScheduler(self.path,lambda:self.now)
            self.assertEqual(restart.tick(self.groups,load),[])
            before=restart.receipts()
        finally:
            release.set()
        d.lanes['nba'].join(timeout=2)
        self.assertTrue(exited.is_set())
        self.assertEqual(restart.receipts(),before)

    def test_manifest_isolates_conflicting_league_and_unknown_row(self):
        later=(self.tip+timedelta(hours=1)).isoformat()
        rows=self.rows+[{**self.rows[1],'kickoff':later},{'league':[]}]
        groups,rejected=plan_manifest(rows)
        self.assertEqual({g.league for g in groups},{'nfl','ncaab'})
        self.assertEqual(rejected,{'nba':2,'unassigned':1})

    def test_invalid_finish_clock_cannot_save_a_forecast(self):
        self.now=self.tip-timedelta(minutes=72)
        def invalid_clock(g):
            rows=self.load(g)
            self.now=self.now.replace(tzinfo=None)
            return rows
        d=DryScheduler(self.path,lambda:self.now)
        out=d.tick([g for g in self.groups if g.league=='nfl'],invalid_clock)
        self.assertEqual(out[0]['games'][0]['reason'],'capture_window_missed')

    def test_reaped_fixture_worker_leaves_next_nfl_window_runnable(self):
        later=self.tip+timedelta(hours=3)
        marker=self.path.with_name('stuck.pid')
        forecasts=self.path.with_name('forecasts.json')
        first=self.rows[0]
        second={**first,'eventId':'nfl-next','kickoff':later.isoformat()}
        row=self.load(next(g for g in self.groups if g.league=='nfl'))[0]
        snap=(later-timedelta(minutes=73)).isoformat()
        def quote(q):
            return {**q,**second,'capturedAt':snap,'providerUpdatedAt':snap}
        forecasts.write_text(json.dumps({'nfl':[{**row,**second,'frozenAt':snap,
            'quote':quote(row['quote']),'oppositeQuote':quote(row['oppositeQuote']),
            'modelContext':{**row['modelContext'],'eventId':'nfl-next',
                            'cutoff':(later-timedelta(minutes=60)).isoformat()}}]}))
        class HungFirst(FixtureLoader):
            def _worker_args(self,g):
                if g.tip==later:
                    return super()._worker_args(g)
                return [sys.executable,'-I','-c',
                        'import os, pathlib, sys, time; '
                        'pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); '
                        'time.sleep(300)',str(marker)]
        fixture=HungFirst(forecasts,timeout=.6)
        groups=plan([first,second])
        d=DryScheduler(self.path,lambda:self.now,wait_seconds=3)
        self.now=self.tip-timedelta(minutes=72)
        out=d.tick(groups,fixture)
        self.assertEqual(out[0]['games'][0]['reason'],'offline_input_timeout')
        with self.assertRaises(ProcessLookupError):
            os.kill(int(marker.read_text()),0)
        first_receipt=d.receipts()[0]
        self.now=later-timedelta(minutes=72)
        out=d.tick(groups,fixture)
        self.assertEqual(out[0]['games'][0]['state'],'forecast_saved')
        self.assertEqual(d.receipts()[0],first_receipt)
        self.assertEqual(DryScheduler(self.path,lambda:self.now).tick(groups,fixture),[])
        self.assertEqual(len(d.receipts()),2)

    def test_cli_runs_other_league_despite_bad_schedule_and_bad_forecast(self):
        self.now=self.tip-timedelta(minutes=72)
        schedule=self.path.with_name('schedule.json')
        forecasts=self.path.with_name('forecasts.json')
        schedule.write_text(json.dumps([*self.rows,{'league':'ncaab'}]))
        forecasts.write_text(json.dumps({'nfl':self.load(next(g for g in self.groups if g.league=='nfl')),
                                        'nba':[None]}))
        args=[sys.executable,'-m','backend.pregame_scheduler','--at',self.now.isoformat(),
              '--schedule',str(schedule),'--forecasts',str(forecasts),'--db',str(self.path)]
        first=subprocess.run(args,check=True,capture_output=True,text=True,timeout=10)
        second=subprocess.run(args,check=True,capture_output=True,text=True,timeout=10)
        self.assertEqual(first.stdout,second.stdout)
        self.assertEqual(json.loads(first.stderr),{'rejectedScheduleRows':{'ncaab':2}})
        games={r['league']:r['games'][0] for r in json.loads(first.stdout)}
        self.assertEqual(games['nfl']['state'],'forecast_saved')
        self.assertEqual(games['nba']['reason'],'offline_input_error')

    def test_cli_wall_clock_captures_open_group_and_does_not_backfill(self):
        now=datetime.now(timezone.utc)
        self.tip=now+timedelta(minutes=70)
        self.rows[0]['kickoff']=self.tip.isoformat()
        current=plan(self.rows[:1])[0]
        missed={**self.rows[0],'eventId':'missed','kickoff':(now+timedelta(minutes=63)).isoformat()}
        future={**self.rows[0],'eventId':'future','kickoff':(now+timedelta(minutes=80)).isoformat()}
        schedule=self.path.with_name('schedule.json')
        forecasts=self.path.with_name('forecasts.json')
        schedule.write_text(json.dumps([self.rows[0],missed,future]))
        forecasts.write_text(json.dumps({'nfl':self.load(current)}))
        args=[sys.executable,'-m','backend.pregame_scheduler',
              '--schedule',str(schedule),'--forecasts',str(forecasts),'--db',str(self.path)]
        first=subprocess.run(args+['--wall-clock'],check=True,capture_output=True,text=True,timeout=10)
        restart=subprocess.run(args+['--wall-clock'],check=True,capture_output=True,text=True,timeout=10)
        self.assertEqual(first.stdout,restart.stdout)
        games={r['games'][0]['eventId']:r['games'][0] for r in json.loads(first.stdout)}
        self.assertEqual(set(games),{'missed','nfl'})
        self.assertEqual(games['nfl']['state'],'forecast_saved')
        self.assertEqual(games['missed']['reason'],'capture_window_missed')
        self.assertEqual(games['nfl']['comparison']['homeOffer']['line'],-3)
        self.assertNotIn('comparison',games['missed'])
        wrong_clock=subprocess.run(args+['--at',now.isoformat()],capture_output=True,text=True,timeout=10)
        self.assertEqual(wrong_clock.returncode,2)
        self.assertIn('separate rehearsal databases',wrong_clock.stderr)
        final=subprocess.run(args+['--wall-clock'],check=True,capture_output=True,text=True,timeout=10)
        self.assertEqual(first.stdout,final.stdout)

    def test_host_clock_refuses_an_unmarked_database_with_simulated_receipts(self):
        scheduler=DryScheduler(self.path,lambda:self.tip-timedelta(minutes=72))
        scheduler.tick(self.groups,self.load)
        previous=scheduler.receipts()
        with self.assertRaisesRegex(ValueError,'fresh rehearsal database'):
            DryScheduler(self.path,lambda:datetime.now(timezone.utc),clock_mode='wall')
        self.assertEqual(scheduler.receipts(),previous)

    def test_comparison_receipt_keeps_the_original_pair_and_baseline(self):
        self.now=self.tip-timedelta(minutes=72)
        d=DryScheduler(self.path,lambda:self.now)
        group=plan(self.rows[:1])[0]
        row=self.load(group)[0]
        row['model']={'cover':.35,'push':.05,'loss':.60}
        row['quote'].update(odds=-120,extra='do not persist')
        row['oppositeQuote']['odds']=110
        saved=d.tick([group],lambda _: [row])[0]
        comp=saved['games'][0]['comparison']
        self.assertEqual(comp['bookKey'],'sample')
        self.assertEqual(comp['homeOffer'],{
            'selection':'Home','line':-3,'odds':-120,
            'providerUpdatedAt':row['quote']['providerUpdatedAt']})
        self.assertEqual(comp['awayOffer']['line'],3)
        self.assertEqual(comp['awayOffer']['odds'],110)
        self.assertEqual(comp['capturedAt'],row['quote']['capturedAt'])
        self.assertEqual(comp['frozenAt'],row['frozenAt'])
        self.assertEqual(comp['cutoff'],row['modelContext']['cutoff'])
        self.assertEqual(comp['modelVersion'],'fixture')
        self.assertEqual(comp['modelHomeOutcome'],row['model'])
        self.assertAlmostEqual(comp['marketHomeCoverGivenNoPush'], (120/220)/(120/220+100/210))
        row['quote']['odds']=-145
        restart=DryScheduler(self.path,lambda:self.now)
        self.assertEqual(restart.tick([group],lambda _: [row]),[])
        self.assertEqual(restart.receipts(),[saved])

    def test_shifted_pair_does_not_create_comparison_receipt(self):
        self.now=self.tip-timedelta(minutes=72)
        d=DryScheduler(self.path,lambda:self.now)
        group=plan(self.rows[:1])[0]
        row=self.load(group)[0]
        row['quote']['line']=-3.5
        row['oppositeQuote']['line']=3.5
        game=d.tick([group],lambda _: [row])[0]['games'][0]
        self.assertEqual(game['reason'],'forecast_spread_not_verified')
        self.assertNotIn('comparison',game)
