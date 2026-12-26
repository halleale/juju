"""Pinnacle no-vig fair value and best available US offer. Diagnostic only."""
from .briefing import break_even
from math import isfinite
from .odds_config import SHARP_BOOK, US_BOOKS


def american_implied(odds):
    if not isinstance(odds, int) or abs(odds) < 100:
        return None
    return 100 / (odds + 100) if odds > 0 else abs(odds) / (abs(odds) + 100)


def no_vig_pair(first_odds, second_odds):
    first, second = american_implied(first_odds), american_implied(second_odds)
    if first is None or second is None:
        return None
    total = first + second
    if total <= 0:
        return None
    return first / total, second / total


def _pair(quotes, book, market, home, away):
    rows = [q for q in quotes if q.get('bookKey') == book and q.get('market') == market]
    def unique(side):
        matches = [q for q in rows if q.get('selection') == side]
        return matches[0] if len(matches) == 1 else None
    return (unique('Over'), unique('Under')) if market == 'Total' else (unique(home), unique(away))


def _comparable_us_offers(quotes, market, sharp_home, sharp_away):
    lines = {q['selection']: q.get('line') for q in (sharp_home, sharp_away)}
    return [q for q in quotes if q.get('bookKey') in US_BOOKS and q.get('market') == market
            and q.get('selection') in lines and q.get('line') == lines[q['selection']]
            and american_implied(q.get('odds')) is not None]


def sharp_fair_value(quotes, *, home, away, market='Spread'):
    """Return Pinnacle no-vig fair prices and the best US book offer for the same market."""
    sharp_home, sharp_away = _pair(quotes, SHARP_BOOK, market, home, away)
    if not sharp_home or not sharp_away:
        return {'state': 'sharp_unavailable', 'bookKey': SHARP_BOOK, 'market': market}
    first, second = sharp_home.get('line'), sharp_away.get('line')
    if (type(first) not in (int, float) or type(second) not in (int, float)
            or not isfinite(first) or not isfinite(second)
            or (market == 'Spread' and first != -second) or (market == 'Total' and first != second)):
        return {'state': 'sharp_unavailable', 'bookKey': SHARP_BOOK, 'market': market}
    fair = no_vig_pair(sharp_home['odds'], sharp_away['odds'])
    if not fair:
        return {'state': 'sharp_unavailable', 'bookKey': SHARP_BOOK, 'market': market}
    home_fair, away_fair = fair
    # Whole-point quotes can push: a two-sided implied probability is conditional
    # on a decided result, not an unconditional cover probability.
    candidates = _comparable_us_offers(quotes, market, sharp_home, sharp_away)
    def difference(q):
        probability = home_fair if q['selection'] == sharp_home['selection'] else away_fair
        return probability - break_even(q['odds'])
    best = max(candidates, key=difference, default=None)
    edge = difference(best) if best is not None and first % 1 else None
    return {
        'state': 'observed',
        'bookKey': SHARP_BOOK,
        'market': market,
        'fairHomeProb': round(home_fair, 4),
        'fairAwayProb': round(away_fair, 4),
        'fairHomeLine': sharp_home.get('line'),
        'fairAwayLine': sharp_away.get('line'),
        'sharpHomeOdds': sharp_home['odds'],
        'sharpAwayOdds': sharp_away['odds'],
        'bestUsOffer': None if not best else {
            'bookKey': best['bookKey'], 'selection': best['selection'],
            'line': best.get('line'), 'odds': best['odds'],
        },
        'edgeVsSharp': None if edge is None else round(edge, 4),
        'comparisonBasis': 'same_side_same_number',
        'probabilityBasis': 'market_implied_not_model',
        'recommendationsEnabled': False,
    }
