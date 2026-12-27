"""Estimate future validation sample needs from saved, graded pilot records.

Read-only model diagnostics; no holdout activation, model promotion or calls
to sports/AI services. Use a separate future cohort for confirmation.
"""
import argparse
import json
from .store import open_store, utcnow
from .validation import report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--league', required=True, choices=('nfl','nba','ncaab'))
    p.add_argument('--minimum-improvement', required=True, type=float)
    p.add_argument('--pilot-days', type=int, default=28)
    p.add_argument('--db')
    args = p.parse_args()
    if not 1 <= args.pilot_days <= 365 or not 0 < args.minimum_improvement < 1:
        p.error('Specify a pilot duration of 1–365 days and a positive Brier improvement below 1.')
    now = utcnow()
    payload = report(open_store(args.db), args.league, now, args.pilot_days,
                     pilot_effect=args.minimum_improvement)
    print(json.dumps({'league': args.league, 'pilotEnd': now.isoformat(), 'pilotDays': args.pilot_days,
                      'estimates': payload['pilotSizing'], 'historyLimited': payload['validationHistoryLimited'],
                      'fixtureCoverage': payload['fixtureCoverage'],
                      'recommendationsEnabled': False, 'holdoutActivated': False}, sort_keys=True, allow_nan=False))


if __name__ == '__main__':
    main()
