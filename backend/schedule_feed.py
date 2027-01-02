"""Independent schedule discovery; never creates market evidence.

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
NBA_SOURCE = 'NBA official schedule'
TTL = timedelta(hours=6)
EXPIRES = timedelta(hours=12)
LIMIT = 500


class ScheduleFeedError(ProviderError):
    pass


def days(now):
    return [(now.astimezone(ET).date()+timedelta(days=i)).isoformat() for i in range(7)]


def target(league, day):
    return f'{league}:{day}'


def source_url(league, day):
    params = {'dates': day.replace('-', ''), 'limit': LIMIT}
    if league == 'ncaab':
        params['groups'] = 50  # Division I, not the default featured slate
    return 'https://site.api.espn.com/apis/site/v2/sports/'+SPORTS[league]+'/scoreboard?'+urlencode(params)


def parse(body, league, day, *, finals=False):
    try:
        raw = json.loads(body)
        if SPORTS[league].split('/')[-1] not in {item.get('slug') for item in raw['leagues']}:
            raise ScheduleFeedError('league_mismatch')
        events = raw['events']
        if not isinstance(events, list) or len(events) >= LIMIT:
            raise ScheduleFeedError('page_incomplete')
        if not events and (raw.get('day') or {}).get('date') != day:
            raise ScheduleFeedError('empty_date_unconfirmed')
        seen = set()
        rows = []
        for event in events:
            eid = event['id']
            if not isinstance(eid, str) or not re.fullmatch(r'\d{1,20}', eid) or eid in seen:
                raise ScheduleFeedError('event_identity_invalid')
            seen.add(eid)
            if len(event['competitions']) != 1:
                raise ScheduleFeedError('competition_identity_invalid')
            comp = event['competitions'][0]
            status = comp['status']['type']
            if finals:
                if (status.get('state') != 'post' or status.get('name') != 'STATUS_FINAL'
                        or status.get('completed') is not True or type(comp.get('neutralSite')) is not bool):
                    continue
            elif status.get('state') != 'pre' or status.get('name') != 'STATUS_SCHEDULED' or status.get('completed') is not False:
                continue
            tip = timestamp(comp['date'])
            if not tip or tip != timestamp(event['date']) or tip.astimezone(ET).date().isoformat() != day:
                raise ScheduleFeedError('kickoff_date_mismatch')
            teams = comp['competitors']
            if len(teams) != 2 or {t['homeAway'] for t in teams} != {'home', 'away'}:
                raise ScheduleFeedError('team_identity_invalid')
            sides = {t['homeAway']:t['team'] for t in teams}
            home, away = (sides[k]['displayName'] for k in ('home','away'))
            if not all(isinstance(t,str) and t.strip() for t in (home,away)) or home == away:
                raise ScheduleFeedError('team_names_missing')
            row = {'eventId':f'espn:{league}:{eid}', 'sourceEventId':eid,'home':home,'away':away,'kickoff':tip.isoformat()}
            if type(comp.get('neutralSite')) is bool:
                row['neutralSite'] = comp['neutralSite']
            if finals:
                scores = {t['homeAway']:str(t.get('score')) for t in teams}
                if not all(re.fullmatch(r'[0-9]{1,3}', v) and 0 < int(v) <= 250 for v in scores.values()):
                    continue
                if int(scores['home']) == int(scores['away']) or normalize(home) == normalize(away):
                    continue
                row.update(homeScore=int(scores['home']), awayScore=int(scores['away']))
            rows.append(row)
        return rows
    except ScheduleFeedError:
        raise
    except (KeyError, TypeError, AttributeError, UnicodeError, ValueError):
        raise ScheduleFeedError('response_shape_invalid') from None


def official_nba_rows(games):
    from .nba_injuries import TEAMS
    names = {code: name for name, code in TEAMS.items()}
    names['LAC'] = 'Los Angeles Clippers'
    return [{'eventId':f"nba:official:{g['gameId']}",'sourceEventId':g['gameId'],
             'home':names[g['home']], 'away':names[g['away']], 'kickoff':g['tip']}
            for g in games if g['status']==1]


def failure_reason(exc):
    """Only emit our fixed parser codes or sanitized HTTP status, never a body/URL."""
    if isinstance(exc, ScheduleFeedError):
        return str(exc)
    http = re.search(r'Provider returned HTTP (\d{3})', str(exc))
    return 'http_'+http.group(1) if http else 'transport_or_source_unavailable'

def collect_one(client, league):
    """At most one request per league per cycle; rotate through earliest stale day."""
    now = client.clock()
    source = NBA_SOURCE if league=='nba' else SOURCE
    for day in days(now):
        key = target(league, day)
        prior = client.store.latest(PROVIDER, key)
        at = timestamp((prior or {}).get('ingestedAt'))
        if at and timedelta(0) <= now-at < TTL and prior['data'].get('source')==source:
            continue
        # Store a separate attempt marker so a failing endpoint cannot starve
        # tomorrow and later days on subsequent cycles.
        url = 'https://www.nba.com/games?date='+day if league=='nba' else source_url(league,day)
        attempt = client.store.latest(PROVIDER+'-attempt', key)
        checked = timestamp((attempt or {}).get('ingestedAt'))
        if checked and timedelta(0) <= now-checked < timedelta(hours=2) and attempt['data'].get('sourceUrl')==url:
            continue
        client.store.save(PROVIDER+'-attempt',key,{'sourceUrl':url},now)
        if league=='nba':
            from .nba_schedule import collect_schedule
            games=official_nba_rows(collect_schedule(client.store,day,now,client.transport))
        else:
            body, _ = scoreboard_request(client, url)
            games = parse(body,league,day)
            if league == 'ncaab':
                _save_finals(client, league, day, body)
        client.store.save(PROVIDER,key,{'source':source,'league':league,'day':day,'sourceUrl':url,'games':games},client.clock())
        return {'day':day,'status':'observed','scheduled':len(games)}
    return {'status':'cached_or_retry_delayed'}


# Exact, full team labels observed across the two college feeds. Never
# expand every 'St' (Saint and State are both common).
_COLLEGE_NAMES = {
    'gardner webb runnin bulldogs': 'gardner webb bulldogs',
    'appalachian st mountaineers': 'app state mountaineers',
    'sam houston st bearkats': 'sam houston bearkats',
    'florida int l golden panthers': 'florida international panthers',
    'csu northridge matadors': 'cal state northridge matadors',
    'csu bakersfield roadrunners': 'cal state bakersfield roadrunners',
    'se missouri st redhawks': 'southeast missouri state redhawks',
    'csu fullerton titans': 'cal state fullerton titans',
    'n colorado bears': 'northern colorado bears',
    'long beach st 49ers': 'long beach state beach',
    'cal baptist lancers': 'california baptist lancers',
    'army knights': 'army black knights',
    'loyola md greyhounds': 'loyola maryland greyhounds',
    'boston univ terriers': 'boston university terriers',
    'american eagles': 'american university eagles',
    'fort wayne mastodons': 'purdue fort wayne mastodons',
    'iupui jaguars': 'iu indianapolis jaguars',
    'arkansas little rock trojans': 'little rock trojans',
    'loyola chi ramblers': 'loyola chicago ramblers',
    'gw revolutionaries': 'george washington revolutionaries',
    'tenn martin skyhawks': 'ut martin skyhawks',
    'lsu new orleans privateers': 'new orleans privateers',
    'texas a m cc islanders': 'texas a m corpus christi islanders',
    'liu sharks': 'long island university sharks',
    'albany great danes': 'ualbany great danes',
    'miss valley st delta devils': 'mississippi valley state delta devils',
    'seattle redhawks': 'seattle u redhawks',
    'mt st mary s mountaineers': 'mount st mary s mountaineers',
    'prairie view panthers': 'prairie view a m panthers',
    **{team: team.replace(' st ', ' state ') for team in (
        'georgia st panthers', 'arkansas st red wolves', 'missouri st bears',
        'montana st bobcats', 'portland st vikings', 'new mexico st aggies',
        'sacramento st hornets', 'jacksonville st gamecocks', 'kennesaw st owls',
        'wichita st shockers', 'tennessee st tigers',
        'oklahoma st cowboys', 'coppin st eagles', 'delaware st hornets',
        'florida st seminoles', 'south carolina st bulldogs', 'indiana st sycamores',
        'norfolk st spartans', 'northwestern st demons', 'alcorn st braves',
        'chicago st cougars', 'illinois st redbirds', 'kansas st wildcats',
        'michigan st spartans', 'murray st racers', 'morgan st bears',
        'arizona st sun devils', 'fresno st bulldogs', 'south dakota st jackrabbits',
        'east tennessee st buccaneers', 'youngstown st penguins', 'cleveland st vikings',
        'wright st raiders', 'colorado st rams', 'morehead st eagles', 'san diego st aztecs')},
}


def normalize(name):
    value = ''.join(c for c in unicodedata.normalize('NFKD',name.casefold()) if not unicodedata.combining(c))
    value = re.sub(r'[^a-z0-9]+',' ',value).strip()
    if value == 'la clippers':
        value = 'los angeles clippers'
    return _COLLEGE_NAMES.get(value, value)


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
    sources=set()
    keys=[target(league,day) for day in days(now)]
    db.prefetch_latest(PROVIDER, keys)
    if league=='nba':
        db.prefetch_latest('nba-official-schedule',days(now))
    for day,key in zip(days(now),keys):
        snap=db.latest(PROVIDER,key)
        at=timestamp((snap or {}).get('ingestedAt'))
        # Reuse existing first-party NBA observations immediately, without
        # another network request. Never fabricate names from unknown codes.
        if league=='nba':
            official=db.latest('nba-official-schedule',day)
            official_at=timestamp((official or {}).get('ingestedAt'))
            if official_at and timedelta(0)<=now-official_at<EXPIRES and (not at or official_at>at):
                try:
                    games=official_nba_rows(official['data']['games'])
                except (KeyError,TypeError,ValueError):
                    pass
                else:
                    snap={'ingestedAt':official_at.isoformat(),'data':{'source':NBA_SOURCE,'league':league,'day':day,'sourceUrl':'https://www.nba.com/games?date='+day,'games':games}}
                    at=official_at
        if not at or not timedelta(0)<=now-at<EXPIRES:
            continue
        data=snap['data']
        if data.get('source') not in ({SOURCE,NBA_SOURCE} if league=='nba' else {SOURCE}) or data.get('day')!=day or data.get('league')!=league:
            continue
        observed_days.append(day)
        sources.add(data['source'])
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
                         'scheduleSource':data['source'],'sourceUrl':data['sourceUrl'],'scheduleExpiresAt':(at+EXPIRES).isoformat(),
                         'researchStatus':'not_evaluated','verdictLabel':'Not evaluated',
                         'researchStance':{'label':'Not evaluated','reason':'Listed by the schedule source; no matched current market assessment.'},
                         'offers':[],'featuredOffer':None,'moves':[],'evidence':[],'publishPicks':False,
                         'recommendationsEnabled':False,'modelValidated':False,'shadowLeanStatus':'not_evaluated','pick':None,
                         'gaps':['No matched current market assessment']})
    return rows, {'source':', '.join(sorted(sources)) or (NBA_SOURCE if league=='nba' else SOURCE),'observedDays':observed_days,'requestedDays':days(now),'observedUpcoming':count,
                  'matchedExisting':matched,'unmatchedScheduleOnly':len(rows),'completeCoverageVerified':False}


def _save_finals(client, league, day, body):
    """Reuse the existing response without marking an unfinished day as complete."""
    now = client.clock()
    if day != now.astimezone(ET).date().isoformat():
        return
    try:
        games = parse(body, league, day, finals=True)
    except ScheduleFeedError:
        return  # Bad final data must not suppress a valid pregame schedule.
    games = [g for g in games if timestamp(g['kickoff']) < now]
    if not games:
        return
    provider = 'intraday-finals-' + league
    data = dict(ok=True, day=day, sourceUrl=source_url(league, day), games=games)
    previous = client.store.latest(provider, day)
    if not previous or previous['data'] != data:
        client.store.save(provider, day, data, now)


def collect_sites(client, league):
    """Read today's explicit court designations without changing NBA schedule authority."""
    now = client.clock()
    day = days(now)[0]
    key = target(league, day)
    previous = client.store.latest('basketball-sites', key)
    checked = timestamp((previous or {}).get('ingestedAt'))
    if checked and timedelta(0) <= now - checked < timedelta(hours=3):
        return 'cached'
    url = source_url(league, day)
    # Discovery just fetched this same ESPN response. Reuse its original
    # observation time so a cache hit cannot extend the evidence lifetime.
    if league == 'ncaab':
        schedule = client.store.latest(PROVIDER, key)
        observed_at = timestamp((schedule or {}).get('ingestedAt'))
        data = (schedule or {}).get('data') or {}
        if (observed_at and timedelta(0) <= now-observed_at < timedelta(hours=3)
                and (not checked or checked < observed_at)
                and data.get('league') == league and data.get('day') == day
                and data.get('source') == SOURCE and data.get('sourceUrl') == url
                and isinstance(data.get('games'), list)):
            client.store.save('basketball-sites', key, {'games': data['games'], 'sourceUrl': url}, observed_at)
            return 'observed'
    body, _ = scoreboard_request(client, url)
    rows = parse(body, league, day)
    _save_finals(client, league, day, body)
    client.store.save('basketball-sites', key, {'games': rows, 'sourceUrl': url}, client.clock())
    return 'observed'


