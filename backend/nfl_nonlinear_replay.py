"""Offline nonlinear NFL cover challenger. Archived lines never qualify live picks."""
import argparse
import csv
import json
from collections import defaultdict
from math import log
from pathlib import Path

from .nfl_cover_replay import MIN_TRAIN, TEST_END, TEST_START, prepare, team_stats
from .spread_replay import metrics


def inputs(p, signals):
    # Use the exact paired, no-vig quote and pregame passing/rest features.
    return [log(p/(1-p)),*signals]


def evaluate(rows, fit_model):
    """Expand only through prior seasons. Compare the same exact offers."""
    seasons={}
    pooled=defaultdict(list)
    for year in range(TEST_START,TEST_END+1):
        train=[r for r in rows if r[0]<year]
        test=[r for r in rows if r[0]==year]
        if len(train)<MIN_TRAIN or not test:
            continue
        candidate=fit_model([inputs(p,x) for _,p,x,_ in train],[y for *_,y in train])
        predicted=candidate.predict_proba([inputs(p,x) for _,p,x,_ in test])
        market=[(p,y) for _,p,_,y in test]
        # Keep an aggressive candidate and one fixed shrinkage level, specified
        # before reading holdout results. Neither tuning nor calibration sees the test.
        boosted=[(max(.001,min(.999,float(pair[1]))),y)
                 for pair,(_,y) in zip(predicted,market,strict=True)]
        blend=[(.75*p+.25*q,y) for (p,y),(q,_) in zip(market,boosted,strict=True)]
        named=dict(market=market,boosted=boosted,market75Boost25=blend)
        seasons[year]={'trainGames':len(train),'testGames':len(test),
                       **{k:metrics(v) for k,v in named.items()}}
        for name,pairs in named.items():
            pooled[name].extend(pairs)
    return {'status':'research_only' if pooled else 'insufficient_data','publishPicks':False,
            'scope':'archived closing half-point spreads, not a live or early-pregame test',
            'bySeason':seasons,'pooled':{k:metrics(v) for k,v in pooled.items()}}


def fit_boosted(x,y):
    from sklearn.ensemble import HistGradientBoostingClassifier
    model=HistGradientBoostingClassifier(max_iter=60,max_leaf_nodes=4,max_depth=2,
        min_samples_leaf=65,learning_rate=.035,l2_regularization=12,early_stopping=False,random_state=0)
    return model.fit(x,y)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('schedule',type=Path)
    parser.add_argument('team_files',type=Path,nargs='+')
    args=parser.parse_args()
    with args.schedule.open(newline='',encoding='utf-8') as src:
        result=evaluate(list(prepare(csv.DictReader(src),team_stats(args.team_files))),fit_boosted)
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
