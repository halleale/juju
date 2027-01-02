"""Compose frozen research for the web API without rewriting snapshots."""
from datetime import timedelta
import os
from zoneinfo import ZoneInfo

from .agent_cycle import apply_college_context, context_updates, coverage_receipt, saved_upcoming
from .agent_schedule import upcoming
from .card_brief import card_brief, public_offer, spread_index, research_line, report_baseline
from .bankroll import load_settings, slate_exposure
from .learning import current_champion, learning_payload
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
from .operational_status import market_update_status, worker_health, research_window
from .odds_config import daily_credit_limit, monthly_credit_limit
from .picks import build_pick
from .web_research import RESEARCH_PROVIDER, cached_research, research_configured, needs_refresh, matches_game, unavailable
from .sample_data import ensure_sample_data, live_snapshot_present, sample_data_enabled
from .store import utcnow
from .legacy_schedule import upcoming_schedule, schedule_game, provider_schedule
from .fixture_coverage import identity, schedule_status
from .schedule_feed import observed as public_schedule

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
    if league=='nba' and not row.get('sample'):
        from .nba_injuries import current_evidence
        try:
            current = current_evidence(db,row,now)
        except (ValueError,TypeError,KeyError,AttributeError):
            current = []
        composed['evidence'] = [e for e in row.get('evidence') or [] if e.get('kind')!='availability'] + current
        composed['researchStatus'] = _research_status(composed)
    # The worker owns lifecycle initialization; read views use defaults when absent.
    trace = row.get('researchTrace') or latest_trace(db, league, row['decisionKey'])
    generated_trace = not trace
    if generated_trace:
        trace = run_pipeline(db, composed, now, persist=False, slate_rows=slate_rows,
                             champion=current_champion(db),
                             performance=league_performance(db, league, now))
    composed['researchTrace'] = trace
    composed['researchStance'] = trace.get('stance')
    composed['thesis'] = trace.get('thesis')
    composed['marketAnalysis'] = trace.get('market')
    composed['currentMarket'] = trace['currentMarket'] if generated_trace else analyze_market(
        db.event_odds_history(league, row['eventId']),
        league=league, event_id=row['eventId'], kickoff=row['kickoff'],
        home=row['home'], away=row['away'], selection=row['home'], cutoff=now)
    def captured_quotes(target):
        snapshot = db.latest('odds', target)
        observed = timestamp((snapshot or {}).get('ingestedAt'))
        if not observed or observed > now:
            return []
        # Keep duplicate quotes visible to the exact-market diagnostic, but
        # reject any identity or observation mismatch for this game entirely.
        quotes = [q for q in ((snapshot or {}).get('data') or {}).get('quotes') or []
                  if q.get('eventId') == row['eventId']]
        if any(q.get('league') != league or q.get('home') != row['home']
               or q.get('away') != row['away'] or timestamp(q.get('kickoff')) != timestamp(row['kickoff'])
               or timestamp(q.get('ingestedAt')) != observed for q in quotes):
            return []
        return quotes
    composed['sharpFair'] = sharp_fair_value(captured_quotes(f'{league}:spreads'), home=row['home'], away=row['away'], market='Spread', now=now, event_id=row['eventId'])
    composed['sharpTotal'] = sharp_fair_value(captured_quotes(f'{league}:totals'), home=row['home'], away=row['away'], market='Total', now=now, event_id=row['eventId'])
    research = report_baseline(db, row, cached_research(db, league, row['eventId']), now)
    if research and (not matches_game(research, row) or (research.get('state') == 'live' and not research.get('verification'))):
        research = unavailable('research_identity_or_provenance_unverified')
    research = research or {
        'state': 'unavailable',
        'reason': 'not_researched',
        'summary': 'Live web research is unavailable.',
        'sources': [],
        'injuries': [],
        'situational': [],
        'matchup': [],
        'marketCheck': {'pricedIn': None, 'detail': 'Live web research is unavailable.'},
        'supportsSide': 'none',
    }
    index = spread_index(db.latest('odds', f'{league}:spreads'), now)
    gap = _research_gap(row, research, index, now)
    if gap:
        composed['researchGap'] = gap
    if research.get('state') == 'live' and (not research.get('verification') or needs_refresh(research, now, (composed['currentMarket'].get('consensus') or {}).get('currentLine'))):
        research = {**research, 'state': 'stale', 'reason': 'research_refresh_needed'}
    composed['webResearch'] = research
    composed['brief'] = card_brief(row, research, index, now)
    composed['pick'] = build_pick(composed, composed['sharpFair'], research, load_settings(db))
    composed['verdictLabel'] = composed['pick']['label']  # Public research remains gated.
    composed['sizing'] = composed['pick']['sizing']
    composed['matchupDepth'] = trace.get('matchup')
    composed['latestReeval'] = latest_reeval(db, league, row['eventId'])
    composed['lessons'] = lessons_for_spot(db, composed, trace.get('factorTags'))
    composed['bankroll'] = load_settings(db)
    return composed