def _scheduled_site(reader, row, cutoff):
    """Use a verified hoopR schedule only for private forecasts."""
    from .season_archive import url
    league = row['league']
    prior = (row.get('basketballResearch') or {}).get('neutralSite') or {}
    if (not reader or row.get('sample') or row.get('scheduleChanged')
            or prior.get('status') in ('conflict', 'verified')):
        return None
    snaps = reader.asof(league+'-ratings', league, cutoff, 2)
    if not snaps:
        return None
    snap = snaps[0]
    data = snap['data']
    seen, stored = timestamp(data.get('observedAt')), timestamp(snap['ingestedAt'])
    rev, digest = data.get('revision'), data.get('scheduleDigest')
    if (not seen or not stored or not cutoff-timedelta(days=1) < seen <= stored <= cutoff
            or data.get('rolling') is not True or data.get('contextVersion') != 4
            or not re.fullmatch('[0-9a-f]{40}', str(rev)) or not re.fullmatch('[0-9a-f]{64}', str(digest))
            or data.get('scheduleUrl') != url(league, rev)
            or any(s['data'] != data for s in snaps[1:] if timestamp(s['ingestedAt']) == stored)):
        return None
    sites = data.get('scheduledSites')
    if not isinstance(sites, list) or not all(isinstance(g, dict) for g in sites):
        return None
    matches = [g for g in sites if same_fixture(g, row)]
    if len(matches) != 1:
        return None
    game = matches[0]
    event = game.get('sourceEventId')
    if (not re.fullmatch('[1-9][0-9]*', str(event)) or game.get('eventId') != f'espn:{league}:{event}'
            or type(game.get('neutralSite')) is not bool or timestamp(game['kickoff']) <= cutoff):
        return None
    return dict(status='verified', site='neutral' if game['neutralSite'] else 'home',
                sourceUrl=data['scheduleUrl'], sourceEventId=event, observedAt=seen.isoformat(),
                scheduledAt=game['kickoff'], snapshotId=snap['snapshotId'], scheduleDigest=digest)


