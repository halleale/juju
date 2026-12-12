"""Schedule-only view derived from saved provider events; never requests or exposes prices."""
from datetime import timedelta
import json
from pathlib import Path
import sqlite3

from .providers import timestamp


def upcoming(snap, now):
    if not snap:
        return []
    saved=timestamp(snap.get('ingestedAt'))
    if not saved or saved>now or now-saved>timedelta(days=2):
        return []
    events={}
    conflicting=set()
    for q in snap['data'].get('quotes',[]):
        event,home,away=(q.get(k) for k in ('eventId','home','away'))
        kickoff=timestamp(q.get('kickoff'))
        if not kickoff or not all(isinstance(v,str) and v for v in (event,home,away)) or home==away:
            continue
        row=dict(eventId=event,home=home,away=away,kickoff=kickoff.isoformat(),savedAt=saved.isoformat())
        if event in events and events[event]!=row:
            conflicting.add(event)
        events[event]=row
    return sorted((r for event,r in events.items() if event not in conflicting and
                   now<timestamp(r['kickoff'])<=now+timedelta(days=7)),
                  key=lambda r:(r['kickoff'],r['home'],r['away']))


def attach_saved_schedule(report, dbpath):
    """Upgrade a saved report without rewriting frozen briefs or querying the web."""
    at=timestamp(report.get('startedAt'))
    if not at:
        raise ValueError('Saved research timestamp missing.')
    with sqlite3.connect(Path(dbpath).resolve().as_uri()+'?mode=ro',uri=True) as db:
        for league, group in report['leagues'].items():
            row=db.execute("""SELECT at,body FROM snapshots WHERE provider='odds' AND target=?
                AND julianday(at)<=julianday(?) ORDER BY id DESC LIMIT 1""",
                (f'{league}:spreads',(at+timedelta(minutes=5)).isoformat())).fetchone()
            snap={'ingestedAt':row[0],'data':json.loads(row[1])} if row else None
            group['upcoming']=upcoming(snap,max(at,timestamp(row[0])) if row else at)
    return report
