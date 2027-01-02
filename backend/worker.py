"""Hosted research worker: bounded cycles, receipts, and missed-window logs."""
import argparse
from datetime import timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import time

from .ai_budget import provider_managed
from .agent_cycle import CycleBudgetExceeded, run
from .learning import ensure_lifecycle, evaluate_slate
from .lessons import record_lessons
from .postmortem import weekly_postmortem
from .providers import ProviderError, Providers
from .reeval import monitor
from .research_view import saved_upcoming_all
from .odds_config import daily_credit_limit, monthly_credit_limit
from .store import BudgetExceeded, ResearchBusy, open_store, utcnow
from .release_verification import record_worker_receipt
from .operational_status import recurring_interval
from .runtime_policy import worker_execution

LEAGUES = ('nfl', 'nba', 'ncaab')


def cycle(client, collect=False, college_official_notes=False, research=True, include_context=True, interval_seconds=0, execution_mode=None):
    from .providers import request
    from .collection_control import worker_cycle
    started = client.clock()
    execution_mode = execution_mode or ('continuous' if recurring_interval(interval_seconds) else 'manual')
    try:
        # Always serialize prospective registration, research and saved-data writes.
        # Live transport additionally needs the dedicated provider/migration lock.
        with client.store.exclusive('agent'):
            try:
                if collect and client.transport is request:
                    try:
                        with worker_cycle(client.store):
                            return _cycle(client, collect, college_official_notes, research, include_context, interval_seconds, execution_mode)
                    except BudgetExceeded as exc:
                        # A provider hold must not stop the free, saved-data cohort ledger.
                        receipt = {'status': 'held', 'reason': str(exc), 'mode': 'provider_held',
                                   'startedAt':started.isoformat(), 'intervalHintSeconds':interval_seconds, 'executionMode':execution_mode,
                                   'recommendationsEnabled': False, 'alerts': []}
                        _record_validation(client, receipt)
                        receipt['finishedAt'] = client.clock().isoformat()
                        _alert(client.store,receipt,client.clock())
                        return record_worker_receipt(client.store, receipt, client.clock())
                return _cycle(client, collect, college_official_notes, research, include_context, interval_seconds, execution_mode)
            except (ResearchBusy, BudgetExceeded):
                raise
            except Exception:
                # An unexpected error after acquiring the worker lock must not
                # leave the previous successful cycle looking healthy. If the
                # database itself is down the independent probe will fail.
                now = client.clock()
                try:
                    record_worker_receipt(client.store, {
                        'status': 'failed', 'mode': 'live' if collect else 'saved_replay',
                        'startedAt': started.isoformat(), 'finishedAt': now.isoformat(),
                        'validationStatus': 'failed', 'recommendationsEnabled': False,
                        'intervalHintSeconds': interval_seconds, 'executionMode': execution_mode,
                        'alerts': [{'kind': 'worker_failure', 'detail': 'Unexpected cycle failure; check worker logs.'}],
                    }, now)
                except Exception:
                    pass
                raise
    except ResearchBusy:
        # A skipped request must not replace the active worker's health receipt.
        return {'status': 'busy', 'finishedAt': client.clock().isoformat(),
                'recommendationsEnabled': False, 'alerts': []}
    except BudgetExceeded as exc:
        return {'status': 'held', 'reason': str(exc), 'finishedAt': client.clock().isoformat(),
                'recommendationsEnabled': False}


