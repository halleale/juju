import argparse
import json
from pathlib import Path
import os

from .evidence import ingest
from .providers import ProviderError, Providers, timestamp
from .scan import collect
from .weather import collect_weather
from .store import BudgetExceeded, Store, utcnow


def main():
    parser = argparse.ArgumentParser(description='Collect shared football research snapshots; keys stay on the server.')
    parser.add_argument('provider', choices=['odds', 'cfbd', 'nflverse', 'briefing', 'context', 'weather'])
    parser.add_argument('--league', choices=['nfl', 'ncaaf', 'nba', 'ncaab'], default='nfl')
    parser.add_argument('--market', choices=['all', 'spreads', 'totals'], default='all')
    parser.add_argument('--year', type=int)
    parser.add_argument('--week', type=int)
    parser.add_argument('--event', help='Provider event ID for a bounded private briefing window')
    parser.add_argument('--kickoff', help='Verified kickoff, ISO 8601 with timezone')
    parser.add_argument('--file', help='Reviewed JSON evidence bundle for one game')
    args = parser.parse_args()
    client = Providers(Store(os.getenv('RESEARCH_DB_PATH', '.data/research.sqlite')))
    try:
        if args.provider in ('context','weather'):
            if not args.file or not args.event or args.league not in ('nfl','nba','ncaab'):
                parser.error('context/weather requires --file, --event, and league nfl, nba or ncaab')
            with Path(args.file).open(encoding='utf-8') as f:
                data = json.loads(f.read(65000))
            if args.provider == 'weather':
                if args.league != 'nfl':
                    parser.error('outdoor kickoff weather is NFL-only')
                collect_weather(client.store, args.event, data, utcnow())
            else:
                ingest(client.store, args.league, args.event, data, utcnow())
            print('Reviewed evidence stored; no provider credits used.')
            return
        if args.provider == 'briefing':
            kickoff = timestamp(args.kickoff)
            if bool(args.event) != bool(args.kickoff) or (args.kickoff and not kickoff):
                parser.error('a window requires both --event and a valid --kickoff with timezone')
            print(f'{collect(client, args.event, kickoff, league=args.league, market='spreads' if args.market == 'all' else args.market)} new briefing snapshots recorded. No recommendations enabled.')
            return
        if args.provider == 'odds':
            snapshot = client.odds(args.league, args.market)
        elif args.provider == 'cfbd':
            if args.year is None or args.week is None:
                parser.error('cfbd requires --year and --week')
            snapshot = client.college(args.year, args.week)
        else:
            if args.year is None:
                parser.error('nflverse requires --year')
            snapshot = client.nfl_schedule(args.year)
    except (ProviderError, BudgetExceeded, ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(1, f'{error}\n')
    print(f'Snapshot {snapshot["snapshotId"]} available; keys are not included. Recommendations remain disabled.')
    if args.provider == 'odds':
        quotes = snapshot['data']['quotes']
        scopes = {scope: sum(q['timestampScope'] == scope for q in quotes) for scope in ('market', 'book', 'unknown')}
        print(f'{len(quotes)} quotes; provider timestamp scopes: {scopes}.')


if __name__ == '__main__':
    main()
