"""Closing-line value from saved near-close quotes. Diagnostic only; never a profit claim."""
from datetime import timedelta

from .briefing import break_even
from .nfl_market_signals import close_comparison
from .providers import timestamp

from .odds_config import US_BOOKS

BOOKS = US_BOOKS


def grade_clv(history, offer, kickoff):
    """Compare one frozen offer with a verified near-close quote at the same book and side."""
    tip = timestamp(kickoff) if not hasattr(kickoff, 'tzinfo') else kickoff
    if not tip:
        return {'state': 'unverified_entry', 'clv': None}
    comparison = close_comparison(history, entry=offer, kickoff=tip)
    if comparison.get('state') != 'near_close_saved':
        return {**comparison, 'clv': None, 'closingLine': None, 'closingPrice': None}
    close = comparison['market']
    entry_be = break_even(offer['odds'])
    close_be = close['breakEven']
    line_delta = (close['line'] - offer['line']) if offer['selection'] == offer.get('home') else (offer['line'] - close['line'])
    # Positive CLV means the frozen price beat the close on break-even, holding the side.
    price_clv = close_be - entry_be
    return {
        'state': 'near_close_saved',
        'entryLine': offer['line'], 'entryPrice': offer['odds'],
        'closingLine': close['line'], 'closingPrice': close['price'],
        'lineDelta': close['line'] - offer['line'],
        'priceClv': price_clv,
        'clv': price_clv + (0.01 * line_delta),
        'change': comparison.get('change'),
        'profitabilityNotInferred': True,
    }


def attach_settlement_clv(db, league, decision, settled, now):
    history = (db.event_odds_history(league, decision['eventId'], 20, market='close') +
               db.event_odds_history(league, decision['eventId'], 80))
    tip = decision.get('kickoff')
    graded = []
    for offer in settled.get('offers', []):
        identity = next((q for q in decision.get('offers', []) if
                         q.get('bookKey') == offer.get('bookKey') and q.get('selection') == offer.get('selection')
                         and q.get('line') == offer.get('line') and q.get('odds') == offer.get('odds')), offer)
        clv = grade_clv(history, {**identity, 'home': decision['home'], 'away': decision['away'],
                                  'eventId': decision['eventId'], 'kickoff': tip}, tip)
        graded.append({**offer, 'clv': clv})
    record = {**settled, 'offers': graded, 'clvRecordedAt': now.isoformat()}
    return record
