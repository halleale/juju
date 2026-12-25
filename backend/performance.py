"""Calibration and graded performance by league. Research diagnostics only."""
from collections import defaultdict

from .providers import timestamp


def league_performance(db, league, now, days=28):
    decisions = {item['data']['decisionKey']: item['data'] for item in db.recent('agent-decision', league, 2048)}
    grades = []
    for item in db.recent('agent-settlement', league, 2048):
        when = timestamp(item['ingestedAt'])
        if not when or (now - when).days > days:
            continue
        decision = decisions.get(item['data'].get('decisionKey'))
        if decision:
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
    }


def all_performance(db, now):
    return {league: league_performance(db, league, now) for league in ('nfl', 'nba', 'ncaab')}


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
    brier_terms = []
    for shadow in shadows:
        grade = by_key.get(shadow.get('decisionKey'))
        model = ((shadow.get('forecast') or {}).get('model')
                 or ((shadow.get('evaluation') or {}).get('evaluatedOffer')))
        if not grade or not isinstance((shadow.get('forecast') or {}).get('model'), dict):
            continue
        dist = shadow['forecast']['model']
        home = next((o for o in grade.get('offers', []) if o.get('selection') == grade['decision']['home']), None)
        if not home or home.get('settlement') not in {'cover', 'loss', 'push'}:
            continue
        p = dist.get('cover', 0)
        idx = min(9, int(p * 10))
        buckets[idx]['n'] += 1
        buckets[idx]['covers'] += home['settlement'] == 'cover'
        outcome = 1.0 if home['settlement'] == 'cover' else 0.0 if home['settlement'] == 'loss' else None
        if outcome is not None:
            brier_terms.append((p - outcome) ** 2)
    return {
        'buckets': [{**b, 'coverRate': (b['covers'] / b['n']) if b['n'] else None} for b in buckets],
        'brier': (sum(brier_terms) / len(brier_terms)) if brier_terms else None,
        'samples': len(brier_terms),
    }