def _cycle(client, collect, college_official_notes, research, include_context, interval_seconds, execution_mode):
    started = client.clock()
    receipt = {
        'startedAt': started.isoformat(), 'mode': 'live' if collect else 'saved_replay',
        'intervalHintSeconds': interval_seconds, 'executionMode': execution_mode,
        'budget': {
            'dailyLimit': daily_credit_limit(),
            'monthlyLimit': monthly_credit_limit(),
        },
        'leagues': {}, 'skipped': [], 'missed': [], 'alerts': [],
        'reevaluations': [], 'recommendationsEnabled': False,
    }
    if execution_mode == 'cron' and interval_seconds == 1800:
        from .providers import timestamp
        prior = (client.store.latest('scheduler-receipt', 'worker') or {}).get('data', {})
        # An intentional in-slot delay is not a missed external launch.
        previous = timestamp(prior.get('launchedAt') or prior.get('startedAt'))
        launch = getattr(client,'launch_time',None) or started
        if previous and prior.get('executionMode') == 'cron' and launch - previous > timedelta(minutes=40):
            receipt['previousStartGapSeconds'] = int((launch - previous).total_seconds())
            receipt['alerts'].append({'kind':'cron_gap',
                'detail':'More than 40 minutes between worker starts. Check deployment and scheduler logs.'})
    if getattr(client, 'launch_time', None):
        receipt['launchedAt'] = client.launch_time.isoformat()
        receipt['dispatchWaitSeconds'] = client.dispatch_wait
    # Public schedule discovery is independent of paid odds quota. Run only
    # inside the live worker lock; a failed source must not stop odds research.
    from .providers import request
    def discover():
        if not collect or client.transport is not request or os.getenv('JUJU_PUBLIC_SCHEDULE', '1') != '1':
            return
        from .schedule_feed import collect_one, collect_sites, failure_reason
        receipt['scheduleDiscovery'] = {}
        for league in LEAGUES:
            try:
                receipt['scheduleDiscovery'][league] = collect_one(client, league)
            except (ProviderError, ValueError, OSError) as exc:
                receipt['scheduleDiscovery'][league] = {'status': 'unavailable', 'reason': failure_reason(exc)}
        receipt['basketballSites'] = {}
        for league in ('nba','ncaab'):
            try:
                receipt['basketballSites'][league] = collect_sites(client, league)
            except (ProviderError, ValueError, OSError) as exc:
                receipt['basketballSites'][league] = failure_reason(exc)

    # A late cron launch has little time left before the hour or half hour.
    # Use saved fixtures first and defer optional network reads until after scans.
    defer = execution_mode == 'cron' and interval_seconds == 1800 and started.minute % 30 >= 28
    if not defer and collect and execution_mode == 'cron' and interval_seconds == 1800:
        from .forecast_dispatch import urgent_forecast
        try:
            defer = urgent_forecast(client.store, started)
        except (KeyError, TypeError, AttributeError, ValueError):
            defer = False
    if not defer:
        discover()

    if (not defer and collect and include_context and client.transport is request
            and os.getenv('JUJU_PUBLIC_SCHEDULE','1') == '1'
            and os.getenv('JUJU_STAGING_ODDS_PILOT') == '1'):
        try:
            _pregame_reports(client,receipt)
        except Exception:
            receipt['pregameReports'] = 'unavailable'

    def register_after_scans(leagues):
        # Freeze existing briefs before other leagues' context and future
        # game analysis consume the remaining time in the validation window.
        from .validation import register_due
        try:
            early = register_due(client.store, client.clock(), existing_briefs_for=leagues,
                                 private_nfl=(collect and client.transport is request
                                              and os.getenv('JUJU_STAGING_ODDS_PILOT') == '1'))
            receipt['earlyRegistrations'] = receipt.get('earlyRegistrations', 0) + len(early)
        except Exception:
            receipt['alerts'].append({'kind':'validation_retry', 'detail':'Retrying in normal validation pass.'})

    try:
        report = run(client, collect=collect, college_official_notes=college_official_notes,
                     include_context=include_context, locked=True, after_scans=register_after_scans)
    except BudgetExceeded as exc:
        if defer:
            discover()
        receipt.update(status='budget_blocked', error=str(exc), finishedAt=client.clock().isoformat())
        if collect and client.transport is request:
            from .collection_control import diagnose_held_quota
            diagnostic = diagnose_held_quota(client)
            if diagnostic:
                receipt['oddsQuotaDiagnostic'] = diagnostic
                claim = diagnostic.get('claimId')
                if diagnostic.get('status') in ('mismatch', 'unexpected_debit') and claim:
                    receipt['alerts'].append({
                        'kind': 'odds_quota_mismatch',
                        'incidentId': sha256(claim.encode()).hexdigest(),
                        'detail': 'Odds provider usage does not match the ledger. Live collection remains held pending reconciliation.',
                    })
        _record_validation(client, receipt)
        if (research and collect and isinstance(exc, CycleBudgetExceeded)
                and not receipt.get('oddsQuotaDiagnostic')
                and os.getenv('JUJU_STAGING_RESEARCH_PILOT') == '1'
                and (provider_managed() or os.getenv('JUJU_AI_TRIAL_CAP_MICROS'))):
            _research(client, receipt, client.clock())
            try:
                from .personalization import notify_matches
                receipt['push'] = notify_matches(client.store, [], client.clock(), include_slate=True)
            except Exception:
                receipt['push'] = {'status': 'unavailable'}
        _training(client, receipt, collect)
        receipt['finishedAt'] = client.clock().isoformat()
        _alert(client.store,receipt,client.clock())
        return record_worker_receipt(client.store, receipt, client.clock())
    except (ProviderError, OSError, ValueError) as exc:
        if defer:
            discover()
        receipt.update(status='failed', error=str(exc), finishedAt=client.clock().isoformat())
        receipt['alerts'].append({'kind': 'worker_failure', 'detail': str(exc)})
        _record_validation(client, receipt)
        receipt['finishedAt'] = client.clock().isoformat()
        _alert(client.store,receipt,client.clock())
        return record_worker_receipt(client.store, receipt, client.clock())
    if defer:
        discover()
    now = client.clock()
    for league in LEAGUES:
        group = report['leagues'][league]
        coverage = group['coverage']
        receipt['leagues'][league] = {
            'coverage': coverage, 'decisions': len(group['decisions']),
            'settlements': len(group['settlements']), 'stillPending': group['stillPending'],
            'warnings': group['warnings'],
        }
        if coverage['marketSnapshotStatus'] != 'saved':
            receipt['alerts'].append({'kind': 'feed', 'league': league,
                                      'detail': f"Market snapshot {coverage['marketSnapshotStatus']}."})
        if group['stillPending']:
            receipt['alerts'].append({'kind': 'ungraded_finals', 'league': league,
                                      'detail': f"{group['stillPending']} decision(s) await a verified final."})
        for game in group.get('upcoming') or []:
            tip = game.get('kickoff')
            if not tip:
                continue
            from .providers import timestamp
            start = timestamp(tip)
            if start and timedelta(minutes=60) <= start - now <= timedelta(minutes=75):
                frozen = any(row['eventId'] == game['eventId'] for row in group['decisions'])
                if not frozen:
                    receipt['missed'].append({'league': league, 'eventId': game['eventId'],
                                              'reason': 'cutoff_window_without_frozen_decision'})
        if coverage['marketSnapshotStatus'] == 'saved' and not group['decisions'] and not group.get('upcoming'):
            receipt['skipped'].append({'league': league, 'reason': 'no_upcoming_games_in_saved_scan'})
    if now.weekday() == 0 and os.getenv('JUJU_WEEKLY_POSTMORTEM', '1') == '1':
        marker = client.store.latest('agent-postmortem', now.date().isoformat())
        if not marker:
            weekly_postmortem(client.store, now)
    ensure_lifecycle(client.store, now)
    record_lessons(client.store, now)
    now = client.clock()
    if (collect and client.transport is request and os.getenv('JUJU_PUBLIC_SCHEDULE','1') == '1'
            and os.getenv('JUJU_STAGING_ODDS_PILOT') == '1'
            and receipt.get('basketballSites',{}).get('ncaab') not in ('cached','observed',None)):
        from .alternate_scores import collect_college
        receipt['collegeScoreCheck'] = collect_college(client)
        now = client.clock()
    _record_validation(client, receipt)
    upcoming = saved_upcoming_all(client.store, now)
    if collect and client.transport is request and os.getenv('JUJU_STAGING_ODDS_PILOT')=='1':
        try:
            from .coverage_checkpoint import capture
            receipt['earlyForecasts'] = capture(client,upcoming)
        except Exception:
            receipt['earlyForecasts'] = {'status':'unavailable'}
    if research:
        _research(client, receipt, client.clock(), upcoming)
    try:
        _refresh_coverage(client.store, receipt, client.clock())
    except Exception:
        receipt['alerts'].append({'kind':'coverage_unavailable', 'detail':'Post-research coverage unavailable.'})
        for group in receipt['leagues'].values():
            group['coverage']['withLinkedResearch'] = None
            group['coverage']['marketOnly'] = None
    if upcoming:
        evaluate_slate(client.store, upcoming, now)
    now = client.clock()
    reevals = monitor(client.store, now, persist=True)
    receipt['reevaluations'] = [{'kind': e['kind'], 'eventId': e['eventId'], 'league': e['league'],
                                 'flipped': (e.get('thesisDiff') or {}).get('flipped')} for e in reevals]
    for event in reevals:
        receipt['alerts'].append({'kind': event['kind'], 'league': event.get('league'),
                                  'eventId': event.get('eventId'), 'trigger': event.get('trigger'),
                                  'generatedAt': event.get('generatedAt'),
                                  'flipped': (event.get('thesisDiff') or {}).get('flipped'),
                                  'detail': event.get('detail')})
    # Watchlist delivery uses saved records only. A push failure
    # must not prevent collection or grading from completing.
    try:
        from .personalization import notify_matches
        receipt['push'] = notify_matches(client.store, reevals, now, include_slate=collect)
    except Exception:
        receipt['push'] = {'status': 'unavailable'}
    try:
        from .operational_status import budget_health, pregame_alerts
        receipt['alerts'].extend(budget_health(client.store,now)['alerts'])
        if collect:
            receipt['alerts'].extend(pregame_alerts(client.store,now))
    except Exception:
        receipt['alerts'].append({'kind':'ops_check','detail':'Operational diagnostics unavailable.'})
    _training(client, receipt, collect)
    if collect:
        from .settlement_review import recover_late
        try:
            receipt['lateSettlements'] = recover_late(client.store, client.clock())
        except Exception:
            receipt['alerts'].append({'kind': 'settlement_retry',
                                      'detail': 'Late settlement review incomplete. Retry next cycle.'})
    now = client.clock()
    receipt.update(status='ok', finishedAt=now.isoformat(),
                   oddsCreditsReserved=report.get('oddsCreditsReserved', 0),
                   durationSeconds=(now - started).total_seconds())
    _alert(client.store, receipt, now)
    return record_worker_receipt(client.store, receipt, client.clock())


