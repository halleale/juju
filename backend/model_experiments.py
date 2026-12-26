"""Frozen, same-offer shadow alternatives. No fitting or promotion on results."""
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
import json
from math import isfinite, log
from pathlib import Path

from .providers import timestamp
from .spread_shadow_mvp import valid_distribution
from .validation_metrics import score_summary

PROTOCOL = 'paired-alternatives-v1'
VARIANTS = {
    'nba': ('team_only', 'market_margin_only'),
    'ncaab': ('team_only', 'market_margin_only'),
    'nfl': ('without_passing', 'without_pressure'),
}
OFFER_KEYS = ('selection', 'line', 'odds', 'bookKey', 'capturedAt')


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


@lru_cache(maxsize=3)
def code_fingerprint(league):
    """Separate changes in input preparation, model and offer selection."""
    names = ['shadow_cycle.py', 'validation.py', 'spread_shadow_mvp.py', 'model_experiments.py',
             'briefing.py', 'agent_cycle.py', 'providers.py']
    names += (['nfl_margin.py', 'nfl_matchup_stats.py', 'nfl_margin_shadow.py', 'spread_replay.py']
              if league == 'nfl' else ['basketball_shadow_margin.py', 'historical_finals.py'])
    root = Path(__file__).resolve().parent
    return digest({name: sha256((root / name).read_bytes()).hexdigest() for name in names})


def fingerprint(league, version, training_hash=None):
    return digest({'protocol': PROTOCOL, 'league': league, 'version': version,
                   'code': code_fingerprint(league), 'trainingHash': training_hash})


def _conditional(prob, away, line):
    if not valid_distribution(prob) or line % 1 and prob['push'] > 1e-9:
        return None
    return (prob['loss'] if away else prob['cover']) / (prob['cover'] + prob['loss'])


def freeze(league, event, kickoff, offer_pair, evaluation, variants, model_fingerprint, now):
    """Use the primary evaluated side/price for every alternative. No later replay."""
    evaluated = evaluation.get('evaluatedOffer') or {}
    q, a = offer_pair
    if not variants or set(variants) != set(VARIANTS.get(league, ())):
        return None
    if not all(evaluated.get(k) is not None for k in OFFER_KEYS):
        return None
    matches = [o for o in (q, a) if all(o.get(k) == evaluated[k] for k in OFFER_KEYS)]
    if len(matches) != 1:
        return None
    side = matches[0]
    probabilities = {name: _conditional(p, side['selection'] == a['selection'], side['line'])
                     for name, p in variants.items()}
    if any(p is None for p in probabilities.values()):
        return None
    body = {'protocol': PROTOCOL, 'league': league, 'eventId': event, 'kickoff': kickoff,
            'frozenAt': now.isoformat(), 'modelFingerprint': model_fingerprint,
            'offer': {k: evaluated[k] for k in OFFER_KEYS},
            'primaryProbability': evaluated['modelCoverGivenNoPush'],
            'marketProbability': evaluated['marketCoverGivenNoPush'],
            'alternativeProbabilities': probabilities}
    return {**body, 'digest': digest(body)}


def verified_comparison(row, registered_at):
    c = row.get('modelComparison')
    if not isinstance(c, dict):
        return None
    try:
        evaluated = row['evaluation']['evaluatedOffer']
        if (not isinstance(row.get('modelVersion'),str) or not row['modelVersion']
                or c.get('protocol') != PROTOCOL or c.get('digest') != digest({k: v for k, v in c.items() if k != 'digest'})
                or any(c.get(k) != row.get(k) for k in ('league', 'eventId', 'kickoff', 'modelFingerprint'))
                or not isinstance(c.get('modelFingerprint'), str) or len(c['modelFingerprint']) != 64
                or timestamp(c.get('frozenAt')) != registered_at
                or c['offer'] != {k: evaluated[k] for k in OFFER_KEYS}
                or c['primaryProbability'] != evaluated['modelCoverGivenNoPush']
                or c['marketProbability'] != evaluated['marketCoverGivenNoPush']
                or set(c['alternativeProbabilities']) != set(VARIANTS.get(row['league'], ()))
                or not all(type(p) in (int, float) and isfinite(p) and 0 <= p <= 1
                           for p in [c['primaryProbability'], c['marketProbability'], *c['alternativeProbabilities'].values()])):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return c


def _loss(p, y):
    p = max(1e-12, min(1-1e-12, p))
    return -log(p if y else 1-p)


def summarize(pairs):
    """Identical graded, non-push games per alternative. No causal claims."""
    grouped = defaultdict(list)
    for row, registered_at, grade in pairs:
        comparison = verified_comparison(row, registered_at)
        if not comparison or grade.get('settlement') not in ('cover', 'loss'):
            continue
        if any(grade.get(k) != comparison['offer'][k] for k in OFFER_KEYS):
            continue
        tip = timestamp(row['kickoff'])
        y = int(grade['settlement'] == 'cover')
        primary, market = comparison['primaryProbability'], comparison['marketProbability']
        for name, p in comparison['alternativeProbabilities'].items():
            grouped[(row['modelVersion'], comparison['modelFingerprint'], name)].append({
                'tip': tip, 'probability': p, 'outcome': y,
                'brier': (p-y)**2, 'marketBrier': (primary-y)**2,
                'logLoss': _loss(p,y), 'marketLogLoss': _loss(primary,y),
                'sportsbookBrier': (market-y)**2, 'sportsbookLogLoss': _loss(market,y),
            })
    results = []
    for (version, identity, name), terms in sorted(grouped.items()):
        s = score_summary(terms)
        results.append({
            'modelVersion': version, 'modelFingerprint': identity, 'alternative': name,
            'games': len(terms), 'slateDays': s['slateDays'],
            'alternativeBrier': s['brier'], 'primaryBrier': s['marketBrier'],
            'sportsbookBrier': sum(t['sportsbookBrier'] for t in terms)/len(terms),
            'alternativeLogLoss': s['logLoss'], 'primaryLogLoss': s['marketLogLoss'],
            'sportsbookLogLoss': sum(t['sportsbookLogLoss'] for t in terms)/len(terms),
            'alternativeImprovement': s['brierImprovement'],
            'alternativeImprovement95': s['brierImprovement95'],
            'uncertaintyStatus': s['uncertaintyStatus'],
            'status': 'exploratory', 'promotionEligible': False,
        })
    return results