def _slate_card(row):
    """Project saved research without recomputing market, model, or learning traces."""
    fields = ('decisionKey', 'eventId', 'league', 'home', 'away', 'kickoff',
              'savedAt', 'sample', 'scheduleOnly', 'scheduleChanged', 'scheduleSource', 'sourceUrl')
    card = {key: row[key] for key in fields if key in row}
    offers = row.get('offers') or []
    featured = _featured_offer(offers, row['home'])
    card.update(researchStatus=row.get('researchStatus') if row.get('scheduleOnly') else _research_status(row),
                verdictLabel='Saved research' if not row.get('scheduleOnly') else 'Not evaluated',
                featuredOffer=public_offer(featured),
                offers=[public_offer(o) for o in offers if featured and o.get('bookKey') == featured.get('bookKey')],
                recommendationsEnabled=False, publishPicks=False)
    return card


def _odds_schedule_rows(snap, league, now, known=(), excluded=()):
    """Fallback: a saved market observation proves a listed event, not a current quote."""
    if not snap or (snap.get('data') or {}).get('sample'):
        return []
    known_ids = {row['eventId'] for row in known}.union(excluded)
    return [{**row, 'league': league, 'decisionKey': 'odds-schedule:' + row['eventId'],
             'scheduleOnly': True, 'scheduleSource': 'Saved market listing',
             'researchStatus': 'not_evaluated', 'verdictLabel': 'Not evaluated',
             'offers': [], 'featuredOffer': None, 'recommendationsEnabled': False, 'publishPicks': False}
            for row in upcoming(snap, now) if row['eventId'] not in known_ids]


def _reader_rows(db, league, now):
    """Prefer a newer conflicting listing over a brief for an obsolete start.

    The fixture ledger still sees both observations. No quote, research or
    settlement is transferred to the replacement time or opponent.
    """
    saved = saved_upcoming(db, league, now)
    listings = provider_schedule(db, league, now, include_started=True)
    excluded = set()
    original = {row['eventId']: row for row in saved}
    visible = dict(original)
    schedule = []
    for listing in listings:
        event = listing['eventId']
        prior = original.get(event)
        if prior:
            if identity(prior) == identity(listing):
                continue
            if timestamp(listing['scheduleObservedAt']) < timestamp(prior['savedAt']):
                continue
            visible.pop(event, None)
            listing = {**listing, 'scheduleChanged': True}
        if timestamp(listing['kickoff']) <= now:
            if prior:
                excluded.add(event)
            continue
        schedule.append(listing)
    return list(visible.values()), schedule, excluded


def _research_gap(row, report, index, now):
    if row.get('sample') or not matches_game(report, row):
        return None
    if report.get('reason') in ('research_missing_native_citations', 'research_no_usable_evidence'):
        return 'sources'
    if report.get('state') == 'live' and report.get('verification') and not needs_refresh(report, now):
        if needs_refresh(report, now, research_line(row, index)):
            return 'line_changed'
    return None


def slate_summary(db, league=None, now=None):
    """Read-only, compact list; detailed research is loaded per matchup."""
    db.prefer_bulk_event_odds_history()
    now = now or utcnow()
    if sample_data_enabled():
        ensure_sample_data(db, now)
    hide_sample = live_snapshot_present(db)
    groups = {}
    health = worker_health(db, now)
    window = research_window(health)
    for name in ([league] if league in LEAGUES else LEAGUES):
        snap = db.latest('odds', f'{name}:spreads')
        raw, provider, excluded = _reader_rows(db, name, now)
        raw = [r for r in raw if not (hide_sample and r.get('sample'))]
        if name == 'ncaab':
            updates = context_updates(db, now)
            raw = [apply_college_context(row, updates.get(row['decisionKey'])) for row in raw]
        schedule = upcoming_schedule(db, name, now, native_rows=raw + provider)
        fallback = _odds_schedule_rows(snap, name, now, raw + provider + schedule, excluded)
        public_rows, public_coverage = public_schedule(db, name, now, raw + provider + schedule + fallback)
        db.prefetch_latest(RESEARCH_PROVIDER, (f"{name}:{row['eventId']}" for row in raw))
        index = spread_index(snap, now)
        cards = []
        for row in raw:
            card = _slate_card(row)
            report = report_baseline(db, row, cached_research(db, name, row['eventId']), now)
            card['brief'] = card_brief(row, report, index, now)
            if not (card['brief'] or {}).get('web'):
                gap = _research_gap(row, report, index, now)
                if gap:
                    card['researchGap'] = gap
            if window and not report and not row.get('sample'):
                card['researchWindowMinutes'] = window
            cards.append(card)
        cards.extend(_slate_card(row) for row in provider + schedule + fallback + public_rows)
        linked = {r['eventId'] for r, card in zip(raw, cards) if (card.get('brief') or {}).get('web')}
        coverage = coverage_receipt(snap, raw, now, web_events=linked)
        captured = timestamp(coverage['marketSnapshotAt'])
        if captured and now - captured > timedelta(hours=6):
            coverage['marketSnapshotStatus'] = 'stale'
        groups[name] = {
            'league': name, 'title': TITLES[name],
            'games': sorted(cards, key=lambda row: (row['kickoff'], row['eventId'])),
            'scheduleOnlyCount': sum(bool(row.get('scheduleOnly')) for row in cards),
            'scheduleCoverage': {**schedule_status(db, name, now), **public_coverage},
            'coverage': coverage, 'marketSnapshotAt': coverage['marketSnapshotAt'],
            'marketSnapshotStatus': coverage['marketSnapshotStatus'],
        }
    return {'generatedAt': now.isoformat(), 'recommendationsEnabled': False,
            'marketUpdates': market_update_status(health),
            'demoFixtures': any(row.get('sample') for group in groups.values() for row in group['games']),
            'message': 'Saved schedule and market information; no validated predictions.',
            'leagues': groups}