def _pregame_reports(client, receipt):
    """Move optional source checks before capture only with time left for every scan."""
    from .providers import timestamp
    from .nba_injuries import collect_report, ET
    from .nba_schedule import collect_schedule
    from .college_availability import collect as availability
    from .shadow_cycle import WINDOW
    now = client.clock()
    due = {}
    football = []
    for league in LEAGUES:
        snap = client.store.latest('provider-events',league)
        if not snap or snap['data'].get('sample'):
            return
        observed = timestamp(snap['ingestedAt'])
        if not observed or not timedelta(0) <= now-observed <= timedelta(minutes=65):
            return
        for event in snap['data']['events']:
            tip = timestamp(event['kickoff'])
            if not tip:
                return
            if timedelta(0) < tip-now <= timedelta(minutes=8):
                return
            if WINDOW[0] <= tip-now <= WINDOW[1]:
                due[league] = min(due.get(league,tip),tip)
                if league == 'nfl':
                    football.append(event)
    if not due:
        return
    def room():
        return min(due.values())-client.clock() >= WINDOW[0]+timedelta(minutes=3)
    if football and room():
        try:
            from .injuries import capture_flags
            receipt['nflPregameReports'] = capture_flags(client,football,room)
        except Exception:
            receipt['nflPregameReports'] = 'unavailable'
    if 'nba' in due and room():
        try:
            day = due['nba'].astimezone(ET).date().isoformat()
            collect_schedule(client.store, day, client.clock(), client.transport)
            if room():
                collect_report(client.store,client.clock(),client.transport)
                receipt['nbaPregameReport'] = 'checked'
        except Exception:
            receipt['nbaPregameReport'] = 'unavailable'
    if 'ncaab' in due and room():
        try:
            receipt['collegeAvailability'] = availability(client)
        except Exception:
            receipt['collegeAvailability'] = {'status':'unavailable'}


