"""Compose frozen research for the web API without rewriting snapshots."""
from datetime import timedelta
import os
from zoneinfo import ZoneInfo

from .agent_cycle import apply_college_context, context_updates, coverage_receipt, saved_upcoming
from .agent_schedule import upcoming
from .bankroll import load_settings, slate_exposure
from .learning import current_champion, ensure_lifecycle, learning_payload
from .lessons import lessons_for_spot
from .market_analysis import analyze_market
from .next_check import resolve
from .performance import all_performance, league_performance
from .postmortem import latest_postmortem, latest_proposal
from .providers import timestamp
from .reeval import feed, latest_reeval
from .research_pipeline import latest_trace, run_pipeline
from .shadow_cycle import latest_shadow
from .fair_value import sharp_fair_value
from .odds_config import daily_credit_limit, monthly_credit_limit
from .picks import build_pick
from .web_research import cached_research, research_configured
from .sample_data import ensure_sample_data, live_snapshot_present, sample_data_enabled
from .store import utcnow
from .legacy_schedule import upcoming_schedule, schedule_game, provider_schedule

ET = ZoneInfo('America/New_York')
LEAGUES = ('nfl', 'nba', 'ncaab')
TITLES = {'nfl': 'NFL', 'nba': 'NBA', 'ncaab': "Men's college basketball"}


def open_store_from_env():
    from .store import open_store
    return open_store()


def compose_decision(db, row, now, slate_rows=None):
    league = row['league']
    if league == 'ncaab':
        row = apply_college_context(row, context_updates(db, now).get(row['decisionKey']))
    shadow = latest_shadow(db, league, row['decisionKey'])
    follow = row.get('nextCheck')
    resolved = resolve(follow, row.get('evidence') or [], now, row.get('researchCutoff') or row.get('kickoff')) if follow else None
    offers = row.get('offers') or []
    featured = _featured_offer(offers, row['home'])
    composed = {
        **row,
        'nextCheck': resolved or follow,
        'shadow': shadow,
        'shadowLeanStatus': (shadow or {}).get('status', 'not_evaluated'),
        'publishPicks': False,
        'recommendationsEnabled': False,
        'featuredOffer': featured,
        'lineMovement': row.get('moves') or [],
        'researchStatus': _research_status(row),
    }
    ensure_lifecycle(db, now)
    trace = row.get('researchTrace') or latest_trace(db, league, row['decisionKey'])
    if not trace:
        trace = run_pipeline(db, composed, now, persist=False, slate_rows=slate_rows,
                             champion=current_champion(db),
                             performance=league_performance(db, league, now))
    composed['researchTrace'] = trace
    composed['researchStance'] = trace.get('stance')
    composed['thesis'] = trace.get('thesis')
    composed['marketAnalysis'] = trace.get('market')
    composed['currentMarket'] = analyze_market(
        db.recent('odds', f'{league}:spreads', 80),
        league=league, event_id=row['eventId'], kickoff=row['kickoff'],
        home=row['home'], away=row['away'], selection=row['home'], cutoff=now)
    latest = db.latest('odds', f'{league}:spreads')
    quotes = [q for q in ((latest or {}).get('data') or {}).get('quotes') or [] if q.get('eventId') == row['eventId']]
    composed['sharpFair'] = sharp_fair_value(quotes, home=row['home'], away=row['away'], market='Spread', now=now, event_id=row['eventId'])
    total_quotes = [q for q in ((db.latest('odds', f'{league}:totals') or {}).get('data') or {}).get('quotes') or []
                    if q.get('eventId') == row['eventId']]
    composed['sharpTotal'] = sharp_fair_value(total_quotes, home=row['home'], away=row['away'], market='Total', now=now, event_id=row['eventId'])
    research = cached_research(db, league, row['eventId']) or {
        'state': 'unavailable',
        'reason': 'not_researched' if research_configured() else 'openai_key_unset',
        'summary': 'Live web research is unavailable.',
        'sources': [],
        'injuries': [],
        'situational': [],
        'matchup': [],
        'marketCheck': {'pricedIn': None, 'detail': 'Live web research is unavailable.'},
        'supportsSide': 'none',
    }
    composed['webResearch'] = research
    composed['pick'] = build_pick(composed, composed['sharpFair'], research, load_settings(db))
    composed['verdictLabel'] = composed['pick']['label']
    composed['researchStance'] = {'label': composed['pick']['tier'], 'reason': composed['pick']['why']}
    composed['sizing'] = composed['pick']['sizing']
    composed['matchupDepth'] = trace.get('matchup')
    composed['latestReeval'] = latest_reeval(db, league, row['eventId'])
    composed['lessons'] = lessons_for_spot(db, composed, trace.get('factorTags'))
    composed['bankroll'] = load_settings(db)
    return composed


