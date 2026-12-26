"""Check the running worker and stored controls independently (no provider I/O).

Exit 0 if a recent successful saved-data cycle exists, 2 if unhealthy, 1 if
the database/schema cannot be verified. Run from a separately monitored service.
"""
import argparse
import json
from .operational_status import worker_health, budget_health, archive_inventory, pregame_alerts
from .store import open_store, utcnow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',help='Existing local offline database only')
    parser.add_argument('--inventory',action='store_true')
    args = parser.parse_args()
    try:
        db = open_store(args.db,initialize=False)
        db.check_ready()
        now = utcnow()
        result = {'worker':worker_health(db,now),'budget':budget_health(db,now),'pregameAlerts':pregame_alerts(db,now)}
        if args.inventory:
            result['archive'] = archive_inventory(db)
        print(json.dumps(result,allow_nan=False))
        return 0 if result['worker']['healthy'] else 2
    except Exception:
        print(json.dumps({'status':'database_unavailable_or_schema_unverified'}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
