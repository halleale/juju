"""Offline single-factor challengers for verified, frozen spread offers."""
from collections import defaultdict
from math import log

from .providers import timestamp
from .matchup_signals import METRICS
from .validation_metrics import ET, score_summary


def signals(row):
    f = row['features']['factors']
    sign = 1 if row['exactOffer']['selection']==row['home'] else -1
    values = f['efficiency'].get('values',{})
    if row['league'] == 'nfl':
        from .nfl_margin import FEATURES
        for key in (*FEATURES, 'rushMatchup', 'interceptionMatchup', 'passingWindInteraction'):
            if key in values:
                yield key, sign*values[key]
    for key in ('netRating','adjEm','pace','opponentAdjustedNet','starterContinuity',*METRICS):
        if key in values:
            yield key, sign*values[key]['homeMinusAway']
    market = f['market']
    offer = row['exactOffer']
    if (offer.get('bookKey') and offer['bookKey'] == market.get('bookKey')
            and offer.get('line') is not None and sign*offer['line'] == market.get('homeLine')
            and offer.get('odds') == market.get('homeOdds' if sign == 1 else 'awayOdds')
            and timestamp(offer.get('capturedAt')) is not None
            and timestamp(offer['capturedAt']) == timestamp(market.get('capturedAt'))):
        for key, name in (('homeLineVsMedian','spreadVsMedian'),('homeNoVigGap','sameLineNoVigGap')):
            if key in market.get('consensus', {}):
                yield name, sign*market['consensus'][key]
        prior_price = (market.get('prior') or {}).get('sameLinePriceMovement')
        if prior_price is not None:
            yield 'sameLinePriceMovement', sign*prior_price
    prior = f['market'].get('prior') or {}
    if prior.get('homeLineMovement') is not None:
        yield 'spreadChange', sign*prior['homeLineMovement']
    status = f['availability']
    if row['league'] == 'nfl':
        tracked = [p for p in status.get('players', []) if p.get('position') == 'QB' and p.get('priorFlag')]
        if len(tracked) == 1:
            qb = tracked[0]
            direction = 1 if qb['team'] == row['home'] else -1
            yield 'trackedQbOutChange', sign * direction * (int(qb['status']=='Out')-int(qb['priorFlag']=='Out'))
    if status.get('bothTeamsListed'):
        counts = status['counts']
        label = 'reportedOut' if row['league']=='ncaab' else 'listedOut'
        yield label, sign*(counts['home'].get('Out',0)-counts['away'].get('Out',0))
        if row['league']=='nfl' and all(p.get('position') for p in status['players']):
            for position, title in (({'QB'},'flaggedQbOut'),({'C','G','T','OT','OG','OL'},'flaggedLineOut')):
                players = [p for p in status['players'] if p.get('position') in position and p['status']=='Out']
                yield title, sign*sum(1 if p['team']==row['home'] else -1 for p in players)
        if row['league']=='nba' and status.get('minutesScope')=='last_five_team_games':
            absent = [p for p in status['players'] if p['status']=='Out']
            # A single listed absence isolates the historical comparison.
            # Multiple outs could attribute the same teammate's gain twice.
            if len(absent) == 1 and 'teammateMinutesGain' in absent[0]:
                direction = 1 if absent[0]['team'] == row['home'] else -1
                yield 'singleAbsenceTeammateGain', sign * direction * absent[0]['teammateMinutesGain']
            if all('observedAverageMinutes' in p for p in absent):
                yield 'listedOutMinutes', sign*sum(p['observedAverageMinutes']*(1 if p['team']==row['home'] else -1)
                                                   for p in absent)
                if absent and all('startsLastFive' in p for p in absent):
                    yield 'listedOutStarterEquivalents', sign*sum(
                        p['startsLastFive']/5 * (1 if p['team']==row['home'] else -1) for p in absent)
    games = f['turnaround'].get('values',{})
    for key in ('hoursBetweenScheduledStarts','observedGamesLast96h','changedVenueSinceObservedGame'):
        if all(key in games.get(s,{}) for s in ('home','away')):
            yield key, sign*(games['home'][key]-games['away'][key])


