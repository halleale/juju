"""Independent, best-effort ESPN schedule discovery; never creates market evidence.

The public scoreboard endpoint has no documented coverage SLA. A successful
response describes the observed slate, not proof that every scheduled game is
present. Failures leave the prior observation intact; no guessing fixtures.
"""
from datetime import timedelta
import json
import re
import unicodedata
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from .providers import ProviderError, timestamp

ET = ZoneInfo('America/New_York')
SPORTS = {'nfl': 'football/nfl', 'nba': 'basketball/nba', 'ncaab': 'basketball/mens-college-basketball'}
PROVIDER = 'public-scoreboard'
SOURCE = 'ESPN scoreboard'
TTL = timedelta(hours=6)
EXPIRES = timedelta(hours=12)
LIMIT = 500


def days(now):
    return [(now.astimezone(ET).date()+timedelta(days=i)).isoformat() for i in range(7)]


def target(league, day):
    return f'{league}:{day}'


def source_url(league, day):
    params = {'dates': day.replace('-', ''), 'limit': LIMIT}
    if league == 'ncaab':
        params['groups'] = 50  # Division I, not the default featured slate
    return 'https://site.api.espn.com/apis/site/v2/sports/'+SPORTS[league]+'/scoreboard?'+urlencode(params)


def parse(body, league, day):
    try:
        raw = json.loads(body)
        if SPORTS[league].split('/')[-1] not in {item.get('slug') for item in raw['leagues']}:
            raise ValueError('Scoreboard league mismatch')
        events = raw['events']
        if not isinstance(events, list) or len(events) >= LIMIT:
            raise ValueError('Scoreboard page incomplete')
        if not events and (raw.get('day') or {}).get('date') != day:
            raise ValueError('Empty scoreboard date unconfirmed')
        seen = set()
        rows = []
        for event in events:
            eid = event['id']
            if not isinstance(eid, str) or not re.fullmatch(r'\d{1,20}', eid) or eid in seen:
                raise ValueError('Duplicate or malformed event identity')
            seen.add(eid)
            if len(event['competitions']) != 1:
                raise ValueError('Ambiguous competition identity')
            comp = event['competitions'][0]
            status = comp['status']['type']
            if status.get('state') != 'pre' or status.get('name') != 'STATUS_SCHEDULED' or status.get('completed') is not False:
                continue
            tip = timestamp(comp['date'])
            if not tip or tip != timestamp(event['date']) or tip.astimezone(ET).date().isoformat() != day:
                raise ValueError('Scoreboard kickoff date mismatch')
            teams = comp['competitors']
            if len(teams) != 2 or {t['homeAway'] for t in teams} != {'home', 'away'}:
                raise ValueError('Scoreboard team identity ambiguous')
            sides = {t['homeAway']:t['team'] for t in teams}
            home, away = (sides[k]['displayName'] for k in ('home','away'))
            if not all(isinstance(t,str) and t.strip() for t in (home,away)) or home == away:
                raise ValueError('Missing team names')
            rows.append({'eventId':f'espn:{league}:{eid}', 'sourceEventId':eid,'home':home,'away':away,'kickoff':tip.isoformat()})
        return rows
    except (KeyError, TypeError, AttributeError, UnicodeError, ValueError) as exc:
        raise ProviderError('Public scoreboard response could not be verified.') from None


def collect_one(client, league):
    """At most one request per league per cycle; rotate through earliest stale day."""
    now = client.clock()
    for day in days(now):
        key = target(league, day)
        prior = client.store.latest(PROVIDER, key)
        at = timestamp((prior or {}).get('ingestedAt'))
        if at and timedelta(0) <= now-at < TTL:
            continue
        # Store a separate attempt marker so a failing endpoint cannot starve
        # tomorrow and later days on subsequent cycles.
        attempt = client.store.latest(PROVIDER+'-attempt', key)
        checked = timestamp((attempt or {}).get('ingestedAt'))
        if checked and timedelta(0) <= now-checked < timedelta(hours=2):
            continue
        url = source_url(league,day)
        client.store.save(PROVIDER+'-attempt',key,{'sourceUrl':url},now)
        body, _ = client.transport(url)
        games = parse(body,league,day)
        client.store.save(PROVIDER,key,{'source':SOURCE,'league':league,'day':day,'sourceUrl':url,'games':games},client.clock())
        return {'day':day,'status':'observed','scheduled':len(games)}
    return {'status':'cached_or_retry_delayed'}


def normalize(name):
    value = ''.join(c for c in unicodedata.normalize('NFKD',name.casefold()) if not unicodedata.combining(c))
    value = re.sub(r'[^a-z0-9]+',' ',value).strip()
    if value == 'la clippers':
        value = 'los angeles clippers'
    return value


def same_fixture(one,two):
    a,b = timestamp(one.get('kickoff')),timestamp(two.get('kickoff'))
    return bool(a and b and abs(a-b)<=timedelta(minutes=15) and all(
        isinstance(one.get(k),str) and isinstance(two.get(k),str) and normalize(one[k])==normalize(two[k])
        for k in ('home','away')))


def observed(db, league, now, native_rows=()):
    """Schedule-only rows from recent observations; exact ordered fixture join only."""
    rows=[]
    observed_days=[]
    seen=set()
    count=0
    matched=0
    keys=[target(league,day) for day in days(now)]
    db.prefetch_latest(PROVIDER, keys)
    for day,key in zip(days(now),keys):
        snap=db.latest(PROVIDER,key)
        at=timestamp((snap or {}).get('ingestedAt'))
        if not at or not timedelta(0)<=now-at<EXPIRES:
            continue
        data=snap['data']
        if data.get('source')!=SOURCE or data.get('day')!=day or data.get('league')!=league:
            continue
        observed_days.append(day)
        for event in data['games']:
            tip=timestamp(event['kickoff'])
            if not tip or tip<=now or event['eventId'] in seen:
                continue
            seen.add(event['eventId'])
            count+=1
            candidates=[r for r in native_rows if not r.get('sample') and r.get('league')==league and same_fixture(event,r)]
            if len(candidates)==1:
                matched+=1
                continue
            rows.append({**event,'league':league,'decisionKey':'public-schedule:'+event['eventId'],
                         'savedAt':at.isoformat(),'scheduleOnly':True,'scheduleObservedAt':at.isoformat(),
                         'scheduleSource':SOURCE,'sourceUrl':data['sourceUrl'],'scheduleExpiresAt':(at+EXPIRES).isoformat(),
                         'researchStatus':'not_evaluated','verdictLabel':'Not evaluated',
                         'researchStance':{'label':'Not evaluated','reason':'Listed by the schedule source; no matched current market assessment.'},
                         'offers':[],'featuredOffer':None,'moves':[],'evidence':[],'publishPicks':False,
                         'recommendationsEnabled':False,'modelValidated':False,'shadowLeanStatus':'not_evaluated','pick':None,
                         'gaps':['No matched current market assessment']})
    return rows, {'source':SOURCE,'observedDays':observed_days,'requestedDays':days(now),'observedUpcoming':count,
                  'matchedExisting':matched,'unmatchedScheduleOnly':len(rows),'completeCoverageVerified':False}
