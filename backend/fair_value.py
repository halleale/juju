"""Pinnacle no-vig fair value and best available US offer. Diagnostic only."""
from .briefing import break_even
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
    if market == 'Total':
        over = next((q for q in rows if q.get('selection') == 'Over'), None)
        under = next((q for q in rows if q.get('selection') == 'Under'), None)
        return over, under
    home_q = next((q for q in rows if q.get('selection') == home), None)
    away_q = next((q for q in rows if q.get('selection') == away), None)
    return home_q, away_q


def _best_us_offer(quotes, market):
    us_quotes = [q for q in quotes if q.get('bookKey') in US_BOOKS and q.get('market') == market]
    best = None
    for quote in us_quotes:
        if best is None:
            best = quote
            continue
        quote_line = quote.get('line')
        best_line = best.get('line')
        if market == 'Spread' and quote_line is not None and best_line is not None and quote_line != best_line:
            # A higher spread number is the better offer for that selection.
            if quote_line > best_line:
                best = quote
            continue
        if quote['odds'] > best['odds']:
            best = quote
    return best


def sharp_fair_value(quotes, *, home, away, market='Spread'):
    """Return Pinnacle no-vig fair prices and the best US book offer for the same market."""
    sharp_home, sharp_away = _pair(quotes, SHARP_BOOK, market, home, away)
    if not sharp_home or not sharp_away:
        return {'state': 'sharp_unavailable', 'bookKey': SHARP_BOOK, 'market': market}
    fair = no_vig_pair(sharp_home['odds'], sharp_away['odds'])
    if not fair:
        return {'state': 'sharp_unavailable', 'bookKey': SHARP_BOOK, 'market': market}
    best = _best_us_offer(quotes, market)
    home_fair, away_fair = fair
    if market == 'Total':
        selection_fair = home_fair if (best or {}).get('selection') == 'Over' else away_fair
    else:
        selection_fair = home_fair if (best or {}).get('selection') == home else away_fair
    edge = None
    if best and selection_fair is not None:
        edge = selection_fair - break_even(best['odds'])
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
        'recommendationsEnabled': False,
    }
