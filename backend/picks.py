"""Market diagnostics and research only until a validated model qualifies an offer."""
from .bankroll import load_settings, size_bet


def build_pick(row, sharp, research, settings=None):
    settings = settings or load_settings(None)
    sharp = sharp or {}
    research = research or {'state': 'unavailable', 'sources': []}
    # Pinnacle no-vig is a market-implied baseline, not a model cover forecast.
    # Do not promote it or an AI opinion into a betting verdict or suggested stake.
    matched = sharp.get('state') == 'observed' and bool(sharp.get('comparisons'))
    tier = 'NOT_EVALUATED'
    sizing = size_bet(None, None, settings, calibrated=False)
    if matched:
        why = 'Same-line market prices are available for comparison, but there is no validated cover forecast.'
    else:
        why = 'A fresh matched market comparison is unavailable. There is no validated cover forecast.'
    if research.get('state') != 'live':
        why += ' Live research is unavailable.'
    return {
        'tier': tier,
        'market': 'Spread',
        'selection': None, 'line': None, 'odds': None, 'bookKey': None,
        'pinnacleFairLine': None, 'fairProbability': None, 'edge': None,
        'marketDiagnostics': sharp.get('comparisons', []) if matched else [],
        'modelValidated': False, 'recommendationsEnabled': False,
        'units': 0.0, 'sizing': sizing,
        'why': why,
        'countercase': 'A different line, stale price, or late injury can invalidate a market comparison. No stake is suggested.',
        'sources': research.get('sources') or [],
        'researchState': research.get('state') or 'unavailable',
        'researchSummary': research.get('summary'),
        'label': 'NOT EVALUATED',
    }
