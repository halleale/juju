"""Private basketball features computed only from validated pregame inputs."""
from math import sqrt
from statistics import median

from .odds_config import BOOK_NAMES
from .providers import timestamp

EXTRA = ['field_goals_made', 'three_point_field_goals_made', 'defensive_rebounds']
METRICS = ('effectiveFg', 'turnoverRate', 'offensiveReboundRate', 'freeThrowRate')


def components(team, opponent):
    """Numerators and denominators, pooled across games before division."""
    made, threes, defensive = (team.get(k) for k in EXTRA)
    if not all(type(n) is int and 0 <= n <= 180 for n in (made, threes, defensive)):
        return None
    shots, ft = team['field_goals_attempted'], team['free_throws_attempted']
    if not shots or not threes <= made <= shots or 2 * made + threes > team['team_score']:
        return None
    turnovers = team['total_turnovers']
    boards = team['offensive_rebounds']
    return ((made + .5 * threes, shots), (turnovers, shots + .44 * ft + turnovers),
            (boards, boards + opponent['defensive_rebounds']), (ft, shots))


def rates(games):
    if len(games) < 3:
        return {}
    output = {}
    for i, name in enumerate(METRICS):
        for side, suffix in enumerate(('', 'Allowed')):
            numerator, denominator = map(sum, zip(*(g[side][i] for g in games)))
            if denominator:
                output[name + suffix] = numerator / denominator
    return output


def matchups(home, away):
    # Geometric mean pairs each offense with what the opposing defense allowed.
    # These are descriptive interactions, not calibrated forecasts.
    result = {}
    for key in METRICS:
        allowed = key + 'Allowed'
        if all(k in team for team in (home, away) for k in (key, allowed)):
            h = sqrt(home[key] * away[allowed])
            a = sqrt(away[key] * home[allowed])
            result[key] = dict(home=h, away=a, homeMinusAway=h-a)
    return result


def consensus(pairs, book, cutoff):
    """Use at least three distinct other brands, excluding ambiguous aliases."""
    reference = pairs[book]
    candidates = {}
    for key, pair in pairs.items():
        brand = BOOK_NAMES[key]
        if brand == BOOK_NAMES[book]:
            continue
        candidates[brand] = None if brand in candidates else pair

    def exact(pair):
        return all(timestamp(q.get('capturedAt')) == cutoff for q in pair[:2])

    others = [p for p in candidates.values() if p and exact(p)]
    if len(others) < 3 or not exact(reference):
        return {}
    line = reference[0]['line']
    lines = [p[0]['line'] for p in others]
    prices = [p[2] for p in others if p[0]['line'] == line]
    out = dict(otherBooks=len(lines), homeLineVsMedian=line-median(lines),
               sameLineBooks=len(prices))
    if len(prices) >= 3:
        out['homeNoVigGap'] = median(prices) - reference[2]
    return out
