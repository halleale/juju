"""Cover / no-cover research verdicts from sharp fair value and live web research."""
from .bankroll import load_settings, size_bet
from .briefing import break_even

PLAY_EDGE = 0.03
LEAN_EDGE = 0.015


def _side_prob(sharp, selection, home):
    if sharp.get('state') != 'observed':
        return None
    if selection == home:
        return sharp.get('fairHomeProb')
    return sharp.get('fairAwayProb')


def build_pick(row, sharp, research, settings=None):
    settings = settings or load_settings(None)
    research = research or {'state': 'unavailable', 'sources': [], 'summary': 'Live web research is unavailable.',
                            'marketCheck': {'pricedIn': None, 'detail': 'Live web research is unavailable.'},
                            'supportsSide': 'none'}
    offer = (sharp or {}).get('bestUsOffer') or row.get('featuredOffer') or {}
    selection = offer.get('selection') or row.get('home')
    home = row.get('home')
    prob = _side_prob(sharp or {}, selection, home)
    edge = None
    if prob is not None and isinstance(offer.get('odds'), int):
        edge = round(prob - break_even(offer['odds']), 4)
    priced_in = (research.get('marketCheck') or {}).get('pricedIn') is True
    research_live = research.get('state') == 'live'
    supports = research.get('supportsSide')
    side_key = 'home' if selection == home else 'away' if selection == row.get('away') else 'none'
    aligned = research_live and supports in {side_key, 'none'} and not priced_in
    opposed = research_live and supports not in {side_key, 'none', None}
    tier = 'PASS'
    if edge is not None and edge >= PLAY_EDGE and aligned and not opposed:
        tier = 'PLAY'
    elif edge is not None and edge >= LEAN_EDGE and not priced_in and not opposed:
        tier = 'LEAN'
    if not research_live and tier == 'PLAY':
        tier = 'LEAN'
    if priced_in or opposed or edge is None or edge < LEAN_EDGE:
        tier = 'PASS'
    probability = prob if tier in {'PLAY', 'LEAN'} else None
    sizing = size_bet(
        offer if probability is not None else None,
        probability,
        settings,
        calibrated=probability is not None,
        confidence=0.7 if tier == 'LEAN' else 1.0,
    )
    if tier == 'PASS':
        sizing = {**sizing, 'units': 0.0, 'stake': 0.0}
    why = _why(tier, selection, offer, sharp or {}, research, edge)
    counter = _counter(tier, research, priced_in, opposed)
    return {
        'tier': tier,
        'market': 'Spread',
        'selection': selection,
        'line': offer.get('line'),
        'odds': offer.get('odds'),
        'bookKey': offer.get('bookKey'),
        'pinnacleFairLine': (sharp or {}).get('fairHomeLine') if selection == home else (sharp or {}).get('fairAwayLine'),
        'fairProbability': None if prob is None else round(prob, 4),
        'edge': edge,
        'units': sizing.get('units', 0.0),
        'sizing': sizing,
        'why': why,
        'countercase': counter,
        'sources': research.get('sources') or [],
        'researchState': research.get('state') or 'unavailable',
        'researchSummary': research.get('summary'),
        'label': f'{tier} · {selection} {offer.get("line") if offer.get("line") is not None else ""}'.strip(),
    }


def _why(tier, selection, offer, sharp, research, edge):
    if tier == 'PASS':
        if (research.get('marketCheck') or {}).get('pricedIn'):
            return 'The live research says the market has already priced in the news.'
        if research.get('reason') == 'not_researched':
            return 'Live web research has not run yet, so this game stays a pass.'
        if research.get('state') != 'live':
            return 'Live web research is unavailable, so this game stays a pass.'
        return 'The sharp fair price and the best US offer do not show a usable edge.'
    book = offer.get('bookKey') or 'the best US book'
    fair = sharp.get('fairHomeLine')
    edge_text = 'an unmeasured edge' if edge is None else f'a {edge:.1%} edge versus the no-vig price'
    research_bit = research.get('summary') or 'Live research did not contradict the market read.'
    return (
        f'{selection} is the cover side at {book}'
        f'{"" if offer.get("line") is None else " " + str(offer.get("line"))}'
        f' with {edge_text}. Pinnacle fair home line is {fair if fair is not None else "unavailable"}. '
        f'{research_bit}'
    )


def _counter(tier, research, priced_in, opposed):
    if priced_in:
        return 'If the move already reflects the news, the remaining price is no longer the edge.'
    if opposed:
        return 'Live research points the other way, so the market edge is not enough on its own.'
    if research.get('state') != 'live':
        return 'Without live injury, rest, and weather checks, a market gap can disappear before kickoff.'
    if tier == 'LEAN':
        return 'The edge is moderate. A worse number or a late lineup change should drop this to a pass.'
    return 'A late scratch, weather change, or a move back through the fair line invalidates the cover read.'
