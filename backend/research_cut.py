"""Reconstruct one historical pregame decision from saved data. Read-only."""
import argparse
import json
import math
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from statistics import median

from .analysis import paired_quote
from .briefing import break_even, MAX_INJURY_AGE
from .providers import quote_status, timestamp
from .nba_injuries import for_game as nba_for_game, report_coverage
from .store import utcnow

SCOPE = 'nfl:spreads'  # Legacy default for earlier replay workflows.
LEAGUES = ('nfl', 'nba', 'ncaab')
MARKETS = {'spreads':'Spread', 'totals':'Total'}


def snapshot_at(db, provider, target, at):
    # SQLite's time precision can round. Check the exact parsed time again.
    rows = db.execute('''SELECT id,at,body FROM snapshots WHERE provider=? AND target=?
        AND julianday(at)<=julianday(?) ORDER BY julianday(at) DESC,id DESC''',
        (provider, target, at.isoformat()))
    candidate = next((r for r in rows if (when := timestamp(r[1])) and when <= at), None)
    if candidate:
        return {'id': candidate[0], 'at': timestamp(candidate[1]), 'data': json.loads(candidate[2])}
    return None


def known_context(db, event, teams, kickoff, at, snapshot_id, league, market):
    snap = snapshot_at(db, 'verified-context', f'{league}:{event}', at)
    observations = []
    if snap and snap['data'].get('teams') == teams and timestamp(snap['data'].get('kickoff')) == kickoff:
        for row in snap['data']['entries']:
            observed, valid = timestamp(row.get('observedAt')), timestamp(row.get('validThrough'))
            original = timestamp(row.get('recordedAt')) if 'recordedAt' in row else snap['at']
            if observed and original and valid and observed <= original <= snap['at'] <= at < valid <= kickoff:
                if row.get('market') in (None, market):
                    observations.append({**row, 'recordedAt': original.isoformat(), 'sourceSnapshotId': snap['id']})
    if league != 'nfl':
        return observations
    official = db.execute('''SELECT published_at,body FROM pregame_briefings
        WHERE snapshot_id=?''', (snapshot_id,)).fetchone()
    published = timestamp(official[0]) if official else None
    if published and published <= at:
        for row in json.loads(official[1]):
            report = row.get('injuries')
            if row['eventId'] == event and timestamp(row.get('kickoff')) == kickoff and report:
                checked = timestamp(report.get('checkedAt'))
                if checked and checked <= published <= at and at-checked <= MAX_INJURY_AGE:
                    observations.append({'kind': 'availability', 'report': report,
                                         'recordedAt': published.isoformat(), 'sourceSnapshotId': snapshot_id})
                break
    return observations


def reconstruct(db, event, at, league='nfl', market='spreads'):
    if league not in LEAGUES or market not in MARKETS:
        raise ValueError('Unsupported research league or market')
    scope = f'{league}:{market}'
    response = {'schema': 2, 'eventId': event, 'cutoff': at.isoformat(), 'scope': scope,
                'publishPicks': False, 'quotes': [], 'context': []}
    snap = snapshot_at(db, 'odds', scope, at)
    if snap is None:
        return {**response, 'status': 'no_saved_scan'}
    q_all = [q for q in snap['data']['quotes'] if q['eventId'] == event]
    response['oddsSnapshotId'] = snap['id']
    response['oddsRecordedAt'] = snap['at'].isoformat()
    if not q_all:
        return {**response, 'status': 'event_not_on_scan'}
    identities = {(q['away'], q['home'], timestamp(q['kickoff'])) for q in q_all}
    if len(identities) != 1:
        return {**response, 'status': 'ambiguous_event'}
    away, home, kickoff = next(iter(identities))
    if not kickoff or at >= kickoff:
        return {**response, 'status': 'not_pregame'}
    response['teams'], response['kickoff'] = [away, home], kickoff.isoformat()
    response['context'] = known_context(db, event, [away, home], kickoff, at, snap['id'], league, market)
    if league == 'nba':
        nba = snapshot_at(db, 'nba-official', 'injuries', at)
        source = nba['data'] if nba and (published := timestamp(nba['data'].get('publishedAt'))) and published <= nba['at'] else None
        coverage = report_coverage(source, q_all[0], at)
        response['nbaReportCoverage'] = coverage
        if coverage['teamsWithListedStatus']:
            response['context'].extend({**row, 'recordedAt': nba['at'].isoformat(), 'sourceSnapshotId': nba['id']}
                                       for row in nba_for_game(source, q_all[0], at))
    book = {}
    duplicates = set()
    for q in q_all:
        if (q['market'] != MARKETS[market]
                or q['selection'] not in ((home, away) if market == 'spreads' else ('Over', 'Under'))
                or quote_status(q, at) != 'current'
                or timestamp(q['providerUpdatedAt']) > snap['at']):
            continue
        if not isinstance(q['line'], (int, float)) or not math.isfinite(q['line']):
            continue
        if type(q['odds']) is not int or not 100 <= abs(q['odds']) <= 10000:
            continue
        key = (event, q['bookKey'], q['selection'])
        if key in book:
            duplicates.add(key)
        book[key] = q
    for key in duplicates:
        book.pop(key)
    for q in book.values():
        refs = []
        if q['line'] % 1 == .5:
            for other in book.values():
                if (q['bookKey'] == other['bookKey'] or q['selection'] != other['selection']
                        or q['line'] != other['line']):
                    continue
                opposite = paired_quote(book, other)
                if opposite:
                    p, n = (break_even(x['odds']) for x in (other, opposite))
                    if 1 <= p+n <= 1.15:
                        refs.append({'bookKey': other['bookKey'], 'at': other['providerUpdatedAt'],
                                     'fair': p/(p+n)})
        response['quotes'].append({k:q[k] for k in ('bookKey', 'selection', 'line', 'odds', 'providerUpdatedAt')} |
                                  {'marketProbability': median(x['fair'] for x in refs) if len(refs) >= 2 else None,
                                   'benchmarkSources': refs if len(refs) >= 2 else []})
    response['status'] = 'usable' if any(q['marketProbability'] is not None for q in response['quotes']) else 'incomplete'
    return response


def read_cut(path, event, at, league='nfl', market='spreads'):
    # Always open a read-only connection, not Store(), which initializes tables.
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)) as db:
        return reconstruct(db, event, at, league, market)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--event', required=True)
    parser.add_argument('--league', choices=LEAGUES, default='nfl')
    parser.add_argument('--market', choices=MARKETS, default='spreads')
    parser.add_argument('--at', required=True, help='Explicit ISO-8601 cutoff with timezone')
    args = parser.parse_args()
    at = timestamp(args.at)
    if not at or at > utcnow():
        parser.error('Use an explicit cutoff in the past, with timezone.')
    try:
        output = read_cut(args.db, args.event, at, args.league, args.market)
    except sqlite3.Error:
        parser.exit(1, 'Could not read a Juju research database.\n')
    print(json.dumps(output, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
