"""Schedule-only view of independently observed migrated fixtures, not market data."""
import hashlib
import json
from collections import defaultdict
from datetime import timedelta
from zoneinfo import ZoneInfo

from .legacy_import import ARCHIVE
from .providers import timestamp

ET=ZoneInfo('America/New_York')
LEAGUES={'nfl','nba','ncaab'}
FRESH=timedelta(hours=12)

def _digest(v):
    # Exact legacy digest contract; do not substitute migration serialization.
    return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def _records(db, now):
    # Request-local only: an archive can change between requests, and freshness
    # depends on the assessment time.
    return db.cached_read(("legacy-schedule-records", now), lambda: _read_records(db, now))

def _read_records(db, now):
    with db.connect() as conn:
        # The immutable import names rows source:table:digest. A legacy
        # fixture cannot be visible unless a slate observation is fresh.
        # Fetch just that small subset before downloading the much larger
        # schedule observations, identities and revisions. Parse the source
        # timestamp using exactly the same UTC rules as _schedule_rows;
        # don't substitute the snapshot's ingestion time or compare strings.
        slates=conn.execute(db._sql("SELECT body FROM snapshots WHERE provider=? AND target LIKE ? ESCAPE '!'"),
                            (ARCHIVE,'readmodel:slate!_observations:%')).fetchall()
        if not _possibly_fresh_slate(slates, now):
            return defaultdict(list)
        rows=conn.execute(db._sql('SELECT body FROM snapshots WHERE provider=? AND target LIKE ?'),
                          (ARCHIVE,'readmodel:%')).fetchall()
        maps=conn.execute(db._sql('SELECT body FROM snapshots WHERE provider=? AND (target LIKE ? OR target LIKE ?)'),
                          (ARCHIVE,'odds-1330:identity:%','odds-1600:identity:%')).fetchall()
    results=defaultdict(list)
    for (body,) in rows+maps:
        data=json.loads(body)
        results[(data['source'],data['table'])].append(data['record'])
    return results

def _possibly_fresh_slate(rows, now):
    for (body,) in rows:
        try:
            payload=json.loads(body)
            if (payload['source'], payload['table']) != ('readmodel', 'slate_observations'):
                # Unexpected archive structure: preserve the original path.
                return True
            record=payload['record']
            if record['league'] not in LEAGUES:
                continue
            at=timestamp(record['observed_at'])
            if at and timedelta(0) <= now-at < FRESH:
                return True
        except (ValueError, TypeError, KeyError):
            # Do not treat malformed source data as proof the slate is expired.
            return True
    return False

def _schedule_rows(records, league, now, native_rows):
    if league not in LEAGUES:
        return []
    fixtures={}
    for r in records['readmodel','events']:
        e=json.loads(r['identity'])
        if e['eventId']!=r['event_id'] or e['league']!=league:
            continue
        if e['eventId'] in fixtures:
            raise ValueError('duplicate legacy fixture identity')
        fixtures[e['eventId']]=e
    latest={}
    end=now.astimezone(ET).date()+timedelta(days=7)
    for r in records['readmodel','slate_observations']:
        if r['league']!=league:continue
        at=timestamp(r['observed_at'])
        if not at or at>now:continue
        d=r['slate_date']
        if d<now.astimezone(ET).date().isoformat() or d>end.isoformat():continue
        if d not in latest or at>timestamp(latest[d]['observed_at']):
            latest[d]=r
    observations=defaultdict(list)
    for r in records['readmodel','schedule_observations']:
        if r['event_id'] in fixtures:
            observations[r['observed_at']].append(r)
    mappings=defaultdict(set)
    for label in ['odds-1330','odds-1600']:
        for r in records[label,'identity']:
            if r['league']==league:
                mappings[(r['fixture'],r['home'],r['away'],timestamp(r['kickoff']))].add(r['provider'])
    rows=[]
    for day,r in sorted(latest.items()):
        at=timestamp(r['observed_at'])
        if not timedelta(0)<=now-at<FRESH:
            continue
        s=json.loads(r['receipt'])
        if (s.get('status')!='complete' or s.get('excludedGames')!=0 or
            s.get('league')!=league or s.get('slateDate')!=day or s.get('observedAt')!=r['observed_at']):
            continue
        members=[]
        for sr in observations[r['observed_at']]:
            e=fixtures[sr['event_id']]
            tip=timestamp(e['kickoff'])
            if not tip or tip.astimezone(ET).date().isoformat()!=day:
                continue
            source=json.loads(sr['source'])
            if source!=s['source'] or _digest({'event':e,'observedAt':sr['observed_at'],'source':source})!=sr['digest']:
                members=[];break
            members.append(e)
        if (len(members)!=s['scheduledGames'] or len({e['eventId'] for e in members})!=len(members) or
            _digest({'slate':s,'fixtures':sorted(members,key=lambda e:e['eventId']),'excluded':[]})!=r['digest']):
            continue
        for e in members:
            tip=timestamp(e['kickoff'])
            if tip<=now:continue
            match_ids=mappings.get((e['sourceId'],e['home'],e['away'],tip),set())
            # Merge only a unique exact match with an actual native row and a canonical or verified provider id.
            candidates=[x for x in native_rows if not x.get('sample') and x.get('league')==league and
                       x.get('home')==e['home'] and x.get('away')==e['away'] and
                       timestamp(x.get('kickoff'))==tip and
                       (x.get('eventId')==e['eventId'] or len(match_ids)==1 and x.get('eventId') in match_ids)]
            if len(candidates)==1:
                continue
            rows.append({'decisionKey':'schedule:'+e['eventId'],'eventId':e['eventId'],
                         'sourceEventId':e['sourceId'],'league':league,'home':e['home'],'away':e['away'],
                         'kickoff':e['kickoff'],'savedAt':at.isoformat(),'sourceUrl':s['source']['url'],
                         'scheduleOnly':True,'scheduleObservedAt':at.isoformat(),'scheduleSourceDigest':r['digest'],
                         'scheduleExpiresAt':(at+FRESH).isoformat(),
                         'researchStatus':'not_evaluated','verdictLabel':'Not evaluated',
                         'researchStance':{'label':'Not evaluated','reason':'Schedule verified; current odds and analysis are unavailable.'},
                         'offers':[],'featuredOffer':None,'moves':[],'evidence':[],
                         'publishPicks':False,'recommendationsEnabled':False,'modelValidated':False,
                         'shadowLeanStatus':'not_evaluated','pick':None,
                         'gaps':['No current market assessment']})
    return sorted(rows,key=lambda row:(timestamp(row['kickoff']),row['eventId']))

