"""Hosted research worker: bounded cycles, receipts, and missed-window logs."""
import argparse
from datetime import timedelta
import json
import os
from pathlib import Path
import time
import traceback

from .agent_cycle import run
from .learning import ensure_lifecycle, evaluate_slate
from .lessons import record_lessons
from .postmortem import weekly_postmortem
from .providers import ProviderError, Providers
from .reeval import monitor
from .research_view import saved_upcoming_all
from .odds_config import daily_credit_limit, monthly_credit_limit
from .store import BudgetExceeded, ResearchBusy, open_store, utcnow

LEAGUES = ('nfl', 'nba', 'ncaab')


def cycle(client, collect=False, college_official_notes=False, research=True, include_context=True):
    from .providers import request
    from .collection_control import worker_cycle
    try:
        # Always serialize prospective registration, research and saved-data writes.
        # Live transport additionally needs the dedicated provider/migration lock.
        with client.store.exclusive('agent'):
            if collect and client.transport is request:
                with worker_cycle(client.store):
                    return _cycle(client, collect, college_official_notes, research, include_context)
            return _cycle(client, collect, college_official_notes, research, include_context)
    except ResearchBusy:
        # A skipped request must not replace the active worker's health receipt.
        return {'status': 'busy', 'finishedAt': client.clock().isoformat(),
                'recommendationsEnabled': False, 'alerts': []}
    except BudgetExceeded as exc:
        return {'status': 'held', 'reason': str(exc), 'finishedAt': client.clock().isoformat(),
                'recommendationsEnabled': False}


def _cycle(client, collect, college_official_notes, research, include_context):
    started = client.clock()
    receipt = {
        'startedAt': started.isoformat(), 'mode': 'live' if collect else 'saved_replay',
        'intervalHintSeconds': int(os.getenv('JUJU_WORKER_INTERVAL', '300')),
        'budget': {
            'dailyLimit': daily_credit_limit(),
            'monthlyLimit': monthly_credit_limit(),
        },
        'leagues': {}, 'skipped': [], 'missed': [], 'alerts': [],
        'reevaluations': [], 'recommendationsEnabled': False,
    }
    # Schedule discovery is independent of odds quota and runs only in the
    # live worker. A public endpoint failure cannot interrupt market research.
    from .providers import request
    if collect and client.transport is request and os.getenv('JUJU_PUBLIC_SCHEDULE', '1') == '1':
        from .schedule_feed import collect_one, failure_reason
        receipt['scheduleDiscovery'] = {}
        for league in LEAGUES:
            try:
                receipt['scheduleDiscovery'][league] = collect_one(client, league)
            except (ProviderError, ValueError, OSError) as exc:
                receipt['scheduleDiscovery'][league] = {'status':'unavailable','reason':failure_reason(exc)}
    try:
        report = run(client, collect=collect, college_official_notes=college_official_notes, include_context=include_context, locked=True)
    except BudgetExceeded as exc:
        receipt.update(status='budget_blocked', error=str(exc), finishedAt=client.clock().isoformat())
        if collect and client.transport is request:
            from .collection_control import diagnose_held_quota
            diagnostic = diagnose_held_quota(client)
            if diagnostic:
                receipt['oddsQuotaDiagnostic'] = diagnostic
                receipt['finishedAt'] = client.clock().isoformat()
        client.store.save('scheduler-receipt', 'worker', receipt, client.clock())
        return receipt
    except (ProviderError, OSError, ValueError) as exc:
        receipt.update(status='failed', error=str(exc), finishedAt=client.clock().isoformat())
        receipt['alerts'].append({'kind': 'worker_failure', 'detail': str(exc)})
        client.store.save('scheduler-receipt', 'worker', receipt, client.clock())
        return receipt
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
    from .validation import register_due, grade_due
    now = client.clock()
    registered = register_due(client.store, now)
    grade_due(client.store, now)
    receipt['validationRegistrations'] = len(registered)
    upcoming = saved_upcoming_all(client.store, now)
    if research:
        try:
            from .web_research import refresh_slate_research
            research_rows = []
            for row in upcoming:
                if row.get('sample'):
                    continue
                offer = next((item for item in row.get('offers') or [] if item.get('selection') == row.get('home')), None)
                research_rows.append({
                    'league': row.get('league'), 'eventId': row.get('eventId'),
                    'home': row.get('home'), 'away': row.get('away'), 'kickoff': row.get('kickoff'),
                    'line': None if not offer else offer.get('line'),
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
    if upcoming:
        evaluate_slate(client.store, upcoming, now)
    now = client.clock()
    reevals = monitor(client.store, now, persist=True)
    receipt['reevaluations'] = [{'kind': e['kind'], 'eventId': e['eventId'], 'league': e['league'],
                                 'flipped': (e.get('thesisDiff') or {}).get('flipped')} for e in reevals]
    for event in reevals:
        receipt['alerts'].append({'kind': event['kind'], 'league': event.get('league'),
                                  'detail': event.get('detail')})
    receipt.update(status='ok', finishedAt=now.isoformat(),
                   oddsCreditsReserved=report.get('oddsCreditsReserved', 0),
                   durationSeconds=(now - started).total_seconds())
    client.store.save('scheduler-receipt', 'worker', receipt, now)
    _alert(receipt)
    return receipt


def _alert(receipt):
    hook = os.getenv('JUJU_ALERT_WEBHOOK', '').strip()
    if not hook or not receipt.get('alerts'):
        return
    try:
        from urllib.request import Request, urlopen
        body = json.dumps({'service': 'juju-worker', 'alerts': receipt['alerts']}).encode()
        urlopen(Request(hook, data=body, headers={'Content-Type': 'application/json'}), timeout=10)
    except OSError:
        receipt.setdefault('alerts', []).append({'kind': 'alert_hook_failed', 'detail': 'Alert webhook could not be reached.'})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, help='SQLite path; ignored when DATABASE_URL is set.')
    parser.add_argument('--collect', action='store_true')
    parser.add_argument('--college-official-notes', action='store_true')
    parser.add_argument('--interval', type=int, default=int(os.getenv('JUJU_WORKER_INTERVAL', '0')),
                        help='Seconds between cycles. 0 runs once.')
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    store = open_store(args.db)
    client = Providers(store)
    interval = 0 if args.once else max(0, args.interval)
    while True:
        try:
            receipt = cycle(client, collect=args.collect, college_official_notes=args.college_official_notes)
            print(json.dumps(receipt, allow_nan=False))
        except Exception:
            traceback.print_exc()
            if interval <= 0:
                raise SystemExit(1)
        if interval <= 0:
            break
        time.sleep(interval)


if __name__ == '__main__':
    main()
