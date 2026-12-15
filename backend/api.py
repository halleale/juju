import os
import re
import secrets
from datetime import timedelta
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from .analysis import analysis, holdouts
from .briefing import public_findings
from .nba_injuries import for_game as nba_injuries_for_game
from .providers import quote_status, timestamp
from .store import Store, utcnow

app = FastAPI(title='juju research', version='0.1.0')
TOKEN_PATTERN=re.compile(r'[A-Za-z0-9_-]{32,128}',re.ASCII)


@app.middleware('http')
async def protect_research(request: Request, call_next):
    # The liveness probe reveals no config or market data.
    if request.url.path=='/health' and request.method=='GET':
        return await call_next(request)
    token=os.getenv('JUJU_RESEARCH_SERVICE_TOKEN','')
    local_dev=(not token and os.getenv('RESEARCH_ALLOW_LOOPBACK_DEV')=='1'
               and request.client and request.client.host in {'127.0.0.1','::1'}
               and not any(h in request.headers for h in
                           ('forwarded','x-forwarded-for','x-real-ip','x-forwarded-host','x-forwarded-proto')))
    if not local_dev:
        if not TOKEN_PATTERN.fullmatch(token):
            return JSONResponse({'detail':'Research access is not configured.'},503,
                                headers={'Cache-Control':'no-store'})
        scheme,_,presented=request.headers.get('authorization','').partition(' ')
        if (scheme.lower()!='bearer' or not TOKEN_PATTERN.fullmatch(presented)
            or not secrets.compare_digest(token,presented)):
            return JSONResponse({'detail':'Authentication required.'},401,
                                headers={'WWW-Authenticate':'Bearer','Cache-Control':'no-store'})
    response=await call_next(request)
    response.headers['Cache-Control']='no-store'
    return response


app.add_middleware(CORSMiddleware,
    allow_origins=os.getenv('RESEARCH_CORS_ORIGINS','http://localhost:8081,http://127.0.0.1:8081').split(','),
    allow_methods=['GET'],allow_headers=['Authorization','Content-Type'])


def store():
    return Store(os.getenv('RESEARCH_DB_PATH', '.data/research.sqlite'))


@app.get('/health')
def health():
    return {'status': 'ok', 'recommendationsEnabled': False}


@app.get('/v1/providers')
def providers():
    db = store()
    return {'monthlyBudgetUsd': 100, 'billingEnforced': False, 'recommendationsEnabled': False, 'providers': [
        {'id': 'odds', 'name': 'The Odds API', 'configured': bool(os.getenv('ODDS_API_KEY')), 'leagues': ['nfl', 'ncaaf', 'nba', 'ncaab'], 'dailyLimit': int(os.getenv('ODDS_DAILY_CREDIT_LIMIT', '30')), 'monthlyLimit': int(os.getenv('ODDS_MONTHLY_CREDIT_LIMIT', '450')), **db.usage('odds', utcnow())},
        {'id': 'cfbd', 'name': 'CollegeFootballData', 'configured': bool(os.getenv('CFBD_API_KEY')), 'leagues': ['ncaaf'], 'dailyLimit': int(os.getenv('CFBD_DAILY_REQUEST_LIMIT', '10')), 'monthlyLimit': int(os.getenv('CFBD_MONTHLY_REQUEST_LIMIT', '50')), **db.usage('cfbd', utcnow())},
        {'id': 'nflverse', 'name': 'nflverse schedules/results', 'configured': True, 'leagues': ['nfl'], 'dailyLimit': 1, 'monthlyLimit': 31, **db.usage('nflverse', utcnow())},
    ]}