def _training(client, receipt, live):
    from .providers import request
    from .training_results import collect
    if (not live or client.transport is not request or os.getenv('JUJU_PUBLIC_SCHEDULE','1') != '1'
            or os.getenv('JUJU_STAGING_ODDS_PILOT') != '1'):
        return
    from .season_archive import collect as archive
    from .basketball_signals import collect as signals
    from .college_availability import collect as availability
    from .signal_evaluation import daily
    if 'collegeAvailability' not in receipt:
        try:
            receipt['collegeAvailability'] = availability(client)
        except Exception:
            receipt['collegeAvailability'] = {'status':'unavailable'}
    from .nfl_signals import collect as nfl_signals
    try:
        receipt['nflSignals'] = nfl_signals(client)
    except Exception:
        receipt['nflSignals'] = {'status':'unavailable'}
    receipt['signalAudit'] = {}
    receipt['basketballSignals'] = {}
    receipt['seasonArchive'] = {}
    receipt['trainingResults'] = {}
    for league in LEAGUES:
        try:
            receipt['signalAudit'][league] = daily(client.store,league,client.clock())
        except Exception:
            receipt['signalAudit'][league] = {'status':'unavailable'}
    for league in ('nba','ncaab'):
        try:
            receipt['basketballSignals'][league] = signals(client,league)
        except Exception:
            receipt['basketballSignals'][league] = {'status':'unavailable'}
        try:
            receipt['seasonArchive'][league] = archive(client, league)
        except Exception:
            receipt['seasonArchive'][league] = {'status':'unavailable'}
        try:
            receipt['trainingResults'][league] = collect(client, league, limit=4)
        except Exception:
            receipt['trainingResults'][league] = {'status':'unavailable'}


