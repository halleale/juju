"""Calibration and graded performance by league. Research diagnostics only."""
from collections import defaultdict
from datetime import timedelta
from math import isfinite

from .providers import timestamp


def league_performance(db, league, now, days=28, *, owner_history=None):
    decisions = {item['data']['decisionKey']: item['data'] for item in db.recent('agent-decision', league, 2048)}
    grades = []
    seen = set()
    for item in db.recent('agent-settlement', league, 2048):
        when = timestamp(item['ingestedAt'])
        if not when or not timedelta(0) <= now - when <= timedelta(days=days):
            continue
        decision = decisions.get(item['data'].get('decisionKey'))
        if decision and not decision.get('sample') and decision['decisionKey'] not in seen:
            seen.add(decision['decisionKey'])
            grades.append({**item['data'], 'decision': decision, 'gradedAt': item['ingestedAt']})
    offers = [offer for grade in grades for offer in grade.get('offers', [])]
    settled = [o for o in offers if o.get('settlement') in {'cover', 'loss', 'push'}]
    covers = sum(o['settlement'] == 'cover' for o in settled)
    losses = sum(o['settlement'] == 'loss' for o in settled)
    pushes = sum(o['settlement'] == 'push' for o in settled)
    decided = covers + losses
    clv_rows = [o['clv'] for o in offers if isinstance(o.get('clv'), dict) and o['clv'].get('clv') is not None]
    shadows = []
    for item in db.recent('agent-shadow-forecast', league, 2048):
        shadows.append(item['data'])
    evaluated = [s for s in shadows if s.get('status') in {'test_lean', 'test_pass'}]
    from .validation import report
    return {
        'league': league,
        'gradedDecisions': len(grades),
        'gradedOffers': len(settled),
        'covers': covers, 'losses': losses, 'pushes': pushes,
        'coverRateExcludingPush': (covers / decided) if decided else None,
        'clvSamples': len(clv_rows),
        'meanClv': (sum(r['clv'] for r in clv_rows) / len(clv_rows)) if clv_rows else None,
        'shadowEvaluated': len(evaluated),
        'shadowNotEvaluated': sum(s.get('status') == 'not_evaluated' for s in shadows),
        'recommendationsEnabled': False,
        'note': 'Cover rate is a graded research diagnostic, not a published edge.',
        'byBetType': _by_side(settled),
        'calibration': _calibration(evaluated, grades),
        'prospective': report(db, league, now, days, owner_history=owner_history),
    }


def all_performance(db, now, *, owner_history=None):
    return {league: league_performance(db, league, now, owner_history=owner_history) for league in ('nfl', 'nba', 'ncaab')}


def _by_side(offers):
    buckets = defaultdict(lambda: {'covers': 0, 'losses': 0, 'pushes': 0})
    labels = {'cover': 'covers', 'loss': 'losses', 'push': 'pushes'}
    for offer in offers:
        key = 'favorite' if offer.get('line', 0) < 0 else 'underdog' if offer.get('line', 0) > 0 else 'pickem'
        buckets[key][labels[offer['settlement']]] += 1
    return dict(buckets)


def _calibration(shadows, grades):
    by_key = {g['decisionKey']: g for g in grades}
    buckets = [{'lo': i / 10, 'hi': (i + 1) / 10, 'n': 0, 'covers': 0} for i in range(10)]
    brier_terms, market_terms = [], []
    seen = set()
    for shadow in sorted(shadows, key=lambda s: s.get('frozenAt') or ''):
        key = shadow.get('decisionKey')
        grade = by_key.get(key)
        if not grade:
            continue
        decision = grade['decision']
        event = decision.get('eventId') or key
        if event in seen:
            continue
        frozen, tip = timestamp(shadow.get('frozenAt')), timestamp(decision.get('kickoff'))
        if decision.get('sample') or not frozen or not tip or frozen >= tip:
            continue
        evaluated = (shadow.get('evaluation') or {}).get('evaluatedOffer') or {}
        keys = ('selection', 'line', 'odds', 'bookKey', 'capturedAt')
        if not all(evaluated.get(k) is not None for k in keys):
            continue
        offer = next((o for o in grade.get('offers', []) if all(o.get(k) == evaluated[k] for k in keys)), None)
        if not offer or offer.get('settlement') not in {'cover', 'loss'}:
            continue
        p, market = (evaluated.get(k) for k in ('modelCoverGivenNoPush', 'marketCoverGivenNoPush'))
        if not all(type(v) in (int, float) and isfinite(v) and 0 <= v <= 1 for v in (p, market)):
            continue
        seen.add(event)
        outcome = float(offer['settlement'] == 'cover')
        idx = min(9, int(p * 10))
        buckets[idx]['n'] += 1
        buckets[idx]['covers'] += int(outcome)
        brier_terms.append((p - outcome) ** 2)
        market_terms.append((market - outcome) ** 2)
    return {
        'buckets': [{**b, 'coverRate': (b['covers'] / b['n']) if b['n'] else None} for b in buckets],
        'brier': (sum(brier_terms) / len(brier_terms)) if brier_terms else None,
        'marketBrier': (sum(market_terms) / len(market_terms)) if market_terms else None,
        'samples': len(brier_terms),
        'basis': 'paired_exact_offer_excluding_pushes',
        'validationStatus': 'research_only',
    }
