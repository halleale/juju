"""Strict kickoff-group NFL shadow validation. Never publishes recommendations."""
import argparse
from collections import defaultdict
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from .agent_cycle import settle
from .nfl_margin import VERSION, MarginModel, features, training
from .nfl_margin_shadow import WINDOW, forecasts, latest, summarize
from .nfl_matchup_stats import ET, SCHEDULE, TEAMS, kickoff, read_rows
from .providers import Providers, timestamp
from .store import Store

GROUP='nfl-margin-group'
ATTEMPT=GROUP+'-attempt'
# Leave enough startup/response time so a stalled task doesn't begin a paid request near cutoff.
MIN_ENTRY=timedelta(minutes=64)


def stage(rows, schedule, tip, evidence_saved):
    scheduled=defaultdict(list)
    for game in schedule:
        if game.get('game_type')=='REG' and kickoff(game)==tip:
            scheduled[(game['home_team'],game['away_team'])].append(game['game_id'])
    ready={}
    for row in rows:
        if timestamp(row.get('kickoff'))!=tip:
            continue
        ids=scheduled.get((TEAMS.get(row['home']),TEAMS.get(row['away'])),[])
        stat=row.get('nflMatchupStats') or {}
        observed=timestamp(stat.get('observedAt'))
        if (len(ids)!=1 or not observed or not observed<=evidence_saved<=tip-WINDOW[0]
            or stat.get('scheduleSource')!=SCHEDULE or not stat.get('source')
            or features(stat.get('teams',{}),row['home'],row['away']) is None):
            continue
        event=row['eventId']
        if event in ready:
            raise ValueError('Duplicate staged fixture')
        ready[event]={**row,'scheduleGameId':ids[0]}
    return ready


def load_rows(market, ready):
    # Provider normalization timestamps quote rows before the enclosing snapshot is written.
    # Keep their exact timestamp and validate both, rather than silently rewriting the quote.
    ingested=timestamp(market['ingestedAt'])
    groups=defaultdict(list)
    for q in market['data'].get('quotes',[]):
        if q.get('eventId') in ready and q.get('market')=='Spread' and q.get('timestampScope')=='market':
            groups[q['eventId']].append(q)
    for event,quotes in groups.items():
        seen={q.get('ingestedAt') for q in quotes}
        if len(seen)!=1:
            continue
        at=timestamp(next(iter(seen)))
        if not at or not timedelta(0)<=ingested-at<=timedelta(seconds=5):
            continue
        yield {**ready[event],'decisionKey':f"{market['snapshotId']}:{event}",'savedAt':at.isoformat(),
               'offers':[{**q,'capturedAt':at.isoformat()} for q in quotes]}


def run_group(client, tip, schedule, model, model_meta):
    clock,store=client.clock,client.store
    key=tip.isoformat()
    day=tip.astimezone(ET).date().isoformat()
    staged=store.latest('nfl-shadow-research',day)
    if not staged:
        # The independently collected pregame capture may also contain usable prior-week stats.
        staged=store.latest('nfl-shadow',day)
    evidence_saved=timestamp(staged['ingestedAt']) if staged else None
    if not evidence_saved or evidence_saved>clock():
        raise ValueError('No already-saved pregame matchup research')
    ready=stage(staged['data']['rows'],schedule,tip,evidence_saved)
    if not ready:
        raise ValueError('No schedule-matched staged evidence for this group')
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT 1 FROM snapshots WHERE provider=? AND target=?',(ATTEMPT,key)).fetchone():
            raise ValueError('Kickoff group already attempted; will not retry')
        now=clock()
        if not MIN_ENTRY<=tip-now<=WINDOW[1]:
            raise ValueError('Outside preflight window; no odds request sent')
        # Commit the attempt before the call, so an ambiguous charge never triggers a retry.
        db.execute('INSERT INTO snapshots(provider,target,at,body) VALUES(?,?,?,?)',
                   (ATTEMPT,key,now.isoformat(),'{}'))
    market=client.odds('nfl','spreads')
    ingested=timestamp(market['ingestedAt'])
    if not ingested or not WINDOW[0]<=tip-ingested<=WINDOW[1]:
        raise ValueError('Odds snapshot missed the evaluation window; no forecast saved')
    rows=list(load_rows(market,ready))
    now=clock()
    valid=forecasts(market['snapshotId'],ingested,rows,model,now)
    valid=[r for r in valid if r['inFreezeWindow']
           and all(timedelta(0)<=now-timestamp(q['providerUpdatedAt'])<=timedelta(minutes=15)
                   for q in (r['quote'],r['oppositeQuote']))]
    for r in valid:
        r['scheduleGameId']=ready[r['eventId']]['scheduleGameId']
    # Record missing games instead of silently evaluating only successes.
    payload={'forecastVersion':VERSION,'training':model_meta,'scheduleSource':SCHEDULE,
             'stagedEvidenceAt':evidence_saved.isoformat(),'stageSnapshotId':staged['snapshotId'],
             'sourceMarketId':market['snapshotId'],'eligibleEvents':len(ready),'forecasts':valid,
             'missed':sorted(set(ready)-{r['eventId'] for r in valid}),'publishPicks':False}
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        written=clock()
        if (valid and not WINDOW[0]<=tip-written<=WINDOW[1]) or (valid and written<now):
            raise ValueError('Forecast write missed the evaluation cutoff')
        db.execute('INSERT INTO snapshots(provider,target,at,body) VALUES(?,?,?,?)',
                   (GROUP,key,written.isoformat(),json.dumps(payload,allow_nan=False)))
    return {'captured':len(rows),'onTimeForecasts':len(valid),'missing':len(payload['missed']),
            'publishPicks':False,'quota':market['data'].get('providerQuota')}


def score_group(path,tip):
    with sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True) as db:
        _,_,body=latest(db,GROUP,tip.isoformat())
        _,_,finals=latest(db,'odds-finals','nfl')
    frozen=body.get('forecasts',[])
    by_event={r['eventId']:r for r in finals.get('results',[])}
    graded=[]
    for r in frozen:
        if (final:=by_event.get(r['eventId'])):
            quotes=settle([r['quote']],final)
            if quotes:
                graded.append({'eventId':r['eventId'],'decisionKey':r['decisionKey'],'quotes':quotes})
    return {'frozen':len(frozen),'graded':len(graded),**summarize(frozen,graded),'publishPicks':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('phase',choices=('capture','score'))
    p.add_argument('kickoff')
    p.add_argument('--db',type=Path,required=True)
    p.add_argument('--schedule',type=Path)
    p.add_argument('--training',nargs='+')
    p.add_argument('--allow-one-odds-credit',action='store_true')
    a=p.parse_args()
    tip=timestamp(a.kickoff)
    if not tip or tip.second or tip.microsecond:
        p.error('A timezone-aware kickoff minute is required')
    if a.phase=='score':
        print(json.dumps(score_group(a.db,tip)))
        return
    if not a.db.is_file() or not a.schedule or not a.training or not a.allow_one_odds_credit:
        p.error('Capture requires an existing ledger, schedule, training data and explicit one-credit opt-in')
    date=tip.astimezone(ET).date()
    season=date.year-int(date.month<3)
    rows=[r for r in training(a.training) if r['season']<season]
    model=MarginModel(rows)
    fingerprint=sha256(json.dumps(rows,separators=(',',':')).encode()).hexdigest()
    print(json.dumps(run_group(Providers(Store(a.db)),tip,read_rows(a.schedule),model,
                               {'games':len(rows),'sha256':fingerprint,'lastSeason':max(r['season'] for r in rows)})))


if __name__=='__main__':
    main()
