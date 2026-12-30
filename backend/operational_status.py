"""Read-only deployment and budget diagnostics; never query a data provider."""
from datetime import timedelta
from .providers import timestamp
from .odds_config import daily_credit_limit, monthly_credit_limit
from .collection_control import period_contains


def recurring_interval(value):
    return type(value) is int and 30 <= value <= 3600


def worker_health(db, now):
    snap = db.latest('scheduler-receipt','worker')
    data = (snap or {}).get('data') or {}
    at = timestamp((snap or {}).get('ingestedAt'))
    finished = timestamp(data.get('finishedAt'))
    interval = data.get('intervalHintSeconds')
    execution = data.get('executionMode')
    limit = max(900, interval*3) if recurring_interval(interval) else 900
    # Flag a missed half-hour cron after a 10-minute completion allowance.
    # Anchor to start, so a slow prior job cannot hide a missing dispatch.
    started = timestamp(data.get('startedAt'))
    # Legacy receipts lack start times. Keep their original heartbeat policy.
    if execution == 'cron' and interval == 1800 and started and finished and started <= finished:
        limit = max(0, interval + 600 - (finished-started).total_seconds())
    age = (now-finished).total_seconds() if finished else None
    if not snap:
        state = 'not_run'
    elif not at or not finished or not finished <= at <= now:
        state = 'invalid_receipt'
    elif age > limit:
        state = 'stale'
    elif data.get('validationStatus')=='failed':
        state = 'failed'
    elif execution == 'manual' or not recurring_interval(interval):
        state = 'one_shot' if execution == 'manual' or type(interval) is int and interval == 0 else 'cadence_unverified'
    elif execution not in (None, 'continuous', 'cron') or (execution == 'cron' and interval < 300):
        state = 'cadence_unverified'
    elif data.get('status')=='ok':
        state = 'running'
    elif (data.get('validationStatus')=='ok' and (
          (data.get('status')=='held' and data.get('mode')=='provider_held')
          or (data.get('status')=='budget_blocked' and data.get('mode')=='live'))):
        state = 'running_collection_held'
    else:
        state = 'failed'
    window = data.get('researchWindowMinutes')
    if state != 'running' or data.get('mode') != 'live' or type(window) is not int or window not in (110, 165):
        window = None
    return {'researchWindowMinutes': window, 'state':state, 'healthy':state in ('running','running_collection_held'),
            'lastFinishedAt':finished.isoformat() if finished else None,
            'ageSeconds':age,'maxAgeSeconds':limit,
            'intervalSeconds':interval if recurring_interval(interval) else None, 'executionMode':execution,
            'collectionHeld':state=='running_collection_held' or data.get('mode')=='saved_replay'}


def research_window(health):
    if market_update_status(health) != 'scheduled':
        return None
    return health.get('researchWindowMinutes')


def market_update_status(health):
    """Public availability only. A running worker does not imply fresh quotes."""
    if not health['healthy']:
        return 'unavailable'
    return 'paused' if health['collectionHeld'] else 'scheduled'


def collection_health(db, now, worker):
    """Check the last two due refreshes per league, without provider I/O."""
    status = market_update_status(worker)
    cycles = [item['data'] for item in db.recent('scheduler-receipt', 'worker', 12)]
    leagues = {}
    for league in ('nfl', 'nba', 'ncaab'):
        snap = db.latest('odds', f'{league}:spreads')
        at = timestamp((snap or {}).get('ingestedAt'))
        if at and (at > now or snap['data'].get('sample')):
            at = None
        checks, good = [], None
        for cycle in cycles:
            if cycle.get('mode') != 'live' or cycle.get('status') != 'ok':
                break
            coverage = ((cycle.get('leagues') or {}).get(league) or {}).get('coverage') or {}
            check = coverage.get('refreshCheck') or coverage.get('marketSnapshotStatus')
            if check == 'fresh_snapshot':
                continue
            if check in ('no_upcoming_games', 'unchecked', None):
                break
            checks.append(check)
            if check == 'refreshed':
                good = timestamp(coverage.get('marketSnapshotAt'))
                if good and good > now:
                    good = None
                break
        failures = ('refresh_failed', 'no_new_scan', 'no_current_pregame_spread', 'schedule_unavailable')
        failed = len(checks) >= 2 and all(c in failures for c in checks[:2])
        leagues[league] = {'lastScanAt': at.isoformat() if at else None,
                           'ageSeconds': int((now - at).total_seconds()) if at else None,
                           'recentChecks': checks[:2], 'repeatedFailure': failed,
                           'lastSuccessfulRefreshAt': good.isoformat() if good else None,
                           'successfulRefreshAgeSeconds': int((now - good).total_seconds()) if good else None}
    # Independently flag two
    # absent cron receipts after five minutes of startup/completion grace.
    overdue = bool(worker['executionMode'] == 'cron' and worker['intervalSeconds']
                   and worker['ageSeconds'] is not None
                   and worker['ageSeconds'] > 2 * worker['intervalSeconds'] + 300)
    return {'status': status, 'leagues': leagues, 'cronReceiptsOverdue': overdue,
            'healthy': status == 'scheduled' and not overdue
                       and not any(v['repeatedFailure'] for v in leagues.values())}