def _refresh_coverage(db, receipt, now):
    # Re-read after research writes. Count only reports the matchup card can show.
    from . import season_comparison
    from .agent_cycle import coverage_receipt
    from .card_brief import card_brief, report_baseline, spread_index
    from .research_view import _reader_rows
    from .web_research import RESEARCH_PROVIDER, cached_research
    with db.read_scope():
        db.prefer_bulk_event_odds_history()
        for league, group in receipt['leagues'].items():
            rows = _reader_rows(db, league, now)[0]
            snap = db.latest('odds', f'{league}:spreads')
            index = spread_index(snap, now)
            db.prefetch_latest(RESEARCH_PROVIDER, (f"{league}:{r['eventId']}" for r in rows))
            linked = set()
            for row in rows:
                event = row['eventId']
                report = report_baseline(db, row, cached_research(db, league, event), now)
                if (card_brief(row, report, index, now) or {}).get('web'):
                    linked.add(event)
            counts = coverage_receipt(snap, rows, now, web_events=linked)
            if league in ('nba', 'ncaab'):
                ratings = season_comparison.index(db, league, now)
                group['coverage']['ownerSeasonComparisons'] = sum(
                    season_comparison.compare(row, ratings, now) is not None for row in rows)
            for key in ('upcomingBriefs', 'withVerifiedContext', 'withLinkedResearch', 'marketOnly'):
                group['coverage'][key] = counts[key]


def _research(client, receipt, now, upcoming=None):
    try:
        from .ai_budget import reconcile_search_receipts, research_window_minutes
        receipt['researchWindowMinutes'] = research_window_minutes()
        receipt['researchSpendControl'] = 'openai' if provider_managed() else 'local'
        receipt['reconciledSearches'] = reconcile_search_receipts(client.store)
        if upcoming is None:
            # Without a new market scan require a fresh, exact provider listing.
            # Never transfer a saved report across a changed opponent or time.
            from .legacy_schedule import provider_schedule
            from .fixture_coverage import identity
            listed = {(r['eventId'], identity(r)) for league in LEAGUES
                      for r in provider_schedule(client.store, league, now)}
            upcoming = [r for r in saved_upcoming_all(client.store, now)
                        if (r['eventId'], identity(r)) in listed]
        from .web_research import refresh_slate_research
        from .card_brief import spread_index, research_line
        indices = {name: spread_index(client.store.latest('odds', f'{name}:spreads'), now)
                   for name in LEAGUES}
        research_rows = []
        for row in upcoming:
            if row.get('sample'):
                continue
            index = indices[row['league']]
            line = research_line(row, index)
            research_rows.append({
                'league': row.get('league'), 'eventId': row.get('eventId'),
                'home': row.get('home'), 'away': row.get('away'), 'kickoff': row.get('kickoff'),
                'line': line, 'marketObservedAt': index[0].isoformat() if line is not None else None,
                'materialMove': bool(row.get('moves')),
                'edge': 0,
            })
        receipt['webResearch'] = [
            {'eventId': item.get('eventId'), 'state': item.get('state'), 'reason': item.get('reason')}
            for item in refresh_slate_research(client.store, research_rows, now)
        ]
    except Exception:
        receipt['webResearch'] = [{'state': 'unavailable', 'reason': 'research_failed'}]
        receipt['alerts'].append({'kind': 'web_research', 'detail': 'Live web research did not finish. The slate stays available.'})


def _record_validation(client, receipt):
    from .validation import register_due, grade_due
    try:
        at = client.clock()
        from .providers import request
        registrations = register_due(client.store, at, private_nfl=(
            receipt.get('mode') == 'live' and client.transport is request
            and os.getenv('JUJU_STAGING_ODDS_PILOT') == '1'))
        receipt['validationRegistrations'] = receipt.get('earlyRegistrations', 0) + len(registrations)
        grade_due(client.store, client.clock())
        receipt['validationStatus'] = 'ok'
        try:
            from .coverage_checkpoint import gaps
            receipt['forecastGaps'] = gaps(client.store,registrations)
        except Exception:
            receipt['forecastGaps'] = {'status':'unavailable'}
    except Exception:
        receipt.setdefault('alerts', []).append({'kind': 'validation_failure',
                                  'detail': 'Saved-data validation did not finish; check the worker logs.'})
        receipt['validationStatus'] = 'failed'


