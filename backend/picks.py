"""Market comparison is research-only; it cannot unlock a validated recommendation."""
from .bankroll import load_settings, size_bet


def build_pick(row, sharp, research, settings=None):
    settings = settings or load_settings(None)
    sharp = sharp or {}
    research = research or {}
    offer = sharp.get('bestUsOffer') or row.get('featuredOffer') or {}
    selection = offer.get('selection')
    edge = sharp.get('edgeVsSharp')
    sizing = size_bet(None, None, settings, calibrated=False)
    why = 'No validated prediction is available. Market-implied prices are not a calibrated model.'
    if research.get('state') != 'live':
        why += ' Current web research is unavailable.'
    return {
        'tier': 'PASS', 'market': 'Spread', 'selection': selection,
        'line': offer.get('line'), 'odds': offer.get('odds'), 'bookKey': offer.get('bookKey'),
        'fairProbability': None, 'edge': None, 'marketComparison': edge,
        'units': 0.0, 'sizing': {**sizing, 'units': 0.0, 'stake': 0.0},
        'why': why, 'countercase': 'Market pricing and matchup facts are contextual evidence, not proof of predictive value.',
        'sources': research.get('sources') or [], 'researchState': research.get('state') or 'unavailable',
        'researchSummary': research.get('summary'), 'label': 'Research only',
        'recommendationsEnabled': False,
    }