def slate(db, league=None, now=None):
    now = now or utcnow()
    if sample_data_enabled():
        ensure_sample_data(db, now)
    hide_sample = live_snapshot_present(db)
    leagues = [league] if league in LEAGUES else list(LEAGUES)
    groups = {}
    sample_visible = False
    for name in leagues:
        snap = db.latest('odds', f'{name}:spreads')
        raw = saved_upcoming(db, name, now)
        if hide_sample:
            raw = [row for row in raw if not row.get('sample')]
        visible = [compose_decision(db, row, now, slate_rows=raw) for row in raw]
        sample_visible = sample_visible or any(row.get('sample') for row in raw)
        provider_rows = provider_schedule(db, name, now, native_rows=visible)
        schedule_rows = upcoming_schedule(db, name, now, native_rows=visible + provider_rows)
        all_games = sorted(visible + provider_rows + schedule_rows, key=lambda row: (row['kickoff'], row['eventId']))
        groups[name] = {
            'league': name, 'title': TITLES[name],
            'games': all_games,
            'scheduleOnlyCount': len(schedule_rows) + len(provider_rows),
            'coverage': coverage_receipt(snap, visible, now, False),
            'upcoming': upcoming(snap, now),
            'marketSnapshotAt': snap['ingestedAt'] if snap else None,
            'marketSnapshotStatus': 'saved' if snap else 'not_collected',
        }
    return {
        'generatedAt': now.isoformat(),
        'recommendationsEnabled': False,
        'demoFixtures': sample_visible,
        'leagues': groups,
        'message': ('Sample offline research is shown because live odds are not configured. These rows are not real offers.'
                    if sample_visible else
                    'Verified fixtures appear even when odds are missing. Market comparisons and saved research are separate from validated forecasts.'),
        'exposure': slate_exposure([game for group in groups.values() for game in group['games']], load_settings(db)),
        'oddsQuota': _odds_quota(db, now),
        'oddsConfigured': bool(os.getenv('ODDS_API_KEY', '').strip()),
        'liveSnapshots': live_snapshot_present(db),
        'webResearch': _web_research_status(db),
    }


def _web_research_status(db):
    configured = research_configured()
    latest = None
    for league in LEAGUES:
        for row in saved_upcoming(db, league, utcnow()):
            saved = cached_research(db, league, row.get('eventId'))
            if saved and (latest is None or (saved.get('researchedAt') or '') > (latest.get('researchedAt') or '')):
                latest = saved
    if not latest:
        return {'configured': configured, 'state': 'unavailable', 'reason': 'paid_research_held',
                'detail': 'No saved web research yet. Collection runs separately from the app.'}
    if latest.get('state') == 'live':
        return {'configured': configured, 'state': 'live', 'detail': 'Saved web research is available.'}
    return {'configured': configured, 'state': 'unavailable', 'reason': latest.get('reason') or 'research_failed',
            'detail': 'Live web research failed on the last run.'}


def _odds_quota(db, now):
    latest = db.latest('odds')
    quota = ((latest or {}).get('data') or {}).get('providerQuota') or {}
    usage = db.usage('odds', now)
    remaining = quota.get('x-requests-remaining')
    try:
        remaining = int(remaining) if remaining is not None else None
    except (TypeError, ValueError):
        remaining = None
    return {
        'lastUpdatedAt': latest['ingestedAt'] if latest else None,
        'creditsRemaining': remaining,
        'creditsUsed': quota.get('x-requests-used'),
        'dailyReservedCredits': usage['dailyReservedCredits'],
        'monthlyReservedCredits': usage['monthlyReservedCredits'],
        'dailyLimit': daily_credit_limit(),
        'monthlyLimit': monthly_credit_limit(),
    }


def saved_upcoming_all(db, now):
    rows = []
    for league in LEAGUES:
        rows.extend(saved_upcoming(db, league, now))
    return rows


