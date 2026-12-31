"""Offline single-factor challengers for verified, frozen basketball offers."""
from collections import defaultdict
from math import log

from .providers import timestamp
from .validation_metrics import ET, score_summary


def signals(row):
    f = row['features']['factors']
    sign = 1 if row['exactOffer']['selection']==row['home'] else -1
    values = f['efficiency'].get('values',{})
    for key in ('netRating','adjEm','pace'):
        if key in values:
            yield key, sign*values[key]['homeMinusAway']
    prior = f['market'].get('prior') or {}
    if prior.get('homeLineMovement') is not None:
        yield 'spreadChange', sign*prior['homeLineMovement']
    status = f['availability']
    if status.get('bothTeamsListed'):
        counts = status['counts']
        yield 'listedOut', sign*(counts['home'].get('Out',0)-counts['away'].get('Out',0))
    games = f['turnaround'].get('values',{})
    for key in ('hoursBetweenScheduledStarts','observedGamesLast96h','changedVenueSinceObservedGame'):
        if all(key in games.get(s,{}) for s in ('home','away')):
            yield key, sign*(games['home'][key]-games['away'][key])


def evaluate(rows):
    # Fit one centered slope to previous forecast errors. No same-slate labels,
    # no ungraded games, no pooling across leagues or model changes.
    groups = defaultdict(list)
    for r in rows:
        if (r['league'] not in ('nba','ncaab') or not r['forecastAvailable']
                or r['settlement'] not in ('cover','loss') or not r.get('modelFingerprint')):
            continue
        for name,x in signals(r):
            groups[r['league'],r['modelVersion'],r['modelFingerprint'],name].append(
                (timestamp(r['kickoff']),timestamp(r['features']['asOf']),timestamp(r['gradedAt']),
                 x,r['modelCoverGivenNoPush'],int(r['settlement']=='cover')))
    results = []
    for (league,version,fingerprint,name),samples in groups.items():
        terms = []
        for tip,cutoff,_,x,p,y in samples:
            day = tip.astimezone(ET).date()
            train = [(v,out-base) for t,_,grade,v,base,out in samples
                     if grade<cutoff and t.astimezone(ET).date()<day]
            # Small exploratory burn-in, never a promotion rule.
            if len(train)<20:
                continue
            center = sum(v for v,_ in train)/len(train)
            ss = sum((v-center)**2 for v,_ in train)
            if not ss:
                continue
            slope = sum((v-center)*error for v,error in train)/ss
            delta = min(.05,max(-.05,slope*(x-center)))
            q = min(1,max(0,p+delta))
            def loss(prob):
                return -log(max(1e-12,prob if y else 1-prob))
            terms.append(dict(tip=tip,outcome=y,probability=q,brier=(q-y)**2,marketBrier=(p-y)**2,
                              logLoss=loss(q),marketLogLoss=loss(p)))
        result = dict(league=league,modelVersion=version,modelFingerprint=fingerprint,signal=name,
                      eligible=len(samples),tested=len(terms),recommendationsEnabled=False)
        if terms:
            m = score_summary(terms)
            result.update(currentBrier=m['marketBrier'],challengerBrier=m['brier'],
                          improvement95=m['brierImprovement95'],slateDays=m['slateDays'],
                          currentLogLoss=m['marketLogLoss'],challengerLogLoss=m['logLoss'])
        results.append(result)
    return dict(status='exploratory' if any(r['tested'] for r in results) else 'insufficient_history',
                comparisons=results,minimumPriorGrades=20,recommendationsEnabled=False)
