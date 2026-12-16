"""Persistent, offline pregame scheduler. Has no provider or deployment path."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from collections import defaultdict
import argparse
import json
from pathlib import Path
import sqlite3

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


class DryScheduler:
    def __init__(self,path,clock):
        self.path=path
        self.clock=clock
        with sqlite3.connect(path) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS pregame_dry_jobs (
                          key TEXT PRIMARY KEY, started TEXT NOT NULL, state TEXT NOT NULL, body TEXT NOT NULL)''')

    def tick(self,groups,load_saved_forecasts):
        """Dispatch only a due group; a restart cannot claim a group twice."""
        completed=[]
        for g in groups:
            with sqlite3.connect(self.path) as db:
                db.execute('BEGIN IMMEDIATE')
                if db.execute('SELECT 1 FROM pregame_dry_jobs WHERE key=?',(g.key,)).fetchone():
                    continue
                now=self.clock()
                if self.clock_invalid(now):
                    raise ValueError('Scheduler needs a timezone-aware clock')
                delta=g.tip-now
                if delta>DUE:
                    continue
                if delta<LAST_START:
                    result=self.result(g,'not_run','capture_window_missed')
                    db.execute('INSERT INTO pregame_dry_jobs VALUES (?,?,?,?)',
                               (g.key,now.isoformat(),'missed',json.dumps(result)))
                    completed.append(result)
                    continue
                db.execute('INSERT INTO pregame_dry_jobs VALUES (?,?,?,?)',
                           (g.key,now.isoformat(),'claimed',json.dumps(
                               self.result(g,'not_run','attempt_without_receipt'))))
            try:
                candidates=load_saved_forecasts(g)
                result=self.evaluate_group(g,candidates,now)
            except Exception:
                result=self.result(g,'skipped','offline_input_error')
            with sqlite3.connect(self.path) as db:
                done=self.clock()
                if result['state']=='completed' and (done<now or not CUTOFF<=g.tip-done<=OPEN):
                    result=self.result(g,'skipped','capture_window_missed')
                db.execute('UPDATE pregame_dry_jobs SET state=?,body=? WHERE key=?',
                           (result['state'],json.dumps(result),g.key))
            completed.append(result)
        return completed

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
        return result

    def receipts(self):
        with sqlite3.connect(self.path) as db:
            return [json.loads(row[0]) for row in db.execute('SELECT body FROM pregame_dry_jobs ORDER BY key')]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--schedule',type=Path,required=True,help='Normalized, independently sourced fixture JSON')
    p.add_argument('--forecasts',type=Path,required=True,help='Frozen forecast JSON by league; no provider calls')
    p.add_argument('--db',type=Path,required=True,help='Persistent dry-run database, separate from live ledger')
    p.add_argument('--at',type=timestamp,required=True,help='Simulated current time')
    a=p.parse_args()
    if a.at is None:
        p.error('--at must contain a timezone')
    forecasts=json.loads(a.forecasts.read_text())
    runner=DryScheduler(a.db,lambda:a.at)
    runner.tick(plan(json.loads(a.schedule.read_text())),lambda group:forecasts.get(group.league,[]))
    print(json.dumps(runner.receipts(),indent=2))


if __name__=='__main__':
    main()
