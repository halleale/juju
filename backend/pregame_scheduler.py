"""Persistent, offline pregame scheduler. Has no provider or deployment path."""
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from collections import defaultdict
import argparse
import json
from pathlib import Path
from queue import Empty, Queue
import sqlite3
import subprocess
import sys
from threading import Thread
from time import monotonic

from .providers import timestamp
from .spread_shadow_mvp import evaluate, LEAGUES

OPEN=timedelta(minutes=75)
DUE=timedelta(minutes=72)
LAST_START=timedelta(minutes=64)
CUTOFF=timedelta(minutes=60)


@dataclass(frozen=True)
class Group:
    league: str
    tip: datetime
    fixtures: tuple

    @property
    def key(self):
        return self.league+':'+self.tip.isoformat()


def plan(rows):
    grouped=defaultdict(list)
    seen={}
    for f in rows:
        league,kickoff=f.get('league'),timestamp(f.get('kickoff'))
        values=[f.get(k) for k in ('eventId','home','away','scheduleSource')]
        if league not in LEAGUES or not kickoff or any(not isinstance(v,str) or not v.strip() for v in values):
            raise ValueError('Invalid normalized schedule fixture')
        event,home,away,source=values
        if home==away:
            raise ValueError('Schedule uses the same team twice')
        normalized=(event,home,away,source)
        signature=(kickoff,normalized)
        key=(league,event)
        if key in seen:
            if seen[key]!=signature:
                raise ValueError('Conflicting schedule rows for an event')
            continue
        seen[key]=signature
        grouped[league,kickoff].append(normalized)
    return [Group(league,tip,tuple(sorted(fixtures))) for (league,tip),fixtures in sorted(
        grouped.items(),key=lambda pair:(pair[0][1],pair[0][0]))]


def plan_manifest(rows):
    """Quarantine a malformed league without losing the other schedules."""
    if not isinstance(rows,list):
        raise ValueError('Expected a list of schedule fixtures')
    by_league=defaultdict(list)
    rejected=defaultdict(int)
    for row in rows:
        league=row.get('league') if isinstance(row,dict) else None
        if not isinstance(league,str) or league not in LEAGUES:
            rejected['unassigned']+=1
        else:
            by_league[league].append(row)
    groups=[]
    for league,fixtures in by_league.items():
        try:
            groups.extend(plan(fixtures))
        except (ValueError,TypeError,AttributeError,OverflowError):
            rejected[league]=len(fixtures)
    return sorted(groups,key=lambda g:(g.tip,g.league)),dict(rejected)


_READ_FIXTURE = """
import json
import pathlib
import sys
forecasts = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'))
if not isinstance(forecasts, dict):
    raise ValueError('Invalid forecast manifest')
print(json.dumps(forecasts.get(sys.argv[2], [])))
"""


class FixtureLoader:
    """Provider-free loader whose worker is killed and reaped on timeout."""
    def __init__(self,path,*,timeout=2):
        if not 0<timeout<=3:
            raise ValueError('Require an offline worker timeout of at most 3s')
        self.path=Path(path).resolve()
        self.timeout=timeout

    def _worker_args(self,group):
        return [sys.executable,'-I','-c',_READ_FIXTURE,str(self.path),group.league]

    def __call__(self,group):
        try:
            completed=subprocess.run(self._worker_args(group),stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                     timeout=self.timeout,check=True)
        except subprocess.TimeoutExpired as error:
            # subprocess.run has killed and waited for the child before raising.
            raise TimeoutError('Offline fixture worker timed out') from error
        rows=json.loads(completed.stdout)
        if not isinstance(rows,list) or any(not isinstance(row,dict) for row in rows):
            raise ValueError('Invalid forecast manifest for league')
        return rows


