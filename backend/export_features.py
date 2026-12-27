"""Export a labeled, point-in-time research dataset from saved receipts only."""
import argparse
import json
from .store import open_store, utcnow
from .validation import report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--league',choices=('nfl','nba','ncaab'),required=True)
    parser.add_argument('--days',type=int,default=28)
    parser.add_argument('--db')
    args = parser.parse_args()
    if not 1<=args.days<=365:
        parser.error('Specify an evaluation period from 1 to 365 days.')
    payload = report(open_store(args.db),args.league,utcnow(),args.days,include_feature_rows=True)
    print(json.dumps({'league':args.league,'historyLimited':payload['validationHistoryLimited'],
                      'featureDataset':payload['featureDataset']},allow_nan=False,sort_keys=True))


if __name__ == '__main__':
    main()
