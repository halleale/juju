"""Deterministic, pregame research. Movement is evidence, not an edge estimate."""
from collections import defaultdict
from datetime import timedelta

from .providers import quote_status, timestamp

TARGET = 'nfl:spreads'
RULESET = 'nfl_spread_movement_v1'
MAX_GAP = timedelta(minutes=15)
MAX_INJURY_AGE = timedelta(minutes=15)


def active_quotes(snapshot, now):
    if not snapshot:
        return {}
    buckets = defaultdict(list)
    for q in snapshot['data']['quotes']:
        if (q['market'] == 'Spread' and q['selection'] in (q['home'], q['away']) or
                q['market'] == 'Total' and q['selection'] in ('Over', 'Under')) and quote_status(q, now) == 'current':
            buckets[q['eventId'], q['bookKey'], q['selection']].append(q)
    # Ambiguous duplicates/alternate lines cannot be treated as a main-line move.
    return {key: rows[0] for key, rows in buckets.items() if len(rows) == 1}


def break_even(odds):
    return -odds / (100 - odds) if odds < 0 else 100 / (100 + odds)


def build_findings(snapshot, prior, injury_checks, league='nfl'):
    at = timestamp(snapshot['ingestedAt'])
    old_at = timestamp(prior['ingestedAt']) if prior else None
    eligible = old_at is not None and timedelta(0) < at - old_at <= MAX_GAP
    old = active_quotes(prior, old_at) if eligible else {}
    current = active_quotes(snapshot, at)
    moves = defaultdict(list)
    compared = defaultdict(int)
    events = {}
    for q in snapshot['data']['quotes']:
        if timestamp(q['kickoff']) > at:
            events[q['eventId']] = q
    for key, q in current.items():
        before = old.get(key)
        if not before or any(q[k] != before[k] for k in ('kickoff', 'home', 'away')):
            continue
        updated, previous = timestamp(q['providerUpdatedAt']), timestamp(before['providerUpdatedAt'])
        if updated < previous:
            continue
        moved = q['line'] != before['line'] or q['odds'] != before['odds']
        if moved and updated == previous:
            continue
        compared[q['eventId']] += 1
        delta = abs(q['line']-before['line'])
        price_delta = abs(break_even(q['odds'])-break_even(before['odds']))
        kind = 'spread' if delta >= .5 else 'price' if delta == 0 and price_delta >= .02 else None
        if kind:
            enters_or_clears_key = any(min(q['line'], before['line']) <= n <= max(q['line'], before['line'])
                                       for n in (-7, -3, 3, 7)) and kind == 'spread' and league == 'nfl' and q['market'] == 'Spread'
            moves[q['eventId']].append({
                'kind': kind, 'eventId': q['eventId'], 'selection': q['selection'],
                'bookKey': q['bookKey'], 'fromLine': before['line'], 'toLine': q['line'],
                'fromOdds': before['odds'], 'toOdds': q['odds'],
                'fromUpdatedAt': before['providerUpdatedAt'], 'toUpdatedAt': q['providerUpdatedAt'],
                'keyNumber': enters_or_clears_key,
            })
    results = []
    for event, q in events.items():
        evidence = sorted(moves[event], key=lambda m: (
            not m['keyNumber'], m['kind'] != 'spread',
            -abs(m['toLine']-m['fromLine']),
            -abs(break_even(m['toOdds'])-break_even(m['fromOdds'])),
            m['bookKey'], m['selection']))
        results.append({
            'eventId': event, 'kickoff': q['kickoff'],
            'state': 'change' if evidence else 'pass' if compared[event] else 'insufficient',
            'comparedQuotes': compared[event], 'moves': evidence,
            'injuries': injury_checks.get(event) if evidence else None,
        })
    return results


def publish_briefing(db, snapshot, prior, injury_checks, published_at, event_id=None, league='nfl', market='spreads'):
    rows = [r for r in build_findings(snapshot, prior, injury_checks, league) if published_at < timestamp(r['kickoff'])]
    if event_id is not None:
        rows = [row for row in rows if row['eventId'] == event_id]
    db.save_briefing(snapshot, prior, RULESET if (league,market) == ('nfl','spreads') else f'{league}_{market}_movement_v1', rows, published_at)


def public_findings(db, snapshot, now):
    recorded = db.briefing(snapshot['snapshotId'])
    if not recorded:
        return []
    eligible = active_quotes(snapshot, now)
    results = []
    for row in recorded:
        if now >= timestamp(row['kickoff']):
            continue
        moves = [m for m in row['moves'] if (m['eventId'], m['bookKey'], m['selection']) in eligible]
        injuries = row['injuries']
        if injuries and now - timestamp(injuries['checkedAt']) > MAX_INJURY_AGE:
            injuries = None
        state = row['state'] if moves or row['state'] != 'change' else 'insufficient'
        if not any(key[0] == row['eventId'] for key in eligible):
            state = 'insufficient'
        results.append({**row, 'moves': moves, 'state': state, 'injuries': injuries if moves else None})
    return results
