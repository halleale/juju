"""Private single-date NFL capture and grading; no betting recommendations."""
import argparse
import fcntl
import json
import os
from datetime import date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .agent_cycle import collect_finals, decisions, settle
from .briefing import break_even
from .injuries import InjuryReader
from .live_pilot import available_credits
from .providers import Providers, timestamp
from .store import BudgetExceeded, Store

ET=ZoneInfo('America/New_York')


def complete_pairs(offers):
    books={}
    for row in offers:
        books.setdefault(row['bookKey'],{})[row['selection']]=row
    return {book:sides for book,sides in books.items() if len(sides)==2 and
            sum(row['line'] for row in sides.values())==0 and
            1<=sum(break_even(row['odds']) for row in sides.values())<=1.15}


def capture(client,day):
    before=client.clock()
    if before.astimezone(ET).date()!=day:
        raise ValueError('Capture not on the scheduled date.')
    db=client.store
    if available_credits(client)<1:
        raise BudgetExceeded('Insufficient quota; no market call sent.')
    # One attempt per date. A failed response is not permission to retry.
    marker='capture:'+day.isoformat()
    if db.latest('nfl-shadow-attempt',marker):
        raise ValueError('Capture already attempted for that date.')
    db.save('nfl-shadow-attempt',marker,{},before)
    snap=client.odds('nfl','spreads')
    prior=db.recent('odds','nfl:spreads',2)
    at=timestamp(snap['ingestedAt'])
    rows=decisions(client,'nfl',snap,prior[1] if len(prior)>1 else None,injury_reader=InjuryReader(client.clock,client.transport),persist=False)
    rows=[row for row in rows if timestamp(row['kickoff']).astimezone(ET).date()==day and complete_pairs(row['offers'])]
    for row in rows:
        tip=timestamp(row['kickoff'])
        row['in60mEvaluationWindow']=timedelta(minutes=60)<=tip-at<=timedelta(minutes=75)
    db.save('nfl-shadow',day.isoformat(),{'rows':rows},client.clock())
    return {'phase':'capture','savedGames':len(rows),'fixedCutoffGames':sum(r['in60mEvaluationWindow'] for r in rows),
            'gamesWithMovement':sum(bool(r['moves']) for r in rows),
            'bothTeamsInjuryCoverage':sum(len({e['team'] for e in r['evidence'] if e['kind']=='availability'})==2 for r in rows),
            'snapshotAt':at.isoformat(),'quota':snap['data'].get('providerQuota'),'recommendationsEnabled':False}


def grade(client,day):
    db=client.store
    artifact=db.latest('nfl-shadow',day.isoformat())
    rows=artifact['data']['rows'] if artifact else []
    if not rows or any(timestamp(r['kickoff'])>=client.clock() for r in rows):
        raise ValueError('No fully past capture to grade.')
    marker='grade:'+day.isoformat()
    if db.latest('nfl-shadow-attempt',marker):
        raise ValueError('Grade already attempted for that date.')
    if available_credits(client)<2:
        raise BudgetExceeded('Insufficient quota; no scores call sent.')
    db.save('nfl-shadow-attempt',marker,{},client.clock())
    scores=collect_finals(client,'nfl')
    by_id={r['eventId']:r for r in scores['data']['results']}
    grades=[]
    for row in rows:
        final=by_id.get(row['eventId'])
        if final:
            settled=settle(row['offers'],final)
            if settled:
                grades.append({'eventId':row['eventId'],'decisionKey':row['decisionKey'],'quotes':settled})
    db.save('nfl-shadow-grade',day.isoformat(),{'grades':grades},client.clock())
    return {'phase':'grade','capturedGames':len(rows),'gradedGames':len(grades),
            'pendingGames':len(rows)-len(grades),'gradedQuotes':sum(len(r['quotes']) for r in grades),
            'pushes':sum(q['settlement']=='push' for r in grades for q in r['quotes']),'recommendationsEnabled':False}


def main():
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('phase',choices=('capture','grade'))
    args.add_argument('date',type=date.fromisoformat)
    args.add_argument('--db',type=Path,required=True)
    opt=args.parse_args()
    os.umask(0o077)
    client=Providers(Store(opt.db))
    with open(str(opt.db)+'.nfl-shadow.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        print(json.dumps((capture if opt.phase=='capture' else grade)(client,opt.date)))


if __name__=='__main__':
    main()
