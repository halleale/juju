"""Offline NFL spread research. Closing archive only; never publishes picks."""
import argparse
import csv
import hashlib
import json
from collections import defaultdict, deque
from datetime import date, timedelta
from math import exp, isfinite, log
from pathlib import Path

from .briefing import break_even

START = 2011
TEST_START = 2022
TEST_END = 2025


def number(value):
    try:
        n = float(value)
        return n if isfinite(n) else None
    except (ValueError, TypeError):
        return None


def clip(x, limit):
    return max(-limit, min(limit, x))


def samples(rows):
    games = {}
    for r in rows:
        if r.get('game_type') != 'REG':
            continue
        try:
            season, day = int(r['season']), date.fromisoformat(r['gameday'])
        except (KeyError, TypeError, ValueError):
            continue
        home, away = [number(r.get(k)) for k in ('home_score', 'away_score')]
        if (season < START or any(v is None or v < 0 or not v.is_integer() for v in (home, away))
                or not all(r.get(k) for k in ('game_id', 'home_team', 'away_team'))
                or r['home_team'] == r['away_team']):
            continue
        if r['game_id'] in games:
            raise ValueError('Duplicate final game ID')
        games[r['game_id']] = (day, season, r, home-away)

    ordered = sorted(games.values(), key=lambda g: (g[0], g[2]['game_id']))
    history = defaultdict(lambda: deque(maxlen=8))
    i = 0
    for day, season, row, margin in ordered:
        # Skip same-day and prior-day results to avoid arbitrary kickoff order or late finishes.
        while i < len(ordered) and ordered[i][0] + timedelta(days=1) < day:
            old_day, _, old, old_margin = ordered[i]
            history[old['home_team']].append((old_day, clip(old_margin, 28)))
            history[old['away_team']].append((old_day, clip(-old_margin, 28)))
            i += 1
        home, away = [list(history[row[k]]) for k in ('home_team', 'away_team')]
        if min(len(away), len(home)) < 4:
            continue
        form = (sum(v for _, v in home)/len(home) - sum(v for _, v in away)/len(away))/14
        rest = clip((away[-1][0]-home[-1][0]).days, 7)/7
        spread = number(row.get('spread_line'))  # nflverse positive = home expected to win by this margin
        ha, aa = [number(row.get(k)) for k in ('home_spread_odds', 'away_spread_odds')]
        if (spread is None or abs(spread) > 35 or spread % 1 != .5
                or any(v is None or not 100 <= abs(v) <= 1000 or not v.is_integer() for v in [ha, aa])):
            continue
        home_price, away_price = break_even(ha), break_even(aa)
        total = home_price + away_price
        if 1 <= total <= 1.15:
            yield (season, home_price/total, (form, rest), int(margin > spread))


def forecast(market, features, weights):
    offset = log(market/(1-market)) + sum(x*w for x,w in zip(features, weights))
    return 1/(1+exp(-offset))


def fit(rows):
    weights = [0., 0.]
    for _ in range(200):
        grad = [0., 0.]
        for _, market, features, y in rows:
            error = forecast(market, features, weights) - y
            for j, x in enumerate(features):
                grad[j] += x*error
        weights = [clip(w - .15*(grad[j]/len(rows) + .05*w), 1) for j,w in enumerate(weights)]
    return weights


def metrics(pairs):
    return {'games': len(pairs), 'brier': sum((p-y)**2 for p,y in pairs)/len(pairs),
            'logLoss': -sum(log(p if y else 1-p) for p,y in pairs)/len(pairs)}


def evaluate(rows):
    train = [r for r in rows if r[0] < TEST_START]
    test = [r for r in rows if TEST_START <= r[0] <= TEST_END]
    base = dict(scope='historical_close_proxy', target='NFL regular-season half-point spreads',
                testSeasons=[TEST_START, TEST_END], trainGames=len(train), testGames=len(test),
                liveRecommendationsEnabled=False)
    if len(train) < 500 or len(test) < 300:
        return {**base, 'status': 'insufficient_data'}
    weights = fit(train)

    def compare(subset):
        a = metrics([(p, y) for _,p,_,y in subset])
        b = metrics([(forecast(p, x, weights), y) for _,p,x,y in subset])
        return dict(market=a, challenger=b,
                    challengerLowerOnBoth=b['brier'] < a['brier'] and b['logLoss'] < a['logLoss'])

    return {**base, 'status': 'research_only', **compare(test),
            'bySeason': {s: compare([g for g in test if g[0] == s]) for s in sorted({g[0] for g in test})},
            'features': dict(zip(('recent_scoring_margin', 'days_rest_difference'), weights)),
            'excluded': ['injury', 'weather', 'news', 'ticket and money splits'],
            'limitations': ['Archived closing lines, not earlier as-of quotes',
                            'Historical result vintages not independently verified',
                            'No conclusions about profitability or earlier offer availability']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('games_csv', type=Path, help='Local nflverse nfldata games.csv')
    args = parser.parse_args()
    with args.games_csv.open(encoding='utf-8', newline='') as file:
        result = evaluate(list(samples(csv.DictReader(file))))
    result['sourceSha256'] = hashlib.sha256(args.games_csv.read_bytes()).hexdigest()
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