def slate(db, league=None, now=None):
    db.prefer_bulk_event_odds_history()
    now = now or utcnow()
    if sample_data_enabled():
        ensure_sample_data(db, now)
    hide_sample = live_snapshot_present(db)
    leagues = [league] if league in LEAGUES else list(LEAGUES)
    # The global research-status summary also examines all three leagues.
    # Share those saved rows and prefetch the per-event research in one batch.
    reconciled = {name: _reader_rows(db, name, now) for name in LEAGUES}
    saved = {name: rows for name, (rows, _, _) in reconciled.items()}
    db.prefetch_latest(RESEARCH_PROVIDER, (
        f"{name}:{row['eventId']}" for name, rows in saved.items() for row in rows
        if row.get('eventId')))
    groups = {}
    sample_visible = False
    for name in leagues:
        snap = db.latest('odds', f'{name}:spreads')
        raw = saved[name]
        if hide_sample:
            raw = [row for row in raw if not row.get('sample')]
        db.prefetch_reevaluations(name, (row['eventId'] for row in raw))
        visible = [compose_decision(db, row, now, slate_rows=raw) for row in raw]
        sample_visible = sample_visible or any(row.get('sample') for row in raw)
        provider_rows = reconciled[name][1]
        schedule_rows = upcoming_schedule(db, name, now, native_rows=visible + provider_rows)
        fallback = _odds_schedule_rows(snap, name, now, visible + provider_rows + schedule_rows, reconciled[name][2])
        public_rows, public_coverage = public_schedule(db, name, now, visible + provider_rows + schedule_rows + fallback)
        all_games = sorted(visible + provider_rows + schedule_rows + fallback + public_rows, key=lambda row: (row['kickoff'], row['eventId']))
        groups[name] = {
            'league': name, 'title': TITLES[name],
            'games': all_games,
            'scheduleOnlyCount': len(schedule_rows) + len(provider_rows) + len(fallback) + len(public_rows),
            'scheduleCoverage': {**schedule_status(db, name, now), **public_coverage},
            'coverage': coverage_receipt(snap, visible, now, False),
            'upcoming': [] if hide_sample and (snap or {}).get('data', {}).get('sample') else upcoming(snap, now),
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
        'webResearch': _web_research_status(db, now, saved),
    }


def _web_research_status(db, now, saved=None):
    # The standalone web host intentionally has no paid provider key.
    # Count matching worker reports across the slate, independently of order.
    current = stale = 0
    latest_failure = None
    for league in LEAGUES:
        for row in (saved[league] if saved is not None else _reader_rows(db, league, now)[0]):
            if row.get('sample'):
                continue
            research = cached_research(db, league, row.get('eventId'))
            if not matches_game(research, row):
                continue
            if research.get('state') == 'live' and research.get('verification') and research.get('sources'):
                research = report_baseline(db, row, research, now)
                index = spread_index(db.latest('odds', f'{league}:spreads'), now)
                if needs_refresh(research, now, research_line(row, index)):
                    stale += 1
                else:
                    current += 1
            elif not latest_failure or (research.get('researchedAt') or '') > (latest_failure.get('researchedAt') or ''):
                latest_failure = research
    if current:
        noun = 'game' if current == 1 else 'games'
        return {'configured': True, 'state': 'live', 'recentGames': current,
                'detail': f'Recent source-linked web research is saved for {current} upcoming {noun}.'}
    if stale:
        return {'configured': True, 'state': 'stale', 'reason': 'research_refresh_needed',
                'detail': 'Saved web research needs refreshing. Collection runs separately from the app.'}
    if latest_failure:
        return {'configured': latest_failure.get('reason') != 'openai_key_unset', 'state': 'unavailable',
                'reason': latest_failure.get('reason') or 'research_failed',
                'detail': 'No usable web research was saved for the upcoming games.'}
    return {'configured': research_configured(), 'state': 'unavailable', 'reason': 'not_researched',
            'detail': 'No saved web research yet. Collection runs separately from the app.'}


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
        rows.extend(_reader_rows(db, league, now)[0])
    return rows