def court(db, row, cutoff, *, reader=None):
    """Join venue metadata only. Never translate event IDs, prices or outcomes."""
    league, tip = row.get('league'), timestamp(row.get('kickoff'))
    if not tip or league not in ('nba','ncaab') or not cutoff or tip <= cutoff:
        return None
    day = tip.astimezone(ET).date().isoformat()
    snap = db.latest('basketball-sites', target(league,day))
    at = timestamp((snap or {}).get('ingestedAt'))
    url = source_url(league,day)
    if not snap:
        return _scheduled_site(reader, row, cutoff)
    if not at or at > cutoff or snap['data'].get('sample') or snap['data'].get('sourceUrl') != url:
        return None
    matched = [g for g in snap['data'].get('games',[]) if same_fixture(g,row)]
    if cutoff-at >= EXPIRES:
        fallback = _scheduled_site(reader, row, cutoff)
        if matched and fallback:
            # An expired report cannot verify a site, but a contradiction warrants review.
            if (len(matched) != 1 or matched[0].get('sourceEventId') != fallback['sourceEventId']
                    or matched[0].get('neutralSite') is not (fallback['site'] == 'neutral')):
                return None
        return fallback
    if not matched and reader:
        # A fresh report listing either team could indicate a schedule change.
        teams = {normalize(row[k]) for k in ('home', 'away')}
        if not any(normalize(g.get(k) or '') in teams for g in snap['data'].get('games', []) for k in ('home','away')):
            return _scheduled_site(reader, row, cutoff)
    if len(matched) != 1 or type(matched[0].get('neutralSite')) is not bool:
        return None
    game = matched[0]
    if not game.get('sourceEventId') or game.get('eventId') != f"espn:{league}:{game['sourceEventId']}":
        return None
    return dict(status='verified',site='neutral' if game['neutralSite'] else 'home',
                sourceUrl=url,sourceEventId=game['sourceEventId'],observedAt=at.isoformat(),
                scheduledAt=game['kickoff'],snapshotId=snap['snapshotId'])


def scoreboard_hold(client):
    """Share a denial cooldown across the ESPN scoreboard consumers."""
    snap = client.store.latest('scoreboard-hold', 'espn')
    if snap:
        until = timestamp(snap['ingestedAt']) + timedelta(hours=2)
        if client.clock() < until:
            return until.isoformat()
    return None


def scoreboard_request(client, url):
    if scoreboard_hold(client):
        raise ScheduleFeedError('access_cooldown')
    try:
        return client.transport(url)
    except ProviderError as exc:
        reason = failure_reason(exc)
        if reason in ('http_401','http_403','http_429'):
            client.store.save('scoreboard-hold','espn',dict(reason=reason),client.clock())
        raise