def budget_health(db, now):
    """Distinguish local reservations, reconciled external usage and unknown costs."""
    usage = db.usage('odds',now)
    daily,monthly = daily_credit_limit(),monthly_credit_limit()
    with db.connect() as conn:
        odds = conn.execute("SELECT state,expected_used,quota_limit,period FROM provider_control WHERE provider='odds'").fetchone()
        pending = conn.execute("SELECT COUNT(*) FROM provider_claims WHERE state='pending'").fetchone()[0]
        ai = conn.execute('SELECT state,opening_micros,cap_micros,expires_at FROM ai_budget_control WHERE id=1').fetchone()
        external = bool(conn.execute('SELECT 1 FROM ai_research_claims WHERE reserved_micros=0 LIMIT 1').fetchone())
        ai_pending, accounted = conn.execute("SELECT COALESCE(SUM(CASE WHEN state='pending' THEN 1 ELSE 0 END),0),COALESCE(SUM(accounted_micros),0) FROM ai_research_claims").fetchone()
    valid_odds = bool(odds and period_contains(odds[3],now) and 0<=odds[1]<=odds[2])
    valid_ai = bool(ai and (external or (timestamp(ai[3]) and now<timestamp(ai[3]) and 0<=ai[1]<=ai[2])))
    alerts = []
    if pending or ai_pending:
        alerts.append({'kind':'budget_reconciliation','detail':'A provider request is awaiting reconciliation; acquisition must remain held.'})
    if daily>0 and usage['dailyReservedCredits']>=daily*.8 or monthly>0 and usage['monthlyReservedCredits']>=monthly*.8:
        alerts.append({'kind':'odds_budget','detail':'Odds credit reservations have reached at least 80% of a local limit.'})
    if valid_odds and odds[1]>=odds[2]*.8:
        alerts.append({'kind':'odds_budget','detail':'The reconciled provider period is at least 80% used.'})
    if valid_ai and not external and ai[1]+accounted>=ai[2]*.8:
        alerts.append({'kind':'ai_budget','detail':'Accounted AI spending has reached at least 80% of the authorized cap.'})
    return {'odds':{**usage,'dailyLimit':daily,'monthlyLimit':monthly,'pendingClaims':pending,
                    'ledgerState':odds[0] if valid_odds else 'unverified',
                    'reconciledUsed':odds[1] if valid_odds else None,
                    'reconciledLimit':odds[2] if valid_odds else None},
            'ai':{'ledgerState':('provider_managed' if external and ai[0]=='enabled' else ai[0]) if valid_ai else 'unverified','pendingClaims':ai_pending,
                  'accountedMicros':ai[1]+accounted if valid_ai and not external else None,
                  'capMicros':ai[2] if valid_ai and not external else None},
            'railwayBilling':'not_connected','supabaseBilling':'not_connected','alerts':alerts}


def archive_inventory(db):
    """Archive presence is not a claim of current, eligible or independently verified data."""
    with db.connect() as conn:
        rows = conn.execute('SELECT provider,COUNT(*) FROM snapshots GROUP BY provider ORDER BY provider').fetchall()
    providers = {k:v for k,v in rows}
    return {'totalSnapshots':sum(providers.values()),'archivalSnapshots':providers.get('legacy-audit-v1',0),
            'nativeOddsSnapshots':providers.get('odds',0),
            'nativeFinalSnapshots':providers.get('odds-finals',0),
            'prospectiveRegistrations':sum(n for k,n in rows if k in ('agent-validation-nfl','agent-validation-nba','agent-validation-ncaab')),
            'trainingReady':False,'basis':'stored_receipt_counts_not_independent_validation'}


def pregame_alerts(db,now):
    alerts = []
    LEAGUES = ('nfl','nba','ncaab')
    # Only inspect observed upcoming games, not assumed schedules.
    from .fixture_coverage import known_rows, report as fixture_report
    for league in LEAGUES:
        known = known_rows(db,league,now)
        near = any(timedelta(0)<timestamp(g['kickoff'])-now<=timedelta(hours=2)
                   for g in known if timestamp(g.get('kickoff')))
        if near:
            market = db.latest('odds',f'{league}:spreads')
            seen = timestamp((market or {}).get('ingestedAt'))
            if not seen or not timedelta(0)<=now-seen<=timedelta(minutes=10) or market['data'].get('sample'):
                alerts.append({'kind':'pregame_odds','league':league,'detail':'Observed upcoming game has no spread snapshot within 10 minutes.'})
            if league=='nba':
                injuries = db.latest('nba-official','injuries')
                published = timestamp((injuries or {}).get('data',{}).get('publishedAt'))
                stored = timestamp((injuries or {}).get('ingestedAt'))
                if not published or not stored or not published<=stored<=now or now-published>=timedelta(hours=1):
                    alerts.append({'kind':'pregame_injuries','league':league,'detail':'Current official NBA injury report is missing or stale.'})
        fixture = fixture_report(db,league,now,days=1)
        missed = set()
        for item in db.recent(f'agent-validation-{league}',limit=1024):
            r = item['data']; tip = timestamp(r.get('kickoff')); stored = timestamp(item.get('ingestedAt'))
            if tip and stored and now-timedelta(days=1)<=tip<=now and stored<tip and r.get('reason')=='cutoff_window_missed' and r.get('eventId'):
                missed.add(r['eventId'])
        if fixture['missingRegistration'] or missed:
            alerts.append({'kind':'missed_cutoff','league':league,'detail':f"{fixture['missingRegistration']} pregame-observed game(s) lacked a registration and {len(missed)} registration(s) missed the cutoff in the last day."})
    return alerts
