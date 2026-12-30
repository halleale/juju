"""Offline retrospective spread replay, isolated from live grades and publication.

Run python -m backend.basketball_replay input.json. Supply league, scans (at,
quotes), and finals (eventId, kickoff, home, away, homeScore, awayScore,
neutral). Use reviewed regular-season archives. Venue comes from the archive.
In the absence of historical ingestion times, lag results by 24 hours. This
simulates availability and is not evidence of what the live worker knew.
"""
from collections import Counter, defaultdict
from datetime import timedelta
import json
from pathlib import Path

from .basketball_shadow_margin import CONFIG, basketball_forecast
from .pregame_features import BOOK_ORDER, _pairs
from .providers import timestamp
from .schedule_feed import ET, normalize, same_fixture
from .spread_shadow_mvp import evaluate


def _results(league, finals):
    counts = Counter(g['eventId'] for g in finals)
    for game in finals:
        tip = timestamp(game.get('kickoff'))
        if (not tip or counts[game['eventId']] != 1 or not game['eventId'].startswith('espn:' + league + ':')
                or type(game.get('neutral')) is not bool or normalize(game['home']) == normalize(game['away'])
                or not all(type(game.get(k)) is int and 0 < game[k] <= 250 for k in ('homeScore','awayScore'))
                or game['homeScore'] == game['awayScore']):
            continue
        available = tip + timedelta(days=1)
        yield dict(game, league=league, resultObservedAt=available.isoformat(),
                   providerUpdatedAt=available.isoformat())


def _offers(league, scans):
    for scan in sorted(scans, key=lambda s: timestamp(s['at'])):
        at = timestamp(scan['at'])
        if scan.get('sample'):
            continue
        groups = defaultdict(list)
        for q in scan['quotes']:
            tip = timestamp(q.get('kickoff'))
            if (q.get('league') == league and q.get('eventId') and tip and q.get('market') == 'Spread'
                    and timedelta(minutes=60) <= tip-at <= timedelta(minutes=75)):
                groups[q['eventId']].append(dict(q, capturedAt=scan['at']))
        for event, quotes in groups.items():
            row = quotes[0]
            if any(not all(q[k] == row[k] for k in ('home','away','kickoff')) for q in quotes):
                yield event, None
                continue
            pairs = _pairs(quotes, row, at)
            yield event, next((pairs[b][:2] for b in BOOK_ORDER if b in pairs), None)


def replay(league, scans, finals):
    if league not in CONFIG:
        raise ValueError('Basketball only')
    games = list(_results(league, finals))
    selected = {}
    for event, pair in _offers(league, scans):
        if not selected.get(event):
            selected[event] = pair
    skipped = Counter()
    matches = defaultdict(list)
    for event, pair in selected.items():
        if not pair:
            skipped['no_valid_pair'] += 1
            continue
        found = [g for g in games if same_fixture(g, pair[0])]
        if len(found) != 1:
            skipped['missing_or_ambiguous_final'] += 1
            continue
        matches[found[0]['eventId']].append((found[0], pair))

    rows = []
    for candidates in matches.values():
        if len(candidates) != 1:
            skipped['duplicate_fixture'] += len(candidates)
            continue
        game, (home, away) = candidates[0]
        at = timestamp(home['capturedAt'])
        tip = timestamp(home['kickoff'])
        history = [g for g in games if timestamp(g['resultObservedAt']) < at and g['eventId'] != game['eventId']]
        forecast = basketball_forecast(league, home['home'], home['away'], at, home['line'],
                                       history, neutral=game['neutral'])
        if not forecast:
            skipped['insufficient_history'] += 1
            continue
        verdict = evaluate(league, dict(eventId=home['eventId'], kickoff=home['kickoff'],
            frozenAt=home['capturedAt'], quote=home, oppositeQuote=away, model=forecast['model'],
            modelContext=dict(league=league,eventId=home['eventId'],homeLine=home['line'],
                              cutoff=(tip-timedelta(hours=1)).isoformat(),modelVersion='retrospective')))
        if verdict['status'] not in ('test_lean','test_pass'):
            skipped[verdict['reason']] += 1
            continue
        offer = verdict['evaluatedOffer']
        margin = game['homeScore'] - game['awayScore']
        adjusted = (margin if offer['selection'] == home['home'] else -margin) + offer['line']
        rows.append(dict(eventId=home['eventId'], date=tip.astimezone(ET).date().isoformat(),
                         offer=offer, status=verdict['status'], outcome='push' if not adjusted else
                         'cover' if adjusted > 0 else 'loss'))
    return dict(league=league, retrospective=True, recommendationsEnabled=False,
                candidates=len(selected), skipped=dict(skipped), allEvaluations=summary(rows),
                leans=summary([r for r in rows if r['status']=='test_lean']), rows=rows)


def summary(rows):
    decided = [r for r in rows if r['outcome'] != 'push']
    def brier(key):
        if decided:
            return sum((r['offer'][key] - (r['outcome']=='cover'))**2 for r in decided)/len(decided)
    wins = sum(r['outcome']=='cover' for r in decided)
    return dict(games=len(rows), days=len({r['date'] for r in rows}), wins=wins,
                losses=len(decided)-wins, pushes=len(rows)-len(decided),
                brier=brier('modelCoverGivenNoPush'), marketBrier=brier('marketCoverGivenNoPush'))


if __name__ == '__main__':
    import sys
    print(json.dumps(replay(**json.loads(Path(sys.argv[1]).read_text())), indent=2))
