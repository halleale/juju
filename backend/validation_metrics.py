"""Read-only prospective diagnostics; never determines launch or promotion."""
from collections import defaultdict
from random import Random
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/New_York')
MIN_DAYS = 10
RESAMPLES = 1000


def score_summary(terms):
    """Paired improvement (market loss - model loss) with date-block resampling.

    Games on one ET slate date are clustered. The exploratory intervals are not
    a formal holdout decision or proof that different dates are independent.
    """
    groups = defaultdict(list)
    buckets = [{'lower': i / 10, 'upper': (i + 1) / 10, 'n': 0,
                'meanProbability': None, 'observedRate': None} for i in range(10)]
    probabilities = defaultdict(list)
    for term in terms:
        groups[term['tip'].astimezone(ET).date()].append(term)
        probabilities[min(9, int(term['probability'] * 10))].append((term['probability'], term['outcome']))
    for index, pairs in probabilities.items():
        n = len(pairs)
        buckets[index].update(n=n, meanProbability=sum(p for p, _ in pairs) / n,
                              observedRate=sum(y for _, y in pairs) / n)
    n = len(terms)
    averages = {key: sum(t[key] for t in terms) / n for key in ('brier', 'marketBrier', 'logLoss', 'marketLogLoss')}
    delta = averages['marketBrier'] - averages['brier']
    log_delta = averages['marketLogLoss'] - averages['logLoss']
    result = {**averages, 'samples': n, 'slateDays': len(groups),
              'brierImprovement': delta, 'logLossImprovement': log_delta,
              'brierImprovement95': None, 'logLossImprovement95': None,
              'uncertaintyStatus': 'insufficient_slate_days', 'calibration': buckets}
    if len(groups) < MIN_DAYS:
        return result
    blocks = [(len(v), sum(t['marketBrier'] - t['brier'] for t in v),
               sum(t['marketLogLoss'] - t['logLoss'] for t in v))
              for _, v in sorted(groups.items())]
    rng = Random(20261226)
    draws = [[], []]
    for _ in range(RESAMPLES):
        selected = rng.choices(blocks, k=len(blocks))
        count = sum(b[0] for b in selected)
        for i in range(2):
            draws[i].append(sum(b[i + 1] for b in selected) / count)
    def interval(values):
        values.sort()
        return [values[int(.025 * (len(values) - 1))], values[int(.975 * (len(values) - 1))]]
    return {**result, 'brierImprovement95': interval(draws[0]),
            'logLossImprovement95': interval(draws[1]), 'uncertaintyStatus': 'exploratory_slate_bootstrap'}
