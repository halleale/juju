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
from .providers import ProviderError, Providers, timestamp
from .nfl_matchup_stats import fetch_matchup_stats
from .nfl_lineup_updates import follow_up, reviewed_source
from .store import BudgetExceeded, Store

ET=ZoneInfo('America/New_York')


def complete_pairs(offers):
    books={}
    for row in offers:
        books.setdefault(row['bookKey'],{})[row['selection']]=row
    return {book:sides for book,sides in books.items() if len(sides)==2 and
            sum(row['line'] for row in sides.values())==0 and
            1<=sum(break_even(row['odds']) for row in sides.values())<=1.15}



def next_check(row):
    """Choose the first missing fact that could change how the matchup is read."""
    if row.get('nflLineupUpdates'):
        update=row['nflLineupUpdates'][0]
        return {'kind':'verify_replacement','teams':[update['team']],'player':update['player'],
                'detail':'The earlier availability question is resolved. Confirm the replacement starter from an official team or game-day source.'}
    evidence=row.get('evidence',[])
    statuses=[e for e in evidence if e.get('kind')=='availability']
    for e in sorted(statuses,key=lambda e:e.get('status')!='Out'):
        if e.get('position')=='QB' and e.get('status') in {'Out','Questionable','Doubtful'}:
            return {'kind':'confirm_quarterback','player':e['player'],'teams':[e['team']],
                    'detail':'Confirm who starts and who would replace him if he sits. A game status alone does not verify the starter.'}
    missing=[team for team in (row['away'],row['home']) if not any(e.get('team')==team for e in statuses)]
    if missing:
        return {'kind':'verify_lineup','teams':missing,
                'detail':'Check the official game-day lineup. Missing report data does not mean the team is healthy.'}
    if row.get('moves'):
        return {'kind':'check_market_change','teams':[row['home'],row['away']],
                'detail':'Compare the same book with the next verified quote and check for contemporaneous news. The move does not prove a cause.'}
    return {'kind':'verify_protection','teams':[row['home'],row['away']],
            'detail':'Compare confirmed offensive-line availability against the pass rush. The team sack rates describe past games, not the starting five.'}


def research_rows(client,day,snap):
    now=client.clock()
    if now.astimezone(ET).date()!=day:
        raise ValueError('Research runs only on the scheduled date.')
    if not snap:
        return [],'no_saved_snapshot'
    db=client.store
    earlier=db.recent('odds','nfl:spreads',2)
    prior=earlier[1] if len(earlier)>1 and earlier[0]['snapshotId']==snap['snapshotId'] else None
    rows=decisions(client,'nfl',snap,prior,injury_reader=InjuryReader(client.clock,client.transport),persist=False)
    rows=[row for row in rows if timestamp(row['kickoff']).astimezone(ET).date()==day and complete_pairs(row['offers'])]
    if not rows:
        return [],'no_eligible_games'
    try:
        stats=fetch_matchup_stats(client.transport,client.clock,day)
    except (ProviderError,ValueError,OSError):
        stats=None
    at=client.clock()
    out=[]
    checked_editorial=False
    for row in rows:
        if at>=timestamp(row['kickoff']):
            continue
        if stats and (evidence:=stats.for_game(row,at)):
            row['nflMatchupStats']=evidence
        if not checked_editorial and reviewed_source(row):
            checked_editorial=True
            if update:=follow_up(row,client.transport,client.clock):
                row['nflLineupUpdates']=[update]
        if client.clock()>=timestamp(row['kickoff']):
            continue
        row['nflNextCheck']=next_check(row)
        out.append(row)
    count=sum(bool(r.get('nflMatchupStats')) for r in out)
    status=('verified' if count==len(out) and out else 'partial' if count else 'unavailable')
    return out,status


def research(client,day):
    """Read saved odds and current public evidence. No odds credentials or quota needed."""
    db=client.store
    snap=db.latest('odds','nfl:spreads')
    rows,status=research_rows(client,day,snap)
    db.save('nfl-shadow-research',day.isoformat(),{'rows':rows,'statsStatus':status},client.clock())
    return {'phase':'research','savedGames':len(rows),'statsStatus':status,
            'statsGames':sum(bool(r.get('nflMatchupStats')) for r in rows),
            'qbChecks':sum(r['nflNextCheck']['kind']=='confirm_quarterback' for r in rows),
            'verifiedLineupUpdates':sum(bool(r.get('nflLineupUpdates')) for r in rows),
            'recommendationsEnabled':False}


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
    at=timestamp(snap['ingestedAt'])
    rows,status=research_rows(client,day,snap)
    for row in rows:
        tip=timestamp(row['kickoff'])
        row['in60mEvaluationWindow']=timedelta(minutes=60)<=tip-at<=timedelta(minutes=75)
    db.save('nfl-shadow',day.isoformat(),{'rows':rows,'statsStatus':status},client.clock())
    return {'phase':'capture','savedGames':len(rows),'fixedCutoffGames':sum(r['in60mEvaluationWindow'] for r in rows),
            'gamesWithMovement':sum(bool(r['moves']) for r in rows),
            'statsGames':sum(bool(r.get('nflMatchupStats')) for r in rows),'statsStatus':status,
            'qbChecks':sum(r['nflNextCheck']['kind']=='confirm_quarterback' for r in rows),
            'verifiedLineupUpdates':sum(bool(r.get('nflLineupUpdates')) for r in rows),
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
    args.add_argument('phase',choices=('research','capture','grade'))
    args.add_argument('date',type=date.fromisoformat)
    args.add_argument('--db',type=Path,required=True)
    opt=args.parse_args()
    os.umask(0o077)
    client=Providers(Store(opt.db))
    with open(str(opt.db)+'.nfl-shadow.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        print(json.dumps({'research':research,'capture':capture,'grade':grade}[opt.phase](client,opt.date)))


if __name__=='__main__':
    main()
