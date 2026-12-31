"""Private diagnostics on validated half-point spreads. No new selections."""
from collections import defaultdict
from math import log
from .providers import timestamp
from .validation_metrics import score_summary

PROTOCOL = 'paired-market-blends-v1'
# Fixed probability weights. Keep the same selection and quote across all arms.
ARMS = (('quarterModel', .25), ('halfModel', .5), ('current', 1.0))


def _loss(p,y):
    return -log(max(1e-12,p if y else 1-p))


def _compare(samples,weight):
    pairs = []
    for tip,line,p,market,y in samples:
        q = market + weight*(p-market)
        pairs.append(dict(tip=tip,probability=q,outcome=y,brier=(q-y)**2,
                          marketBrier=(market-y)**2,logLoss=_loss(q,y),marketLogLoss=_loss(market,y)))
    return score_summary(pairs)


def summarize(rows,start):
    """Partition by original model, decision and observation period before scoring."""
    groups = defaultdict(list)
    for row in rows:
        if (row['league'] not in ('nba','ncaab','nfl') or not row['forecastAvailable']
                or row['settlement'] not in ('cover','loss') or not row.get('modelFingerprint')
                or row['decision'] not in ('test_lean','test_pass')):
            continue
        offer = row['exactOffer']
        line = offer['line']
        captured,tip = timestamp(offer['capturedAt']),timestamp(row['kickoff'])
        if not captured or not tip or captured>=tip or line%1!=.5:
            continue
        period = 'prospective' if captured>start else 'exploratory'
        sample = (tip,line,row['modelCoverGivenNoPush'],row['marketCoverGivenNoPush'],
                  int(row['settlement']=='cover'))
        for decision in ('all',row['decision']):
            groups[row['league'],row['modelFingerprint'],period,decision].append(sample)
    results = []
    for (league,model,period,decision),samples in sorted(groups.items()):
        scores = {name:_compare(samples,weight) for name,weight in ARMS}
        current = scores['current']
        dogs = [s for s in samples if s[1]>0]
        results.append(dict(league=league,modelFingerprint=model,period=period,decision=decision,
                            games=len(samples),slateDays=current['slateDays'],covers=sum(s[4] for s in samples),
                            selectedUnderdogs=len(dogs),underdogCovers=sum(s[4] for s in dogs),
                            underdogAboveEven=sum((p-.5)*line>0 for _,line,p,_,_ in samples),
                            underdogAboveMarket=sum((p-market)*line>0 for _,line,p,market,_ in samples),
                            expectedCovers=sum(s[2] for s in samples),
                            marketBrier=current['marketBrier'],marketLogLoss=current['marketLogLoss'],
                            scores={name:{k:m[k] for k in ('brier','logLoss','brierImprovement95',
                                    'logLossImprovement95','uncertaintyStatus')} for name,m in scores.items()}))
    return dict(protocol=PROTOCOL,startedAt=start.isoformat(),groups=results,
                modelWeights=dict(ARMS),recommendationsEnabled=False)
