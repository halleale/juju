"""Private early basketball forecasts. Never eligible for the T-60 experiment."""
from collections import Counter, defaultdict
from datetime import timedelta

from .basketball_shadow_margin import CONFIG, basketball_forecast
from .fixture_coverage import conflicting, identity
from .historical_finals import as_of_finals
from .pregame_features import BOOK_ORDER, _pairs, same_game, Reader
from .providers import timestamp
from .schedule_feed import court

PROVIDER = 'private-early-forecast-'
LOW,HIGH = timedelta(minutes=90),timedelta(minutes=105)


def capture(client,upcoming):
    db,now = client.store,client.clock()
    candidates = defaultdict(list)
    counts = Counter()
    conflicts = conflicting(upcoming)
    for r in upcoming:
        tip = timestamp(r.get('kickoff'))
        if (r.get('league') in CONFIG and tip and LOW<=tip-now<=HIGH and identity(r) not in conflicts
                and r.get('eventId') and not any(r.get(k) for k in ('sample','scheduleOnly','scheduleChanged'))):
            candidates[r['league']].append(r)
    for league,rows in candidates.items():
        snap = db.latest('odds',league+':spreads')
        at = timestamp((snap or {}).get('ingestedAt'))
        if not at or at>now or snap['data'].get('sample'):
            counts['noScan']+=len(rows)
            continue
        quotes = defaultdict(list)
        for q in snap['data'].get('quotes',[]):
            if not q.get('sample'):
                quotes[q.get('eventId')].append(q)
        reader = Reader(db, league)
        finals = None
        for row in rows:
            event = row['eventId']
            if db.latest(PROVIDER+league,event):
                continue
            tip = timestamp(row['kickoff'])
            pairs = _pairs(quotes[event],row,now)
            pair = next((pairs[b] for b in BOOK_ORDER if b in pairs),None)
            if not pair or tip-at>HIGH or any(timestamp(q['providerUpdatedAt'])>at for q in pair[:2]):
                counts['noPair']+=1
                continue
            site = court(db,row,at,reader=reader)
            saved = (row.get('basketballResearch') or {}).get('neutralSite') or {}
            if saved.get('status')=='verified':
                if site and site['site']!=saved.get('site'):
                    counts['siteConflict']+=1
                    continue
                site = site or saved
            # An official tip earlier than the market's also has to qualify.
            scheduled = timestamp((site or {}).get('scheduledAt') or row.get('researchCutoff'))
            if scheduled and scheduled<tip:
                tip = scheduled
            if tip-now < LOW:
                counts['outsideWindow'] += 1
                continue
            observed = timestamp((site or {}).get('observedAt'))
            if (not observed or observed>at or site.get('site') not in ('home','neutral')
                    or not str(site.get('sourceUrl')).startswith('https://')):
                counts['noSite']+=1
                continue
            if finals is None:
                finals,_ = as_of_finals(db,league,at,CONFIG[league][0])
            home,away,market = pair
            forecast = basketball_forecast(league,row['home'],row['away'],at,home['line'],finals,
                                           neutral=site['site']=='neutral')
            if not forecast:
                counts['noHistory']+=1
                continue
            frozen = client.clock()
            if not LOW<=tip-frozen<=tip-at<=HIGH or home['bookKey'] not in _pairs(quotes[event],row,frozen):
                counts['expired']+=1
                continue
            result = {k:row[k] for k in ('league','eventId','kickoff','home','away')}
            result.update(protocol='early-90-105-v1',snapshotId=snap['snapshotId'],capturedAt=at.isoformat(),
                          frozenAt=frozen.isoformat(),bookKey=home['bookKey'],homeLine=home['line'],
                          homeOdds=home['odds'],awayOdds=away['odds'],marketHomeGivenNoPush=market,
                          homeDistribution=forecast['model'],neutralSite=site,recommendationsEnabled=False)
            db.save(PROVIDER+league,event,result,frozen)
            counts['saved']+=1
    return dict(counts)


def gaps(db,rows):
    counts = Counter()
    for r in rows:
        if r.get('league') not in CONFIG:
            continue
        if r.get('fixtureSource')=='public_scoreboard' and r.get('status')=='not_evaluated':
            counts['scheduleOnly']+=1
        if r.get('reason')!='cutoff_window_missed':
            continue
        counts['late']+=1
        snap = db.latest(PROVIDER+r['league'],r['eventId'])
        if snap and same_game(snap['data'],r):
            counts['lateWithEarlyForecast']+=1
    return dict(counts)
