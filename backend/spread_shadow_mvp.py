"""Private exact-line evaluations; never publishes picks or requests data."""
import argparse
from datetime import timedelta
from math import isfinite
import json
from pathlib import Path
import sqlite3

from .briefing import break_even
from .college_offer_replay import qualifying_offer_pairs
from .providers import timestamp

LEAGUES={'nfl','nba','ncaab'}
# Smoke-test guard, not a validated staking rule or launch threshold.
TEST_MIN_EDGE=.02


def valid_distribution(p):
    return (isinstance(p,dict) and set(p)=={'cover','push','loss'} and
            all(type(v) in (int,float) and isfinite(v) and 0<=v<=1 for v in p.values())
            and abs(sum(p.values())-1)<1e-6 and p['push']<1)


def evaluate(league, row):
    """Only evaluate an on-time model forecast on the unchanged, paired offer."""
    p=row.get('model')
    no=lambda reason:{'status':'not_evaluated','reason':reason,'publishPicks':False}
    if league not in LEAGUES or not valid_distribution(p):
        return no('no_valid_model_forecast')
    q,a=row.get('quote',{}),row.get('oppositeQuote',{})
    tip=timestamp(row.get('kickoff'))
    frozen=timestamp(row.get('frozenAt'))
    captured=timestamp(q.get('capturedAt'))
    if not (tip and frozen and captured and captured<=frozen
        and timedelta(minutes=60)<=tip-frozen<=tip-captured<=timedelta(minutes=75)):
        return no('forecast_outside_cutoff')
    event=row.get('eventId')
    keys=('eventId','home','away','kickoff','bookKey')
    if (not isinstance(event,str) or not event or event!=q.get('eventId')
        or any(not q.get(k) or q.get(k)!=a.get(k) for k in keys)
        or timestamp(q.get('kickoff'))!=tip
        or q.get('selection')!=q['home'] or a.get('selection')!=q['away'] or q['home']==q['away']
        or any(o.get('league',league)!=league or o.get('market','Spread')!='Spread' for o in (q,a))):
        return no('offer_identity_mismatch')
    context=row.get('modelContext')
    if (not isinstance(context,dict) or context.get('eventId')!=event or context.get('league')!=league
        or type(context.get('homeLine')) not in (int,float) or context['homeLine']!=q.get('line')
        or timestamp(context.get('cutoff'))!=tip-timedelta(minutes=60)
        or not isinstance(context.get('modelVersion'),str) or not context['modelVersion'].strip()):
        return no('forecast_spread_not_verified')
    if q.get('line') is not None and type(q['line']) in (int,float) and q['line']%1 and p['push']>1e-9:
        return no('invalid_push_for_half_point')
    for offer in (q,a):
        updated=timestamp(offer.get('providerUpdatedAt'))
        if (timestamp(offer.get('capturedAt'))!=captured or not updated or updated>captured
            or frozen-updated>timedelta(minutes=15) or type(offer.get('odds')) is not int
            or not 100<=abs(offer['odds'])<=1000 or type(offer.get('line')) not in (int,float)
            or not isfinite(offer['line']) or offer['line']%.5):
            return no('stale_or_invalid_offer')
    if q['line']!=-a['line']:
        return no('unpaired_exact_spread')
    book_home,book_away=(break_even(offer['odds']) for offer in (q,a))
    if not 1<=book_home+book_away<=1.15:
        return no('invalid_market_price_pair')
    likely=q if p['cover']>p['loss'] else a if p['loss']>p['cover'] else None
    option=[]
    for offer,win,loss,be in ((q,p['cover'],p['loss'],book_home),(a,p['loss'],p['cover'],book_away)):
        conditional=win/(win+loss)
        profit=win*(1/be-1)-loss
        option.append((profit,conditional-be,conditional,be/(book_home+book_away),offer,win))
    best=max(option,key=lambda x:x[0])
    likely_result=next((o for o in option if o[4] is likely),None)
    value=best[0]>0 and best[1]>=TEST_MIN_EDGE
    def label(o):
        return {k:o[k] for k in ('selection','line','odds','bookKey','capturedAt')}
    shifts=row.get('marginAdjustments',{})
    directions={k:v for k,v in shifts.items() if type(v) in (int,float) and isfinite(v)} if isinstance(shifts,dict) else {}
    return {'status':'test_lean' if value else 'test_pass',
            'reason':'cleared_test_price_guard' if value else 'price_did_not_clear_test_guard',
            'likelyCoverSide':{**label(likely),'modelCover':likely_result[5]} if likely_result else None,'testOffer':label(best[4]) if value else None,
            'evaluatedOffer':{**label(best[4]),'modelCover':best[5],
                              'marketCoverGivenNoPush':best[3],'modelCoverGivenNoPush':best[2]},
            'modelPush':p['push'],
            'adjustmentsHomeMarginPoints':directions,'publishPicks':False}


def audit(db):
    from .nfl_margin_shadow import latest
    result={}
    eligible=0
    for (tip,) in db.execute("SELECT DISTINCT target FROM snapshots WHERE provider='nfl-margin-group'"):
        _,_,receipt=latest(db,'nfl-margin-group',tip)
        for row in receipt.get('forecasts',[]):
            eligible+=1
            state=evaluate('nfl',row)['status']
            result[state]=result.get(state,0)+1
    out={'nfl':{'frozen':eligible,**result},'recommendationsEnabled':False}
    for league in ('nba','ncaab'):
        snapshots=[{'ingestedAt':at,'data':json.loads(body)} for at,body in db.execute(
            "SELECT at,body FROM snapshots WHERE provider='odds' AND target=?",(league+':spreads',))]
        out[league]=qualifying_offer_pairs(snapshots,league)[0]
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ledger',type=Path)
    args=parser.parse_args()
    with sqlite3.connect(args.ledger.resolve().as_uri()+'?mode=ro',uri=True) as db:
        print(json.dumps(audit(db),indent=2))


if __name__=='__main__':
    main()