def evaluate(rows):
    # Fit one centered slope to previous forecast errors. No same-slate labels,
    # no ungraded games, no pooling across leagues or model changes.
    groups = defaultdict(list)
    for r in rows:
        if r['league'] not in ('nfl','nba','ncaab') or r['settlement'] not in ('cover','loss'):
            continue
        forecast = r['forecastAvailable']
        if forecast and not r.get('modelFingerprint'):
            continue
        baseline = r.get('modelCoverGivenNoPush' if forecast else 'marketCoverGivenNoPush')
        if baseline is None:
            continue
        version, fingerprint = (r['modelVersion'],r['modelFingerprint']) if forecast else (None,None)
        for name,x in signals(r):
            groups[r['league'],version,fingerprint,name].append(
                (timestamp(r['kickoff']),timestamp(r['features']['asOf']),timestamp(r['gradedAt']),
                 x,baseline,int(r['settlement']=='cover'),r.get('marketCoverGivenNoPush')))
    results = []
    for (league,version,fingerprint,name),samples in groups.items():
        terms = []
        # A row can enter training only after grading AND after its slate
        # ends. Keep running centered moments as the cutoff advances.
        from datetime import datetime, time, timedelta
        pending = sorted((max(grade, datetime.combine(t.astimezone(ET).date()+timedelta(days=1),time.min,ET)),
                          v,out-base) for t,_,grade,v,base,out,_ in samples)
        n = 0
        center = error_mean = ss = cross = 0.
        for tip,cutoff,_,x,p,y,market in sorted(samples,key=lambda s:s[1]):
            while n<len(pending) and pending[n][0]<cutoff:
                _,v,error = pending[n]
                n += 1
                diff = v-center
                center += diff/n
                error_mean += (error-error_mean)/n
                ss += diff*(v-center)
                cross += diff*(error-error_mean)
            if n<20 or ss<=0:
                continue
            slope = cross/ss
            delta = min(.05,max(-.05,slope*(x-center)))
            q = min(1,max(0,p+delta))
            def loss(prob):
                return -log(max(1e-12,prob if y else 1-prob))
            terms.append(dict(tip=tip,outcome=y,probability=q,brier=(q-y)**2,marketBrier=(p-y)**2,
                              logLoss=loss(q),marketLogLoss=loss(p),
                              noVigBrier=(market-y)**2 if market is not None else None))
        result = dict(league=league,modelVersion=version,modelFingerprint=fingerprint,signal=name,
                      baseline='juju' if fingerprint else 'market_only',
                      eligible=len(samples),tested=len(terms),recommendationsEnabled=False)
        if terms:
            m = score_summary(terms)
            if all(t['noVigBrier'] is not None for t in terms):
                result['noVigBrier'] = sum(t['noVigBrier'] for t in terms)/len(terms)
            result.update(currentBrier=m['marketBrier'],challengerBrier=m['brier'],
                          improvement95=m['brierImprovement95'],slateDays=m['slateDays'],
                          currentLogLoss=m['marketLogLoss'],challengerLogLoss=m['logLoss'])
            if not fingerprint:
                result.pop('currentBrier')
                result['noVigLogLoss'] = result.pop('currentLogLoss')
        results.append(result)
    return dict(status='exploratory' if any(r['tested'] for r in results) else 'insufficient_history',
                comparisons=results,minimumPriorGrades=20,recommendationsEnabled=False)


def daily(db,league,now):
    """Save aggregates only, once per rolling 24h. Never publish individual offers."""
    from datetime import timedelta
    from .validation import report
    provider = 'private-signal-audit'
    prior = db.latest(provider,league)
    from .forecast_bias import PROTOCOL,summarize
    previous = prior['data'].get('spreadDiagnostics',{}) if prior else {}
    start = timestamp(previous.get('startedAt')) if previous.get('protocol')==PROTOCOL else None
    if start and now-timestamp(prior['ingestedAt'])<timedelta(days=1):
        return dict(status='cached',asOf=prior['ingestedAt'])
    days = 112 if league=='nfl' else 28
    audit = report(db,league,now,days=days,include_feature_rows=True)
    dataset = audit['featureDataset']
    grouped = defaultdict(list)
    for row in dataset['rows']:
        if row['forecastAvailable'] and row['settlement'] in ('cover','loss') and row.get('modelFingerprint'):
            grouped[row['modelFingerprint'],row['decision']].append(row)
    benchmarks = []
    for (model,decision),rows in grouped.items():
        def brier(key):
            return sum((r[key]-int(r['settlement']=='cover'))**2 for r in rows)/len(rows)
        benchmarks.append(dict(modelFingerprint=model,decision=decision,games=len(rows),
                               covers=sum(r['settlement']=='cover' for r in rows),
                               currentBrier=brier('modelCoverGivenNoPush'),noVigBrier=brier('marketCoverGivenNoPush')))
    diagnostics = summarize(dataset['rows'],start or now)
    summary = dict(spreadDiagnostics=diagnostics,asOf=now.isoformat(),windowDays=days,gradedMarketOnly=dataset['gradedMarketOnlyPackets'],historyLimited=audit['validationHistoryLimited'],
                   pending=audit['pendingGrades'],invalidGrades=audit['invalidGrades'],
                   coverage=dataset['factorCoverage'],benchmarks=benchmarks,**dataset['signalEvaluation'])
    db.save(provider,league,summary,now)
    return dict(status=summary['status'],gradedForecasts=sum(b['games'] for b in benchmarks),
                signalsTested=sum(c['tested']>0 for c in summary['comparisons']))
