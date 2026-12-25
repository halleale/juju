"""Compose frozen research for the web API without rewriting snapshots."""
from datetime import timedelta
from zoneinfo import ZoneInfo

from .agent_cycle import apply_college_context, context_updates, coverage_receipt, saved_upcoming
from .agent_schedule import upcoming
from .next_check import resolve
from .performance import all_performance
from .postmortem import latest_postmortem, latest_proposal
from .providers import timestamp
from .shadow_cycle import latest_shadow
from .store import utcnow

ET = ZoneInfo('America/New_York')
LEAGUES = ('nfl', 'nba', 'ncaab')
TITLES = {'nfl': 'NFL', 'nba': 'NBA', 'ncaab': "Men's college basketball"}


def open_store_from_env():
    from .store import open_store
    return open_store()


def compose_decision(db, row, now):
    league = row['league']
    if league == 'ncaab':
        row = apply_college_context(row, context_updates(db, now).get(row['decisionKey']))
    shadow = latest_shadow(db, league, row['decisionKey'])
    follow = row.get('nextCheck')
    resolved = resolve(follow, row.get('evidence') or [], now, row.get('researchCutoff') or row.get('kickoff')) if follow else None
    offers = row.get('offers') or []
    featured = _featured_offer(offers, row['home'])
    return {
        **row,
        'nextCheck': resolved or follow,
        'shadow': shadow,
        'shadowLeanStatus': (shadow or {}).get('status', 'not_evaluated'),
        'publishPicks': False,
        'recommendationsEnabled': False,
        'featuredOffer': featured,
        'lineMovement': row.get('moves') or [],
        'researchStatus': _research_status(row),
        'verdictLabel': _verdict_label(row, shadow),
    }


def slate(db, league=None, now=None):
    now = now or utcnow()
    leagues = [league] if league in LEAGUES else list(LEAGUES)
    groups = {}
    for name in leagues:
        snap = db.latest('odds', f'{name}:spreads')
        visible = [compose_decision(db, row, now) for row in saved_upcoming(db, name, now)]
        today = [row for row in visible if _is_today(row, now)]
        groups[name] = {
            'league': name, 'title': TITLES[name],
            'games': today or visible,
            'coverage': coverage_receipt(snap, visible, now, False),
            'upcoming': upcoming(snap, now),
            'marketSnapshotAt': snap['ingestedAt'] if snap else None,
            'marketSnapshotStatus': 'saved' if snap else 'not_collected',
        }
    return {
        'generatedAt': now.isoformat(),
        'recommendationsEnabled': False,
        'demoFixtures': False,
        'leagues': groups,
        'message': 'Frozen pregame research only. Public picks stay gated until a league beats the market out of sample.',
    }


def game(db, league, event_id, now=None):
    now = now or utcnow()
    if league not in LEAGUES:
        return None
    rows = [compose_decision(db, row, now) for row in saved_upcoming(db, league, now)]
    match = next((row for row in rows if row['eventId'] == event_id), None)
    if match:
        return match
    for item in db.recent('agent-decision', league, 1024):
        if item['data'].get('eventId') == event_id:
            return compose_decision(db, item['data'], now)
    return None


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
    }


def _featured_offer(offers, home):
    home_offers = [o for o in offers if o.get('selection') == home]
    pool = home_offers or offers
    return pool[0] if pool else None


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
    status = (shadow or {}).get('status')
    if status in {'test_lean', 'test_pass'}:
        return 'Shadow lean · unpublished'
    if _research_status(row) == 'sourced':
        return 'No pick · matchup reviewed'
    return 'No read · matchup evidence missing'


def _is_today(row, now):
    tip = timestamp(row.get('kickoff'))
    return bool(tip and tip.astimezone(ET).date() == now.astimezone(ET).date())
