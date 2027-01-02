"""Check the running worker and stored controls independently (no provider I/O).

Exit 0 if the selected checks pass, 2 if unhealthy or a release gate fails,
1 if the database/schema cannot be verified. Run from a separately monitored
service for worker health, or from the deployed web service for release checks.
"""
import argparse
import json
from .operational_status import collection_health, worker_health, budget_health, archive_inventory, pregame_alerts
from .providers import timestamp
from .release_verification import valid_revision, verify_staging_release
from .store import open_store, utcnow


def research_capacity(ai):
    """Operator-only budget arithmetic. Eligibility remains with the worker."""
    from .ai_budget import RESERVATION
    remaining = None
    if ai['pendingClaims']:
        state = 'pending_reconciliation'
    elif ai['ledgerState'] == 'provider_managed':
        return {'state':'provider_managed', 'remainingMicros':None, 'requiredMicros':0}
    elif ai['ledgerState'] != 'enabled':
        state = 'unverified_or_held'
    else:
        remaining = max(0, ai['capMicros'] - ai['accountedMicros'])
        state = 'insufficient_reservation' if remaining < RESERVATION else 'reservation_fits'
    return {'state': state, 'remainingMicros': remaining, 'requiredMicros': RESERVATION}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', help='Existing local offline database only')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--inventory', action='store_true')
    mode.add_argument('--probe', action='store_true', help='Only database readiness and worker heartbeat')
    mode.add_argument('--cadence', action='store_true', help='Replay the last seven days of observed starts')
    mode.add_argument('--settlements', action='store_true', help='Review saved decisions and scores without grading')
    mode.add_argument('--collection', action='store_true', help='Require active collection and check consecutive feed failures')
    mode.add_argument('--release', metavar='FULL_GIT_SHA', help='Verify a saved-data staging release')
    parser.add_argument('--odds-pilot', action='store_true', help='Verify the explicitly approved existing odds-only cron pilot instead of held staging')
    parser.add_argument('--since', help='Timezone-aware cutoff taken before starting the rollout')
    args = parser.parse_args(argv)
    now = utcnow()
    since = timestamp(args.since)
    if args.release:
        if args.db or not valid_revision(args.release) or not since or since >= now:
            parser.error('--release requires a full lowercase commit SHA, past timezone-aware --since, and hosted PostgreSQL')
    elif args.since is not None or args.odds_pilot:
        parser.error('--since and --odds-pilot require --release')
    try:
        db = open_store(args.db, initialize=False)
        with db.read_scope():
            if args.release:
                result = verify_staging_release(db, args.release, since, now, odds_pilot=args.odds_pilot)
                healthy = result['passed']
            elif args.cadence:
                from .cadence_replay import cadence_replay
                db.check_ready()
                result = cadence_replay(db, now)
                healthy = all(r['historySpansWeek'] and not r['historyLimitReached'] and r['games']
                              for r in result['leagues'].values())
            elif args.settlements:
                from .settlement_review import settlement_review
                db.check_ready()
                result = settlement_review(db, now)
                healthy = bool(result['rows']) and not result['limitedLeagues'] and all(r['reason'] == 'settled' for r in result['rows'])
            else:
                db.check_ready()
                result = {'worker': worker_health(db, now)}
                healthy = result['worker']['healthy']
                if args.collection:
                    result['collection'] = collection_health(db, now, result['worker'])
                    result['researchCapacity'] = research_capacity(budget_health(db, now)['ai'])
                    healthy = result['collection']['healthy']
                elif not args.probe:
                    result.update(budget=budget_health(db, now), pregameAlerts=pregame_alerts(db, now))
                    result['researchCapacity'] = research_capacity(result['budget']['ai'])
                    if args.inventory:
                        result['archive'] = archive_inventory(db)
        print(json.dumps(result, allow_nan=False))
        return 0 if healthy else 2
    except Exception:
        print(json.dumps({'status': 'database_or_release_configuration_unverified'}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
