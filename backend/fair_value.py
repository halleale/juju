"""Exact-market, no-vig market price diagnostics, never model probabilities."""
from math import isfinite

from .odds_config import SHARP_BOOK
from .providers import timestamp, quote_status
from .store import utcnow

REFERENCE_BOOK = 'draftkings'
CROSS_CHECK_BOOK = 'fanduel'


def american_implied(odds):
    if type(odds) is not int or abs(odds) < 100:
        return None
    return 100 / (odds + 100) if odds > 0 else abs(odds) / (abs(odds) + 100)


def no_vig_pair(first_odds, second_odds):
    first, second = american_implied(first_odds), american_implied(second_odds)
    if first is None or second is None:
        return None
    total = first + second
    return first / total, second / total


def _identity(q):
    return (q.get('eventId'), q.get('league'), q.get('home'), q.get('away'),
            timestamp(q.get('kickoff')), q.get('period'), q.get('market'))


def _valid_line(line):
    return type(line) in (int, float) and isfinite(line)


def _fresh(q, now):
    if not q.get('providerUpdatedAt'):
        return False
    ingested = timestamp(q.get('ingestedAt'))
    updated = timestamp(q.get('providerUpdatedAt'))
    return bool(ingested and updated and updated <= ingested <= now
                and quote_status(q, now) == 'current')


def _pair(quotes, book, market, sides, now):
    rows = [q for q in quotes if q.get('bookKey') == book]
    # Never choose arbitrarily among duplicated, alternate, or three-way outcomes.
    if len(rows) != 2 or {q.get('selection') for q in rows} != set(sides):
        return None
    first, second = (next(q for q in rows if q['selection'] == side) for side in sides)
    if not all(_fresh(q, now) and american_implied(q.get('odds')) is not None for q in (first, second)):
        return None
    for field in ('providerUpdatedAt', 'ingestedAt'):
        if timestamp(first.get(field)) != timestamp(second.get(field)):
            return None
    a, b = first.get('line'), second.get('line')
    if market == 'Spread':
        matched = _valid_line(a) and _valid_line(b) and a == -b
    elif market == 'Total':
        matched = _valid_line(a) and _valid_line(b) and a == b
    else:
        matched = market == 'Moneyline' and a is None and b is None
    return (first, second) if matched else None


def _same_lines(a, b):
    return all(x.get('selection') == y.get('selection') and x.get('line') == y.get('line')
               and timestamp(x.get('ingestedAt')) == timestamp(y.get('ingestedAt'))
               for x, y in zip(a, b))


def _offer(quote):
    return {key: quote.get(key) for key in ('eventId', 'league', 'home', 'away', 'kickoff', 'period', 'market',
                                           'bookKey', 'selection', 'line', 'odds', 'providerUpdatedAt', 'ingestedAt')}


def sharp_fair_value(quotes, *, home, away, market='Spread', now=None, event_id=None):
    """Compare matched full-game two-way prices. DK is the reference, FD only cross-checks."""
    now = now or utcnow()
    result = {'state': 'sharp_unavailable', 'bookKey': SHARP_BOOK, 'market': market,
              'diagnosticOnly': True, 'modelValidated': False, 'recommendationsEnabled': False,
              'probabilityMeaning': 'market_implied_conditional_on_no_push',
              'referenceBook': REFERENCE_BOOK, 'crossCheckBook': CROSS_CHECK_BOOK,
              'bestUsOffer': None, 'edgeVsSharp': None, 'comparisons': []}
    rows = [q for q in quotes if q.get('market') == market]
    identities = {_identity(q) for q in rows}
    if len(identities) != 1:
        return result
    identity, = identities
    eid, league, h, a, kickoff, period, _ = identity
    if not eid or not league or not home or not away or home == away or (h, a) != (home, away) or not kickoff or period != 'full_game' or (event_id is not None and eid != event_id):
        return result
    sides = ('Over', 'Under') if market == 'Total' else (home, away)
    sharp = _pair(rows, SHARP_BOOK, market, sides, now)
    if not sharp:
        return result
    fair = no_vig_pair(sharp[0]['odds'], sharp[1]['odds'])
    result.update(state='reference_unavailable', eventId=eid, league=league,
                  fairHomeProb=round(fair[0], 4), fairAwayProb=round(fair[1], 4),
                  fairHomeLine=sharp[0].get('line'), fairAwayLine=sharp[1].get('line'),
                  sharpHomeOdds=sharp[0]['odds'], sharpAwayOdds=sharp[1]['odds'])
    dk = _pair(rows, REFERENCE_BOOK, market, sides, now)
    if not dk or not _same_lines(sharp, dk):
        return result
    fd = _pair(rows, CROSS_CHECK_BOOK, market, sides, now)
    result['state'] = 'observed'
    result['referenceOffers'] = [_offer(q) for q in dk]
    result['crossCheckOffers'] = [_offer(q) for q in fd] if fd and _same_lines(sharp, fd) else []
    for index in range(2):
        implied = american_implied(dk[index]['odds'])
        result['comparisons'].append({
            'selection': sides[index], 'line': dk[index].get('line'),
            'referenceOffer': _offer(dk[index]), 'marketNoVigProbability': round(fair[index], 4),
            'referenceImpliedProbability': round(implied, 4),
            'marketPriceDifference': round(fair[index] - implied, 4),
        })
    # No "best" side is chosen; legacy edge/offer fields intentionally remain null.
    return result