def game(db, league, event_id, now=None):
    now = now or utcnow()
    if league not in LEAGUES:
        return None
    if sample_data_enabled():
        ensure_sample_data(db, now)
    hide_sample = live_snapshot_present(db)
    raw, listings, excluded = _reader_rows(db, league, now)
    if event_id in excluded:
        return None
    raw = [row for row in raw if not (hide_sample and row.get('sample'))]
    match = next((row for row in raw if row['eventId'] == event_id), None)
    if match:
        return compose_decision(db, match, now, slate_rows=raw)
    listing = next((row for row in listings if row['eventId'] == event_id), None)
    if listing:
        return listing
    for item in db.recent('agent-decision', league, 1024):
        if item['data'].get('eventId') == event_id:
            if live_snapshot_present(db) and item['data'].get('sample'):
                continue
            return compose_decision(db, item['data'], now)
    return (schedule_game(db, league, event_id, now)
            or next((row for row in _odds_schedule_rows(db.latest('odds', f'{league}:spreads'), league, now)
                     if row['eventId'] == event_id), None)
            or next((row for row in public_schedule(db, league, now)[0] if row['eventId'] == event_id), None))


def ops_health(db, now=None):
    now = now or utcnow()
    receipts = []
    alerts = []
    for league in LEAGUES:
        snap = db.latest('odds', f'{league}:spreads')
        captured = timestamp(snap['ingestedAt']) if snap else None
        status = ('not_collected' if not captured else 'sample' if snap['data'].get('sample')
                  else 'future_timestamp' if captured > now else 'stale' if now - captured > timedelta(hours=6) else 'saved')
        pending = 0
        completed = {x['data']['decisionKey'] for x in db.recent('agent-settlement', league, 1024)}
        for item in db.recent('agent-decision', league, 1024):
            row = item['data']
            tip = timestamp(row.get('kickoff'))
            if not row.get('sample') and row['decisionKey'] not in completed and tip and now - tip > timedelta(hours=6):
                pending += 1
        schedule = schedule_status(db, league, now)
        receipt = {'league': league, 'marketSnapshotStatus': status,
                   'scheduleCoverage': schedule,
                   'marketSnapshotAt': captured.isoformat() if captured else None,
                   'ungradedFinals': pending}
        receipts.append(receipt)
        if status != 'saved':
            alerts.append({'kind': 'feed', 'league': league, 'detail': f'{TITLES[league]} market snapshot is {status}.'})
        if schedule['state'] != 'fresh':
            alerts.append({'kind': 'schedule', 'league': league,
                           'detail': f"{TITLES[league]} provider schedule is {schedule['state']}; absence of games is not verified."})
        if pending:
            alerts.append({'kind': 'ungraded_finals', 'league': league,
                           'detail': f'{pending} frozen decision(s) still lack a verified final.'})
    worker = db.latest('scheduler-receipt', 'worker')
    worker_status = worker['data'] if worker else {'status': 'not_run'}
    from .operational_status import budget_health
    health = worker_health(db,now)
    if not health['healthy']:
        if health['state'] == 'stale':
            detail = f"No successful research cycle in the last {health['maxAgeSeconds']//60} minutes."
        elif health['state'] == 'one_shot':
            detail = 'Last cycle was a one-time run; continuous worker operation is not verified.'
        elif health['state'] == 'cadence_unverified':
            detail = 'Worker receipt has no verified recurring interval.'
        else:
            detail = 'Worker receipt is unavailable, invalid or failed.'
        alerts.append({'kind':'worker','detail':detail})
    budget = budget_health(db,now)
    alerts.extend(budget['alerts'])
    from .operational_status import pregame_alerts
    alerts.extend(pregame_alerts(db,now))
    return {
        'generatedAt': now.isoformat(),
        'recommendationsEnabled': False,
        'receipts': receipts,
        'alerts': alerts,
        'worker': worker_status,
        'workerHealth': health,
        'budgetHealth': budget,
        'healthy': not alerts,
    }


def performance_payload(db, now=None, *, include_owner_history=False):
    history = {} if include_owner_history else None
    now = now or utcnow()
    return {
        'generatedAt': now.isoformat(),
        'recommendationsEnabled': False,
        'leagues': all_performance(db, now, owner_history=history),
        **({'forecastHistory':history} if include_owner_history else {}),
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