@app.get('/v1/slate')
def slate(league: Literal['nfl', 'ncaaf', 'nba', 'ncaab'] = 'nfl', market: Literal['all', 'spreads', 'totals'] = 'all'):
    target = league if market == 'all' else f'{league}:{market}'
    db = store()
    snaps = db.recent('odds',target,limit=24 if market!='all' else 1)
    snapshot = snaps[0] if snaps else None
    if not snapshot:
        return {'league': league, 'status': 'unavailable', 'quotes': [], 'recommendationsEnabled': False, 'message': 'No provider snapshot has been collected. No sample quotes are substituted.'}
    now = utcnow()
    quotes = [{**q, 'status': quote_status(q, now)} for q in snapshot['data']['quotes'] if market == 'all' or q['market'] == ('Spread' if market == 'spreads' else 'Total')]
    findings=public_findings(db,snapshot,now) if market!='all' else []
    leads=holdouts(snaps,now) if market!='all' else []
    flags={r['eventId'] for r in leads}|{row['eventId'] for row in findings if row['moves']}
    context_previews=[]
    nba_context=db.latest('nba-official','injuries') if league=='nba' and flags else None
    examined=set()
    for q in quotes:
        event=q['eventId']
        if event not in flags or event in examined or q['status']!='current':
            continue
        examined.add(event)
        if len(examined)>12:
            break
        value=db.latest('verified-context',f'{league}:{event}')
        relevant={'availability','rest','venue'} | ({'weather'} if league=='nfl' and market=='totals' else set())
        notes=[]
        if value and value['data']['kickoff']==q['kickoff'] and value['data']['teams']==[q['away'],q['home']]:
            notes = [e for e in value['data']['entries'] if e['kind'] in relevant and timestamp(e['observedAt'])<=now<timestamp(e['validThrough'])]
        if nba_context:
            official=nba_injuries_for_game(nba_context['data'],q,now)
            if official:
                notes=[e for e in notes if e['kind']!='availability']+official
        notes.sort(key=lambda e:('availability','weather','rest','venue').index(e['kind']))
        if notes:
            note=notes[0]
            context_previews.append({'eventId':event,'kinds':sorted({e['kind'] for e in notes}),
                **{k:note[k] for k in ('title','detail','url','observedAt','validThrough')}})
    return {'league': league, 'status': 'available' if quotes else 'empty', 'marketScope': market, 'snapshotId': snapshot['snapshotId'], 'ingestedAt': snapshot['ingestedAt'], 'quotes': quotes, 'holdouts': leads, 'findings': findings, 'contextPreviews':context_previews, 'recommendationsEnabled': False, 'message': 'Provider research only. No validated model probabilities or recommendations.'}


@app.get('/v1/research')
def research(league: Literal['nfl', 'ncaaf'], year: int, week: int = 1):
    snapshot = store().latest('cfbd', f'{year}-{week}') if league == 'ncaaf' else store().latest('nflverse', str(year))
    return {'league': league, 'status': 'available' if snapshot else 'unavailable', 'snapshot': snapshot, 'historicalAvailabilityVerified': False, 'recommendationsEnabled': False}


@app.get('/v1/game-analysis')
def game_analysis(event: str, league: Literal['nfl', 'nba', 'ncaab'] = 'nfl',
                  market: Literal['spreads', 'totals'] = 'spreads'):
    db = store()
    snapshots = db.recent('odds', f'{league}:{market}')
    context = db.latest('verified-context', f'{league}:{event}')
    candidate = next((q for q in snapshots[0]['data']['quotes'] if q['eventId']==event),None) if snapshots else None
    entries = []
    if context and candidate and [candidate['away'],candidate['home']]==context['data']['teams'] and candidate['kickoff']==context['data']['kickoff']:
        entries = [row for row in context['data']['entries'] if row['market'] in (None,market)]
    now=utcnow()
    if candidate and league == 'nba':
        nba=db.latest('nba-official','injuries')
        official=nba_injuries_for_game(nba['data'] if nba else None,candidate,now)
        if official:
            entries=[e for e in entries if e['kind']!='availability']+official
    if candidate and league == 'nfl':
        for snap in snapshots:
            observed=timestamp(snap['ingestedAt'])
            if not observed or now-observed>timedelta(minutes=16):
                break
            found=next((row['injuries'] for row in (db.briefing(snap['snapshotId']) or []) if row['eventId']==event and
                        row['kickoff']==candidate['kickoff'] and row['injuries'] and row['injuries']['entries']),None)
            if found:
                at=timestamp(found['checkedAt']);ko=timestamp(candidate['kickoff'])
                if at and ko and at<=now<min(at+timedelta(minutes=15),ko):
                    entries=entries+[{'kind':'availability','title':'Official NFL injury report',
                        'detail':f"{row['player']} ({row['team']}) · {row['status']}.",
                        'url':'https://www.nfl.com/injuries/','observedAt':at.isoformat(),
                        'validThrough':min(at+timedelta(minutes=15),ko).isoformat()} for row in found['entries']]
                break
    result=analysis(snapshots,event,now,entries)
    return {'league': league, 'market':market, 'eventId':event, 'recommendationsEnabled':False, **result}
