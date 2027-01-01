"""Research-only NFL scoring-margin model and chronological closing-line replay."""
import argparse
from collections import Counter, defaultdict
from datetime import timedelta
import json
from math import exp, isfinite, log

from .nfl_matchup_stats import kickoff, eligible_history, adjusted_totals, read_rows
from .spread_replay import number

VERSION = 'nfl-margin-v1'
FEATURES = ('opponent_adjusted_passing', 'recent_sack_rate_matchup')
MIN_GAMES = 500


def features(stats, home, away):
    try:
        h,a = (stats[t] for t in (home,away))
        result = (10*(h['passOff']+a['passAllowed']-a['passOff']-h['passAllowed']),
                  10*(a['sackTakenRate']+h['sackMadeRate']-h['sackTakenRate']-a['sackMadeRate']))
        if min(h['games'],a['games']) >= 6 and all(isfinite(x) for x in result):
            return result
    except (KeyError,TypeError):
        pass
    return None


def historical(schedule, stats):
    schedules, boxscores = defaultdict(list), defaultdict(list)
    for row in schedule:
        schedules[row['season']].append(row)
    for row in stats:
        boxscores[row['season']].append(row)
    for season, games in sorted(schedules.items()):
        if season not in boxscores:
            continue
        cache = {}
        seen = set()
        for row in sorted(games, key=lambda r:(r['gameday'],r.get('gametime',''),r['game_id'])):
            tip = kickoff(row)
            if row['game_type'] != 'REG' or not tip:
                continue
            if row['game_id'] in seen:
                raise ValueError('Duplicate fixture')
            seen.add(row['game_id'])
            w = row['week']
            if w not in cache:
                earlier = [t for g in games if g['week']==w and g['game_type']=='REG' and (t:=kickoff(g))]
                as_of = min(earlier)-timedelta(minutes=75)
                cache[w] = adjusted_totals(eligible_history(games,boxscores[season],season,w,as_of))[0]
            x = features(cache[w],row['home_team'],row['away_team'])
            spread,h,a = (number(row[k]) for k in ('spread_line','home_score','away_score'))
            if x is not None and None not in (spread,h,a) and 2*spread==int(2*spread) and all(
                v>=0 and v==int(v) for v in (h,a)
            ):
                yield {'season':int(season),'anchor':spread,'margin':int(h-a),'x':x}


def fit(rows):
    if len(rows)<MIN_GAMES:
        raise ValueError('Not enough completed training games')
    # Ridge regression of actual margin minus market margin. No extra baseline intercept.
    # Penalty and the cap below are fixed up front, not chosen on test seasons.
    x = [r['x'] for r in rows]
    target = [r['margin']-r['anchor'] for r in rows]
    weights = [0.]*len(FEATURES)
    penalty = .10*len(rows)
    for _ in range(35):
        for j in range(len(weights)):
            weights[j] = sum(row[j]*(y-sum(row[k]*weights[k] for k in range(len(weights)) if k!=j))
                             for row,y in zip(x,target))/(penalty+sum(row[j]**2 for row in x))
    return weights


class MarginModel:
    def __init__(self, rows):
        self.weights = fit(rows)
        self.cases = Counter((r['anchor'],r['margin']) for r in rows)

    @classmethod
    def from_summary(cls, weights, cases):
        """Restore a digest-verified, fixed model without refitting on the worker."""
        model = cls.__new__(cls)
        model.weights = tuple(weights)
        model.cases = Counter({(a,m):n for a,m,n in cases})
        return model

    def distribution(self, center):
        # Smooth historical integer final margins by nearby spread, not shifted normal
        # residuals. In particular, 3 and 7 keep their actual empirical mass.
        hist = defaultdict(float)
        weights = {a:exp(-.5*((a-center)/2.5)**2) for a in {p[0] for p in self.cases}}
        for (anchor,margin), n in self.cases.items():
            hist[margin] += n*weights[anchor]
        total = sum(hist.values())
        return {k:v/total for k,v in hist.items()} if total else {}

    def forecast(self, market, line, x):
        if not isfinite(market) or abs(market)>29 or not isfinite(line) or abs(line)>35:
            raise ValueError('Unsupported spread')
        # Attribute the points that actually move the model, without inventing causality.
        raw = [w*v for w,v in zip(self.weights,x)]
        scale = min(1., 2./abs(sum(raw))) if sum(raw) else 1.
        deltas = [d*scale for d in raw]
        # Remove one input at a time with the same fixed cap and distribution.
        # No refitting, outcome-based selection, or different offer.
        def without(index):
            shift = sum(v for i,v in enumerate(raw) if i != index)
            return outcomes(self.distribution(market+max(-2., min(2., shift))),line)
        return {'market':outcomes(self.distribution(market),line),
                'model':outcomes(self.distribution(market+sum(deltas)),line),
                'marginAdjustments':dict(zip(FEATURES,deltas)),
                'modelVariants':{'without_passing':without(0),'without_pressure':without(1)}}


def outcomes(pmf, home_line):
    result = dict(cover=0., push=0., loss=0.)
    for margin,p in pmf.items():
        result[outcome(margin,home_line)] += p
    return result


def outcome(margin,line):
    adjusted = margin + line
    return 'cover' if adjusted>0 else 'loss' if adjusted<0 else 'push'


def score(rows):
    rows = list(rows)
    if not rows:
        return None
    return {'games':len(rows),'logLoss':-sum(log(max(1e-9,p[y])) for p,y in rows)/len(rows),
            'brier':sum(sum((p[k]-(k==y))**2 for k in ('cover','push','loss')) for p,y in rows)/len(rows)}


def study(rows):
    results={}
    pool=defaultdict(list)
    for year in sorted({r['season'] for r in rows if r['season']>=2022}):
        train=[r for r in rows if r['season']<year]
        if len(train)<MIN_GAMES:
            continue
        model=MarginModel(train)
        batch=defaultdict(list)
        for r in rows:
            if r['season']!=year or abs(r['anchor'])>29:
                continue
            line=-r['anchor']
            f=model.forecast(r['anchor'],line,r['x'])
            for k in ('market','model'):
                batch[k].append((f[k],outcome(r['margin'],line)))
                pool[k].append(batch[k][-1])
        results[year]={k:score(v) for k,v in batch.items()}
    return {'version':VERSION,'bySeason':results,'pooled':{k:score(v) for k,v in pool.items()},
            'basis':'Archived closing consensus; reconstructed, not vintaged, prior-week stats. Not a same-cutoff validation.',
            'publishPicks':False}


def training(paths):
    return list(historical(read_rows(paths[0]),(r for f in paths[1:] for r in read_rows(f))))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('files',nargs='+')
    a=p.parse_args()
    print(json.dumps(study(training(a.files)),indent=2))


if __name__=='__main__':
    main()