def _alert(db, receipt, now):
    hook = os.getenv('JUJU_ALERT_WEBHOOK', '').strip()
    if not hook or not receipt.get('alerts'):
        return
    from .notifications import claim_batch
    try:
        batch = claim_batch(db, receipt['alerts'], now)
    except Exception:
        receipt['alerts'].append({'kind':'alert_hook_failed','detail':'Alert claim could not be saved.'})
        return
    receipt['notificationAttempts'] = len(batch)
    if not batch:
        return
    try:
        from urllib.request import Request, urlopen
        body = json.dumps({'service': 'juju-worker', 'alerts': batch}).encode()
        urlopen(Request(hook, data=body, headers={'Content-Type': 'application/json'}), timeout=10)
    except OSError:
        receipt.setdefault('alerts', []).append({'kind': 'alert_hook_failed', 'detail': 'Alert webhook could not be reached.'})


def dispatch_delay(now):
    """A prestarted half-hour cron waits outside the DB and provider locks."""
    minute = now.minute % 30
    if 20 <= minute < 25:
        return (25 - minute) * 60 - now.second - now.microsecond / 1_000_000
    return 0


def main(argv=None):
    role = os.getenv('JUJU_RUNTIME_ROLE')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, help='SQLite path; ignored when DATABASE_URL is set.')
    parser.add_argument('--collect', action='store_true')
    parser.add_argument('--college-official-notes', action='store_true')
    parser.add_argument('--interval', type=int, default=os.getenv('JUJU_WORKER_INTERVAL', '300' if role == 'worker' else '0'),
                        help='Seconds between cycles. 0 runs once.')
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args(argv)
    execution = worker_execution() if role == 'worker' else 'manual' if args.once or args.interval <= 0 else 'continuous'
    cadence = max(0, args.interval) if execution != 'manual' else 0
    interval = cadence if execution == 'continuous' else 0
    if role == 'web':
        parser.error('The standalone web service cannot run the worker.')
    if role == 'worker':
        if execution == 'continuous' and (args.once or not recurring_interval(cadence)):
            parser.error('The continuous worker must run at a 30–3600 second interval.')
        if execution == 'cron' and (not args.once or not 300 <= cadence <= 3600
                                    or cadence != int(os.getenv('JUJU_WORKER_INTERVAL','300'))):
            parser.error('The externally scheduled worker requires --once and its explicitly configured cadence.')
        if execution not in ('continuous', 'cron'):
            parser.error('Invalid standalone worker execution mode.')
        from .runtime_preflight import validate_environment
        try:
            validate_environment()
        except ValueError:
            parser.error('Standalone worker configuration is invalid.')
    os.umask(0o077)
    launched = None
    if (role == 'worker' and execution == 'cron' and cadence == 1800
            and args.collect and os.getenv('JUJU_STAGING_ODDS_PILOT') == '1'):
        launched = utcnow()
        delay = dispatch_delay(launched)
        print(json.dumps({'launchedAt':launched.isoformat(), 'dispatchWaitSeconds':delay}), flush=True)
        if delay:
            time.sleep(delay)
    store = open_store(args.db)
    if launched:
        from .forecast_dispatch import forecast_wait
        try:
            extra = forecast_wait(store, utcnow())
        except Exception:
            # A bad or unavailable schedule must never block the normal scan.
            extra = 0
        if extra:
            time.sleep(extra)
            delay += extra
    client = Providers(store)
    if launched:
        client.launch_time = launched
        client.dispatch_wait = delay
    while True:
        try:
            receipt = cycle(client, collect=args.collect, college_official_notes=args.college_official_notes,
                            interval_seconds=cadence, execution_mode=execution)
            print(json.dumps(receipt, allow_nan=False))
        except Exception as exc:
            # Do not emit connection strings, keys or raw provider responses.
            print(json.dumps({"status":"failed","category":type(exc).__name__}),flush=True)
            if interval <= 0:
                raise SystemExit(1)
        if execution == 'cron' and not (
                receipt.get('status') in ('ok', 'held', 'budget_blocked')
                and receipt.get('validationStatus') == 'ok'):
            # Completed, persisted holds are operationally healthy but do not
            # mark odds fresh or lift acquisition controls. Genuine failures,
            # skipped/unpersisted holds and unsuccessful grading still fail.
            raise SystemExit(1)
        if interval <= 0:
            break
        time.sleep(interval)


if __name__ == '__main__':
    main()