def upcoming_schedule(db, league, now, native_rows=()):
    """Returns new schedule-only Game API rows, without modifying the DB.

    Caller combines with already composed native rows (never pass these rows
    through compose_decision). Schedule-only events expire after 12 hours
    since actual fixture proof. Missing or partial latest slate does not
    imply an empty schedule; the caller should display an unavailable status.
    """
    return _schedule_rows(_records(db,now),league,now,native_rows)

def schedule_game(db, league, event_id, now):
    return next((row for row in upcoming_schedule(db,league,now)
                 if row['eventId']==event_id),None)


def provider_schedule(db, league, now, native_rows=(), *, include_started=False):
    """Read actual worker-captured event metadata, not guaranteed official slate coverage."""
    if league not in LEAGUES:
        return []
    snap = db.latest('provider-events', league)
    at = timestamp((snap or {}).get('ingestedAt'))
    if not at or not timedelta(0) <= now-at < FRESH:
        return []
    data = snap['data']
    if (data.get('providerCoverageOnly') is not True or data.get('source') != 'The Odds API events'
            or data.get('sample') or not isinstance(data.get('events'), list)):
        return []
    end = now.astimezone(ET).date()+timedelta(days=7)
    rows = []
    for event in data['events']:
        if (not isinstance(event, dict) or event.get('sample')
                or not all(isinstance(event.get(k), str) and event[k] for k in ('eventId','home','away','kickoff'))
                or event['home'] == event['away']):
            continue
        tip=timestamp(event['kickoff'])
        if not tip or (not include_started and tip <= now) or tip.astimezone(ET).date() > end:
            continue
        if any(row.get('eventId') == event['eventId'] and row.get('league') == league and
               row.get('home') == event['home'] and row.get('away') == event['away'] and
               timestamp(row.get('kickoff')) == tip for row in native_rows):
            continue
        rows.append({**event, 'decisionKey':'provider-schedule:'+event['eventId'], 'league':league,
                     'savedAt':at.isoformat(),'scheduleOnly':True,'scheduleObservedAt':at.isoformat(),
                     'scheduleSource':'The Odds API events','scheduleExpiresAt':(at+FRESH).isoformat(),
                     'researchStatus':'not_evaluated','verdictLabel':'Not evaluated',
                     'researchStance':{'label':'Not evaluated','reason':'Fixture listed by the market data provider; no current assessment.'},
                     'offers':[],'featuredOffer':None,'moves':[],'evidence':[],
                     'publishPicks':False,'recommendationsEnabled':False,'modelValidated':False,
                     'shadowLeanStatus':'not_evaluated','pick':None,'gaps':['No current market assessment']})
    return rows
