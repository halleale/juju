"""Diagnostics and offline export of prospectively observed feature packets."""
from collections import Counter
from math import log
from .providers import timestamp
from .pregame_features import numeric
from .validation_metrics import score_summary


class DatasetAudit:
    def __init__(self,factors,include_rows=False):
        self.registered = self.frozen = self.graded = self.market_only = 0
        self.counts = {f:Counter() for f in factors}
        self.include_rows = include_rows
        self.rows = []
        self.benchmark = []

    def observe(self,row,packet):
        self.registered += 1
        if not packet:
            for counts in self.counts.values():
                counts['not_frozen'] += 1
            return
        self.frozen += 1
        for factor,counts in self.counts.items():
            counts[packet['factors'][factor]['status']] += 1

    def grade(self,row,packet,offer,final_id,graded_at,evaluated,forecast):
        if not packet:
            return
        self.graded += 1
        self.market_only += int(not forecast)
        if self.include_rows:
            self.rows.append({
                'league': row['league'], 'eventId': row['eventId'], 'decision':row.get('status'),
                'home':row['home'],'away':row['away'],'kickoff':row['kickoff'],
                'modelVersion':row.get('modelVersion'),'modelFingerprint':row.get('modelFingerprint'),
                'features':packet,
                'exactOffer':{k:evaluated[k] for k in ('selection','line','odds','bookKey','capturedAt')},
                'modelCoverGivenNoPush':evaluated.get('modelCoverGivenNoPush'),
                'forecastAvailable':forecast,
                'marketCoverGivenNoPush':evaluated['marketCoverGivenNoPush'],
                'settlement':offer['settlement'],'finalSnapshotId':final_id,'gradedAt':graded_at.isoformat(),
                'recommendationsEnabled':False,
            })
        market = packet['factors']['market']
        prior = market.get('prior')
        if not isinstance(prior,dict):
            return
        prior_p = prior.get('priorHomeNoVigProbability')
        # Compare old and current prices only on the SAME book/line/side.
        # A moved spread must never be converted into a same-offer probability.
        if (offer['settlement'] not in ('cover','loss') or not numeric(prior_p,0,1) or market.get('bookKey')!=offer['bookKey']
                or not numeric(market.get('homeLine'),-60,60) or prior.get('homeLine')!=market['homeLine']
                or not numeric(market.get('homeNoVigProbability'),0,1)):
            return
        home = offer['selection']==row['home']
        line = market['homeLine'] if home else -market['homeLine']
        odds = market.get('homeOdds') if home else market.get('awayOdds')
        if line!=offer['line'] or odds!=offer['odds'] or market.get('capturedAt')!=offer['capturedAt']:
            return
        prior_p = prior_p if home else 1-prior_p
        current_p = market['homeNoVigProbability'] if home else 1-market['homeNoVigProbability']
        if abs(current_p-evaluated['marketCoverGivenNoPush'])>1e-9:
            return
        y = int(offer['settlement']=='cover')
        def loss(p):
            p = min(1-1e-12,max(1e-12,p))
            return -log(p if y else 1-p)
        self.benchmark.append({'tip':timestamp(row['kickoff']),'probability':prior_p,'outcome':y,
                               'brier':(prior_p-y)**2,'marketBrier':(current_p-y)**2,
                               'logLoss':loss(prior_p),'marketLogLoss':loss(current_p)})

    def summary(self):
        result = {'registeredGames':self.registered,'frozenPackets':self.frozen,'gradedPackets':self.graded,
                  'factorCoverage':{k:dict(v) for k,v in self.counts.items()},'gradedMarketOnlyPackets':self.market_only,
                  'priorSameLineBenchmark':None,'recommendationsEnabled':False,
                  'trainingReady':False}
        if self.benchmark:
            score = score_summary(self.benchmark)
            result['priorSameLineBenchmark'] = {
                'games':score['samples'],'slateDays':score['slateDays'],
                'priorBrier':score['brier'],'cutoffBrier':score['marketBrier'],
                'priorLogLoss':score['logLoss'],'cutoffLogLoss':score['marketLogLoss'],
                'priorImprovement95':score['brierImprovement95'],
                'status':'exploratory_same_book_same_line_only',
            }
        if self.include_rows:
            result['rows'] = self.rows
            from .signal_evaluation import evaluate
            result['signalEvaluation'] = evaluate(self.rows)
        return result