class DryScheduler:
    def __init__(self,path,clock,*,wait_seconds=5,clock_mode=None):
        if not 0<wait_seconds<=30:
            raise ValueError('Require a bounded offline loader timeout (up to 30s)')
        self.path=path
        self.clock=clock
        self.wait_seconds=wait_seconds
        self.lanes={}
        with sqlite3.connect(path) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS pregame_dry_jobs (
                          key TEXT PRIMARY KEY, started TEXT NOT NULL, state TEXT NOT NULL, body TEXT NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS pregame_dry_schedule_notes (
                          job_key TEXT NOT NULL, event_id TEXT NOT NULL, body TEXT NOT NULL,
                          PRIMARY KEY (job_key,event_id))''')
            if clock_mode is not None:
                db.execute('BEGIN IMMEDIATE')
                db.execute('CREATE TABLE IF NOT EXISTS pregame_dry_clock (mode TEXT NOT NULL)')
                recorded=db.execute('SELECT mode FROM pregame_dry_clock').fetchone()
                if recorded is not None and recorded[0]!=clock_mode:
                    raise ValueError('Use separate rehearsal databases for simulated and host clocks')
                if recorded is None:
                    for name in ('pregame_dry_jobs','pregame_dry_schedule_notes'):
                        if clock_mode=='wall' and db.execute(f'SELECT 1 FROM {name} LIMIT 1').fetchone():
                            raise ValueError('Use a fresh rehearsal database for the host clock')
                    db.execute('INSERT INTO pregame_dry_clock VALUES (?)',(clock_mode,))


    def reconcile_schedule(self,db,g,now):
        """Preserve old claims and report events newly excluded by a revision."""
        old=db.execute('SELECT state,body FROM pregame_dry_jobs WHERE key=?',(g.key,)).fetchone()
        old_games={x['eventId']:x for x in json.loads(old[1])['games']} if old else {}
        eligible=[]
        notices=[]
        for fixture in g.fixtures:
            event,home,away,_=fixture
            if event in old_games:
                original=old_games[event]
                if (home,away)==(original['home'],original['away']):
                    continue
                reason='schedule_identity_changed'
            else:
                prior=db.execute("""SELECT j.key FROM pregame_dry_jobs AS j, json_each(j.body,'$.games') AS game
                    WHERE j.key LIKE ? AND j.key<>? AND j.state<>'missed'
                    AND json_extract(game.value,'$.eventId')=? ORDER BY j.started LIMIT 1""",
                    (g.league+':%',g.key,event)).fetchone()
                if prior:
                    reason='schedule_changed_after_claim'
                elif old:
                    reason='capture_window_missed' if old[0]=='missed' else 'added_after_group_claim'
                else:
                    eligible.append(fixture)
                    continue
            result=self.result(replace(g,fixtures=(fixture,)),'not_run',reason)
            result.update(scheduleRevision=True,observedAt=now.isoformat())
            if db.execute('INSERT OR IGNORE INTO pregame_dry_schedule_notes VALUES (?,?,?)',
                          (g.key,event,json.dumps(result))).rowcount:
                notices.append(result)
        return replace(g,fixtures=tuple(eligible)),notices

    def tick(self,groups,load_saved_forecasts):
        """Single coordinator; one in-flight loader per league, bounded wait."""
        completed=[]
        pending={}
        replies=Queue()
        self.lanes={k:t for k,t in self.lanes.items() if t.is_alive()}
        reserved=set(self.lanes)
        claims=[]
        with sqlite3.connect(self.path) as db:
            db.execute('BEGIN IMMEDIATE')
            for g in sorted(groups,key=lambda group:(group.tip,group.league)):
                now=self.clock()
                if self.clock_invalid(now):
                    raise ValueError('Scheduler needs a timezone-aware clock')
                delta=g.tip-now
                if delta>DUE:
                    continue
                g,notices=self.reconcile_schedule(db,g,now)
                completed.extend(notices)
                if not g.fixtures:
                    continue
                if delta<LAST_START:
                    result=self.result(g,'not_run','capture_window_missed')
                    db.execute('INSERT INTO pregame_dry_jobs VALUES (?,?,?,?)',
                               (g.key,now.isoformat(),'missed',json.dumps(result)))
                    completed.append(result)
                    continue
                if g.league in reserved:
                    continue
                reserved.add(g.league)
                db.execute('INSERT INTO pregame_dry_jobs VALUES (?,?,?,?)',
                           (g.key,now.isoformat(),'claimed',json.dumps(
                               self.result(g,'not_run','attempt_without_receipt'))))
                claims.append((g,now))
        def load(g,started):
            try:
                result=self.evaluate_group(g,load_saved_forecasts(g),started)
            except TimeoutError:
                result=self.result(g,'skipped','offline_input_timeout')
            except Exception:
                result=self.result(g,'skipped','offline_input_error')
            replies.put((g.key,monotonic(),result))

        for g,started in claims:
            dispatch=self.clock()
            if (self.clock_invalid(dispatch) or dispatch<started or g.tip-dispatch<LAST_START):
                completed.append(self.finish(g,started,self.result(g,'not_run','capture_window_missed')))
                continue
            deadline=monotonic()+min(self.wait_seconds,(g.tip-CUTOFF-dispatch).total_seconds())
            pending[g.key]=(g,started,deadline)
            worker=Thread(target=load,args=(g,started),daemon=True)
            worker.start()
            self.lanes[g.league]=worker
        while pending:
            timeout=max(0,min(row[2] for row in pending.values())-monotonic())
            ready=[]
            try:
                ready.append(replies.get(timeout=timeout))
                while True:
                    ready.append(replies.get_nowait())
            except Empty:
                pass
            for key,finished,result in ready:
                if key in pending:
                    g,started,deadline=pending.pop(key)
                    # The reply means the loader is done; only thread teardown remains.
                    self.lanes.pop(g.league,None)
                    if finished>deadline:
                        result=self.result(g,'skipped','offline_input_timeout')
                    completed.append(self.finish(g,started,result))
            for key,(g,started,deadline) in list(pending.items()):
                if monotonic()>=deadline:
                    pending.pop(key)
                    completed.append(self.finish(g,started,self.result(g,'skipped','offline_input_timeout')))
        return completed

    def finish(self,g,started,result):
        with sqlite3.connect(self.path) as db:
            db.execute('BEGIN IMMEDIATE')
            done=self.clock()
            if result['state']=='completed' and (
                self.clock_invalid(done) or done<started or not CUTOFF<=g.tip-done<=OPEN
            ):
                result=self.result(g,'skipped','capture_window_missed')
            db.execute("UPDATE pregame_dry_jobs SET state=?,body=? WHERE key=? AND state='claimed'",
                       (result['state'],json.dumps(result),g.key))
        return result

    @staticmethod
    def clock_invalid(t):
        return t is None or getattr(t,'tzinfo',None) is None or t.utcoffset() is None

    @staticmethod
    def result(g,state,reason=None):
        return {'league':g.league,'tip':g.tip.isoformat(),'expectedGames':len(g.fixtures),'state':state,
                'dryRun':True,'publishPicks':False,
                'games':[dict(eventId=e,home=h,away=a,state=state,reason=reason) for e,h,a,_ in g.fixtures]}

    @classmethod
    def evaluate_group(cls,g,candidates,now):
        result=cls.result(g,'completed')
        by_id=defaultdict(list)
        for r in candidates:
            by_id[r.get('eventId')].append(r)
        for item in result['games']:
            matching=by_id[item['eventId']]
            if len(matching)!=1:
                item.update(state='skipped',reason='ambiguous_forecast' if matching else 'no_qualifying_forecast')
                continue
            row=matching[0]
            q=row.get('quote',{})
            frozen=timestamp(row.get('frozenAt'))
            if (not frozen or frozen>now or timestamp(row.get('kickoff'))!=g.tip or
                (q.get('home'),q.get('away'))!=(item['home'],item['away'])):
                item.update(state='skipped',reason='forecast_not_available_at_cutoff')
                continue
            decision=evaluate(g.league,row)
            item.update(state='skipped' if decision['status']=='not_evaluated' else 'forecast_saved',
                        reason=decision['reason'],testDecision=decision['status'])
            if item['state']=='forecast_saved':
                # Keep the evaluated pair, not a future refresh or the best price from another book.
                opposite=row['oppositeQuote']
                selected=decision['evaluatedOffer']
                market=selected['marketCoverGivenNoPush']
                offer_keys=('selection','line','odds','providerUpdatedAt')
                item['comparison']={
                    'bookKey':q['bookKey'],
                    'capturedAt':timestamp(q['capturedAt']).isoformat(),
                    'frozenAt':frozen.isoformat(),
                    'cutoff':(g.tip-CUTOFF).isoformat(),
                    'modelVersion':row['modelContext']['modelVersion'],
                    'homeOffer':{k:q[k] for k in offer_keys},
                    'awayOffer':{k:opposite[k] for k in offer_keys},
                    'modelHomeOutcome':{k:row['model'][k] for k in ('cover','push','loss')},
                    'marketHomeCoverGivenNoPush':market if selected['selection']==item['home'] else 1-market,
                }
        return result

    def receipts(self):
        with sqlite3.connect(self.path) as db:
            jobs=db.execute('SELECT body FROM pregame_dry_jobs ORDER BY key').fetchall()
            notes=db.execute('SELECT body FROM pregame_dry_schedule_notes ORDER BY job_key,event_id').fetchall()
            return [json.loads(row[0]) for row in jobs+notes]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--schedule',type=Path,required=True,help='Normalized, independently sourced fixture JSON')
    p.add_argument('--forecasts',type=Path,required=True,help='Frozen forecast JSON by league; no provider calls')
    p.add_argument('--db',type=Path,required=True,help='Persistent dry-run database, separate from live ledger')
    clock_args=p.add_mutually_exclusive_group(required=True)
    clock_args.add_argument('--at',help='Simulated current time')
    clock_args.add_argument('--wall-clock',action='store_true',help='Run one fixture-only poll using the host UTC clock')
    a=p.parse_args()
    at=timestamp(a.at)
    if not a.wall_clock and at is None:
        p.error('--at must contain a timezone')
    load=FixtureLoader(a.forecasts)
    groups,rejected=plan_manifest(json.loads(a.schedule.read_text()))
    if rejected:
        print(json.dumps({'rejectedScheduleRows':rejected},sort_keys=True),file=sys.stderr)
    clock=(lambda: datetime.now(timezone.utc)) if a.wall_clock else (lambda: at)
    try:
        runner=DryScheduler(a.db,clock,clock_mode='wall' if a.wall_clock else 'simulated')
    except ValueError as error:
        p.error(str(error))
    while runner.tick(groups,load):
        pass
    print(json.dumps(runner.receipts(),indent=2))


if __name__=='__main__':
    main()