def game(db, league, event_id, now=None):
    now = now or utcnow()
    if league not in LEAGUES:
        return None
    if sample_data_enabled():
        ensure_sample_data(db, now)
    rows = [compose_decision(db, row, now) for row in saved_upcoming(db, league, now)
            if not (live_snapshot_present(db) and row.get('sample'))]
    match = next((row for row in rows if row['eventId'] == event_id), None)
    if match:
        return match
    for item in db.recent('agent-decision', league, 1024):
        if item['data'].get('eventId') == event_id:
            if live_snapshot_present(db) and item['data'].get('sample'):
                continue
            return compose_decision(db, item['data'], now)
    return next((row for row in provider_schedule(db, league, now) if row['eventId'] == event_id), None) or schedule_game(db, league, event_id, now)


def ops_health(db, now=None):
    now = now or utcnow()
    receipts = []
    alerts = []
    for league in LEAGUES:
        snap = db.latest('odds', f'{league}:spreads')
        captured = timestamp(snap['ingestedAt']) if snap else None
        status = 'not_collected' if not captured else 'stale' if now - captured > timedelta(hours=6) else 'saved'
        pending = 0
        completed = {x['data']['decisionKey'] for x in db.recent('agent-settlement', league, 1024)}
        for item in db.recent('agent-decision', league, 1024):
            row = item['data']
            tip = timestamp(row.get('kickoff'))
            if row['decisionKey'] not in completed and tip and now - tip > timedelta(hours=6):
                pending += 1
        receipt = {'league': league, 'marketSnapshotStatus': status,
                   'marketSnapshotAt': captured.isoformat() if captured else None,
                   'ungradedFinals': pending}
        receipts.append(receipt)
        if status != 'saved':
            alerts.append({'kind': 'feed', 'league': league, 'detail': f'{TITLES[league]} market snapshot is {status}.'})
        if pending:
            alerts.append({'kind': 'ungraded_finals', 'league': league,
                           'detail': f'{pending} frozen decision(s) still lack a verified final.'})
    worker = db.latest('scheduler-receipt', 'worker')
    worker_status = worker['data'] if worker else {'status': 'not_run'}
    if worker_status.get('status') in {None, 'not_run'}:
        alerts.append({'kind': 'worker', 'detail': 'The hosted worker has not written a coverage receipt yet.'})
    return {
        'generatedAt': now.isoformat(),
        'recommendationsEnabled': False,
        'receipts': receipts,
        'alerts': alerts,
        'worker': worker_status,
        'healthy': not alerts,
    }


def performance_payload(db, now=None):
    now = now or utcnow()
    return {
        'generatedAt': now.isoformat(),
        'recommendationsEnabled': False,
        'leagues': all_performance(db, now),
        'postmortem': latest_postmortem(db),
        'proposal': latest_proposal(db),
        'ops': ops_health(db, now),
        'learning': learning_payload(db, now),
        'feed': feed(db, 20),
    }


def feed_payload(db, now=None):
    now = now or utcnow()
    return {
        'generatedAt': now.isoformat(),
        'recommendationsEnabled': False,
        'events': feed(db),
        'ops': ops_health(db, now),
    }


def _featured_offer(offers, home):
    home_offers = [o for o in offers if o.get('selection') == home and o.get('bookKey') == 'draftkings']
    if not home_offers:
        home_offers = [o for o in offers if o.get('selection') == home and o.get('bookKey') == 'fanduel']
    return home_offers[0] if len(home_offers) == 1 else None


def _research_status(row):
    if row.get('collegeNote') or any(e.get('kind') in {'availability', 'rest', 'venue', 'weather'} for e in row.get('evidence') or []):
        return 'sourced'
    if row.get('basketballResearch'):
        research = row['basketballResearch']
        if any(isinstance(v, dict) and v.get('status') == 'verified' for v in research.values()):
            return 'partial'
    return 'market_only'


def _verdict_label(row, shadow):
    if row.get('coverProbability') is not None:
        return 'Gated'
    stance = (row.get('researchStance') or {}).get('label')
    if stance == 'PLAY':
        return 'Research PLAY · unpublished'
    if stance == 'PASS':
        if _research_status(row) == 'sourced':
            return 'Research PASS · unpublished'
        return 'Research PASS · matchup evidence missing'
    status = (shadow or {}).get('status')
    if status in {'test_lean', 'test_pass'}:
        return 'Shadow lean · unpublished'
    if _research_status(row) == 'sourced':
        return 'No pick · matchup reviewed'
    return 'No read · matchup evidence missing'


def _is_today(row, now):
    tip = timestamp(row.get('kickoff'))
    return bool(tip and tip.astimezone(ET).date() == now.astimezone(ET).date())
