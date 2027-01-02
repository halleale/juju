"""Prospective basketball comparison on the primary model's frozen offer only."""
from statistics import mean

from .possession_trial import trial as pace_trial
from .providers import timestamp
from .validation_metrics import ET

VERSION = 'market-consensus-v1'


def blend(market, margin, pace, cautious):
    """Test a quarter-weight cap, halved once for documented uncertainty."""
    a, b = margin-market, pace-market
    if a*b <= 0:
        return market
    weight = .125 if cautious else .25
    return market + weight * min((a, b), key=abs)


def context(factors):
    # Missing reports give no directional evidence. Only reduce exposure for
    # a documented short turnaround or a confirmed absence of a recent starter.
    rest = factors['turnaround']
    short = rest['status'] != 'unavailable' and any(
        side.get('shortObservedTurnaround') is True for side in rest.get('values', {}).values())
    availability = factors['availability']
    starter = availability['status'] != 'unavailable' and any(
        p.get('status') == 'Out' and type(p.get('startsLastFive')) is int
        and 3 <= p['startsLastFive'] <= 5 for p in availability.get('players', []))
    return short, starter


def freeze(row, now):
    """Require the original, reproducible pace forecast and its verified inputs."""
    try:
        pace = row.get('possessionTrial')
        if not pace or pace != pace_trial(row, now):
            return None
        packet = row['pregameFeatures']
        seen = timestamp(row['neutralSite']['observedAt'])
        if not seen or seen > timestamp(packet['asOf']):
            return None
        comparison = row['modelComparison']
        market, margin = comparison['marketProbability'], comparison['primaryProbability']
        short, starter = context(packet['factors'])
        cover = blend(market, margin, pace['cover'], short or starter)
        return dict(version=VERSION, cover=cover, shortTurnaround=short, starterOut=starter,
                    comparisonDigest=comparison['digest'], packetDigest=packet['digest'],
                    recommendationsEnabled=False)
    except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError):
        return None


def scores(pairs):
    """No reconstruction for games played before the trial was registered."""
    results = []
    days = set()
    for row, frozen, grade in pairs:
        saved = row.get('consensusTrial')
        if not saved or grade.get('settlement') not in ('cover', 'loss') or saved != freeze(row, frozen):
            continue
        comparison = row['modelComparison']
        if any(grade.get(k) != v for k, v in comparison['offer'].items()):
            continue
        y = int(grade['settlement'] == 'cover')
        market, current = comparison['marketProbability'], comparison['primaryProbability']
        quarter = market + .25*(current-market)
        active = saved['cover'] != market
        days.add(timestamp(row['kickoff']).astimezone(ET).date())
        results.append(dict(trial=(saved['cover']-y)**2, market=(market-y)**2,
                            current=(current-y)**2, quarter=(quarter-y)**2,
                            moved=active, reduced=active and (saved['shortTurnaround'] or saved['starterOut'])))
    result = dict(version=VERSION, games=len(results), slateDays=len(days), promotionEligible=False,
                  moved=sum(r['moved'] for r in results), reduced=sum(r['reduced'] for r in results))
    if results:
        result['brier'] = {key: mean(r[key] for r in results) for key in ('trial','market','current','quarter')}
    return result
