"""Freeze or score private NFL margin forecasts without making a provider request."""
import argparse
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import sqlite3
from statistics import median

from .briefing import break_even
from .nfl_margin import VERSION, MarginModel, features, outcome, score, training
from .providers import timestamp

FORECAST='nfl-margin-forecast'
BOOKS=('draftkings','fanduel','betmgm')
WINDOW=(timedelta(minutes=60),timedelta(minutes=75))


def exact_pairs(row, captured):
    home,away = row['home'],row['away']
    result = {}
    for book in BOOKS:
        both=[q for q in row['offers'] if q.get('bookKey')==book]
        if len(both)!=2 or {q.get('selection') for q in both}!={home,away}:
            continue
        if not all((updated:=timestamp(q.get('providerUpdatedAt'))) and
                   timedelta(0)<=captured-updated<=timedelta(minutes=15) and
                   timestamp(q.get('capturedAt'))==captured and
                   q.get('eventId')==row['eventId'] and q.get('home')==home and q.get('away')==away and
                   timestamp(q.get('kickoff'))==timestamp(row['kickoff']) and
                   type(q.get('line')) in (int,float) and isfinite(q['line']) and 2*q['line']==int(2*q['line']) and
                   type(q.get('odds')) is int and 100<=abs(q['odds'])<=1000 for q in both):
            continue
        h,a=sorted(both,key=lambda q:q['selection']!=home)
        if h['line']==-a['line']:
            result[book]=(h,a)
    return result


def forecasts(capture, captured_record_at, rows, model, now):
    # Selection is solely based on predeclared timing and data rules, never the outcome.
    saved=[]
    games=set()
    for row in rows:
        tip,captured=timestamp(row.get('kickoff')),timestamp(row.get('savedAt'))
        stats=row.get('nflMatchupStats') or {}
        observed=timestamp(stats.get('observedAt'))
        if (not tip or not captured or not observed or not stats.get('source')
            or not observed<=captured<=captured_record_at<=now<tip
            or not WINDOW[0]<=tip-captured<=WINDOW[1]):
            continue
        pairs=exact_pairs(row,captured)
        if len(pairs)<3:
            continue
        book=next(iter(pairs))
        h,a=pairs[book]
        # Competing two-book anchor excludes the book whose exact offer we evaluate.
        consensus=median(-pair[0]['line'] for k,pair in pairs.items() if k!=book)
        x=features(stats.get('teams',{}),row['home'],row['away'])
        if x is None or abs(consensus)>29 or abs(h['line'])>35:
            continue
        if row['eventId'] in games:
            raise ValueError('Duplicate event in capture')
        games.add(row['eventId'])
        saved.append({'eventId':row['eventId'],'decisionKey':row['decisionKey'],
                      'kickoff':row['kickoff'],'frozenAt':now.isoformat(),
                      'inFreezeWindow':WINDOW[0]<=tip-now<=WINDOW[1],
                      'sourceCaptureId':capture,'quote':h,'oppositeQuote':a,
                      'marketMargin':consensus,'statsObservedAt':stats['observedAt'],
                      **model.forecast(consensus,h['line'],x)})
    return saved


def summarize(frozen,grades):
    results={(g['eventId'],g['decisionKey']):g['quotes'] for g in grades}
    groups={k:{'market':[],'model':[],'bookNoVigDecided':[],'modelDecided':[]} for k in ('sameCutoff','latePregame')}
    for r in frozen:
        q=r['quote']
        matching=[s for s in results.get((r['eventId'],r['decisionKey']),[]) if all(s.get(k)==v for k,v in q.items())]
        if len(matching)!=1:
            continue
        s=matching[0]
        h,a=s.get('homeScore'),s.get('awayScore')
        if not all(type(v) is int and v>=0 for v in (h,a)):
            continue
        y=outcome(h-a,q['line'])
        if y!=s.get('settlement'):
            continue
        group=groups['sameCutoff' if r['inFreezeWindow'] else 'latePregame']
        for k in ('market','model'):
            group[k].append((r[k],y))
        if y!='push' and 'oppositeQuote' in r:
            home,away=(break_even(leg['odds']) for leg in (q,r['oppositeQuote']))
            model=r['model']
            for k,p in [('bookNoVigDecided',home/(home+away)),
                        ('modelDecided',model['cover']/(model['cover']+model['loss']))]:
                group[k].append(({'cover':p,'loss':1-p,'push':0.},y))
    return {g:{k:score(v) for k,v in x.items()} for g,x in groups.items()}


def latest(db, provider, day):
    row=db.execute('SELECT id,at,body FROM snapshots WHERE provider=? AND target=? ORDER BY id DESC LIMIT 1',
                   (provider,day)).fetchone()
    return (row[0],timestamp(row[1]),json.loads(row[2])) if row else (None,None,{})


def freeze(db,day,paths,clock=lambda:datetime.now(timezone.utc)):
    with db:
        db.execute('BEGIN IMMEDIATE')
        if latest(db,FORECAST,day)[0]:
            raise ValueError('Forecast already frozen for this slate')
        capture,captured_at,body=latest(db,'nfl-shadow',day)
        if not capture:
            raise ValueError('No saved pregame capture for this slate')
        # Training archives include final scores. Exclude the entire season being forecast.
        d=date.fromisoformat(day)
        season=d.year-int(d.month<3)
        rows=[r for r in training(paths) if r['season']<season]
        model=MarginModel(rows)
        now=clock()
        frozen=forecasts(capture,captured_at,body['rows'],model,now)
        if not frozen:
            raise ValueError('No eligible still-pregame quotes to forecast')
        artifact={'version':VERSION,'trainGames':len(rows),'trainingLastSeason':max(r['season'] for r in rows),
                  'trainingHash':sha256(json.dumps(rows,separators=(',',':')).encode()).hexdigest(),
                  'coefficients':model.weights,'sourceCaptureId':capture,'forecasts':frozen,'publishPicks':False}
        db.execute('INSERT INTO snapshots(provider,target,at,body) VALUES(?,?,?,?)',
                   (FORECAST,day,now.isoformat(),json.dumps(artifact,allow_nan=False)))
    return {'frozen':len(frozen),'sameCutoff':sum(r['inFreezeWindow'] for r in frozen),
            'trainingGames':len(rows),'publishPicks':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('phase',choices=('freeze','score'))
    p.add_argument('day',type=date.fromisoformat)
    p.add_argument('--db',type=Path,required=True)
    p.add_argument('--training',nargs='+')
    a=p.parse_args()
    day=a.day.isoformat()
    if a.phase=='freeze' and not a.training:
        p.error('freeze requires --training with schedule followed by team stat files')
    with sqlite3.connect(a.db.resolve().as_uri()+('?mode=rw' if a.phase=='freeze' else '?mode=ro'),uri=True) as db:
        if a.phase=='freeze':
            result=freeze(db,day,a.training)
        else:
            _,_,f=latest(db,FORECAST,day)
            _,_,g=latest(db,'nfl-shadow-grade',day)
            result={'frozen':len(f.get('forecasts',[])),
                    **summarize(f.get('forecasts',[]),g.get('grades',[])),'publishPicks':False}
    print(json.dumps(result))


if __name__=='__main__':
    main()
