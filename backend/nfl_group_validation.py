"""Strict kickoff-group NFL shadow validation. Never publishes recommendations."""
import argparse
from collections import defaultdict
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from .nfl_margin import VERSION, MarginModel, features, training
from .nfl_margin_shadow import WINDOW, forecasts, latest, reconcile_nfl_finals, summarize
from .nfl_matchup_stats import ET, SCHEDULE, TEAMS, kickoff, read_rows
from .providers import Providers, timestamp
from .store import Store, utcnow

GROUP='nfl-margin-group'
ATTEMPT=GROUP+'-attempt'
# Leave enough startup/response time so a stalled task doesn't begin a paid request near cutoff.
MIN_ENTRY=timedelta(minutes=64)


def expected_games(schedule, tip):
    games=[g for g in schedule if g.get('game_type')=='REG' and kickoff(g)==tip]
    ids={g['game_id'] for g in games}
    teams={(g['home_team'],g['away_team']) for g in games}
    if not ids or len(ids)!=len(games) or len(teams)!=len(games) or '' in ids:
        raise ValueError('Unknown or ambiguous scheduled kickoff group')
    return sorted(games,key=lambda g:g['game_id'])


def game_statuses(expected, ready, forecasts, default, unstaged=None):
    staged={r['scheduleGameId'] for r in ready.values()}
    saved={r['scheduleGameId'] for r in forecasts}
    return [{'scheduleGameId':g['game_id'],'home':g['home_team'],'away':g['away_team'],
             'state':'forecast_saved' if g['game_id'] in saved else 'skipped',
             'reason':None if g['game_id'] in saved else (
                 unstaged if unstaged and g['game_id'] not in staged else default)}
            for g in expected]


def score_status(db, tip, schedule, now):
    """Read-only: show every independently scheduled game, even if the job never ran."""
    expected=expected_games(schedule,tip)
    _,_,body=latest(db,GROUP,tip.isoformat())
    attempt,_,_=latest(db,ATTEMPT,tip.isoformat())
    outcomes={r['scheduleGameId']:r for r in body.get('gameStatuses',[])}
    saved={r['scheduleGameId'] for r in body.get('forecasts',[]) if r.get('inFreezeWindow')}
    result=[]
    for g in expected:
        key=g['game_id']
        fallback={'scheduleGameId':key,'home':g['home_team'],'away':g['away_team'],
                  'state':'forecast_saved' if key in saved else 'not_run',
                  'reason':None if key in saved else (
                      'no_matching_forecast' if body else
                      ('attempt_without_receipt' if now>tip-WINDOW[0] else 'attempt_in_progress')
                      if attempt else 'window_closed' if now>tip-MIN_ENTRY else 'awaiting_window')}
        result.append(outcomes.get(key,fallback))
    return result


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
        if event in ready or ids[0] in {r['scheduleGameId'] for r in ready.values()}:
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
    expected=expected_games(schedule,tip)
    staged=store.latest('nfl-shadow-research',day) or store.latest('nfl-shadow',day)
    evidence_saved=timestamp(staged['ingestedAt']) if staged else None
    evidence_valid=evidence_saved is not None and evidence_saved<=clock()
    stage_blocker='matchup_evidence_missing'
    try:
        ready=stage(staged['data']['rows'],schedule,tip,evidence_saved) if evidence_valid else {}
    except ValueError:
        ready={}
        stage_blocker='matchup_evidence_ambiguous'
    ready=dict(ready)
    payload={'forecastVersion':VERSION,'training':model_meta,'scheduleSource':SCHEDULE,
             'stagedEvidenceAt':evidence_saved.isoformat() if evidence_valid else None,
             'stageSnapshotId':staged['snapshotId'] if evidence_valid else None,
             'sourceMarketId':None,'eligibleEvents':len(ready),'expectedGames':len(expected),
             'forecasts':[],'publishPicks':False}

    def finish(db, written, valid, reason, unstaged=None):
        statuses=game_statuses(expected,ready,valid,reason,unstaged)
        missed=[r['scheduleGameId'] for r in statuses if r['state']!='forecast_saved']
        report={**payload,'forecasts':valid,'missed':missed,'gameStatuses':statuses}
        db.execute('INSERT INTO snapshots(provider,target,at,body) VALUES(?,?,?,?)',
                   (GROUP,key,written.isoformat(),json.dumps(report,allow_nan=False)))
        return {'expected':len(expected),'onTimeForecasts':len(valid),'missing':len(missed),
                'gameStatuses':statuses,'publishPicks':False}

    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if any(latest(db,provider,key)[0] for provider in (ATTEMPT,GROUP)):
            raise ValueError('Kickoff group already attempted or recorded; will not retry')
        now=clock()
        if tip-now>WINDOW[1]:
            raise ValueError('Outside preflight window; too early, no odds request sent')
        if tip-now<MIN_ENTRY:
            return finish(db,now,[],'capture_window_missed')
        if not ready:
            return finish(db,now,[],stage_blocker)
        # Commit the attempt before the call, so an ambiguous charge never triggers a retry.
        db.execute('INSERT INTO snapshots(provider,target,at,body) VALUES(?,?,?,?)',
                   (ATTEMPT,key,now.isoformat(),'{}'))
    try:
        market=client.odds('nfl','spreads')
    except Exception:
        with store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            finish(db,clock(),[],'market_request_failed',stage_blocker)
        raise
    payload['sourceMarketId']=market['snapshotId']
    ingested=timestamp(market['ingestedAt'])
    rows=[]
    valid=[]
    reason='insufficient_fresh_quotes'
    if not ingested or not WINDOW[0]<=tip-ingested<=WINDOW[1]:
        reason='market_snapshot_outside_window'
    else:
        rows=list(load_rows(market,ready))
        now=clock()
        valid=forecasts(market['snapshotId'],ingested,rows,model,now)
        valid=[r for r in valid if r['inFreezeWindow']
               and all(timedelta(0)<=now-timestamp(q['providerUpdatedAt'])<=timedelta(minutes=15)
                       for q in (r['quote'],r['oppositeQuote']))]
        for r in valid:
            r['scheduleGameId']=ready[r['eventId']]['scheduleGameId']
        if not WINDOW[0]<=tip-now<=WINDOW[1]:
            reason='capture_window_missed'
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        written=clock()
        if valid and (not WINDOW[0]<=tip-written<=WINDOW[1] or written<now):
            valid,reason=[],'capture_window_missed'
        result=finish(db,written,valid,reason,stage_blocker)
    return {**result,'captured':len(rows),'quota':market['data'].get('providerQuota')}


def score_group(path,tip):
    with sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True) as db:
        _,_,body=latest(db,GROUP,tip.isoformat())
        _,final_saved,finals=latest(db,'odds-finals','nfl')
    frozen=body.get('forecasts',[])
    graded=reconcile_nfl_finals(frozen,finals.get('results',[]),final_saved)
    return {'frozen':len(frozen),'graded':len(graded),**summarize(frozen,graded),'publishPicks':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('phase',choices=('capture','score','status'))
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
    if a.phase=='status':
        if not a.schedule:
            p.error('status requires an independent schedule')
        with sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True) as db:
            print(json.dumps(score_status(db,tip,read_rows(a.schedule),utcnow())))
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
