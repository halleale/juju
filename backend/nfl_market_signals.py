"""Timestamped spread/price diagnostics. No picks or claims about who moved a line."""
from collections import defaultdict
from datetime import timedelta
from math import isfinite

from .briefing import break_even
from .providers import timestamp

KEY_NUMBERS=(3,7)
BOOKS=('draftkings','fanduel','betmgm')


def _pairs(snapshot,event,tip,home,away):
    at=timestamp(snapshot.get('ingestedAt'))
    if not at or at>=tip:
        return {}
    buckets=defaultdict(list)
    for q in snapshot['data'].get('quotes',[]):
        if (q.get('eventId')==event and q.get('market')=='Spread' and q.get('bookKey') in BOOKS):
            buckets[q['bookKey']].append(q)
    result={}
    for book, rows in buckets.items():
        if len(rows)!=2 or {q.get('selection') for q in rows}!={home,away}:
            continue
        if not all(q.get('timestampScope')=='market' and q.get('home')==home and q.get('away')==away
                   and timestamp(q.get('kickoff'))==tip and (update:=timestamp(q.get('providerUpdatedAt')))
                   and timedelta(0)<=at-update<=timedelta(minutes=15)
                   and type(q.get('line')) in (float,int) and isfinite(q['line']) and q['line']*2==int(q['line']*2)
                   and type(q.get('odds')) is int and 100<=abs(q['odds'])<=1000 for q in rows):
            continue
        h,a=sorted(rows,key=lambda q:q['selection']!=home)
        if h['line']!=-a['line'] or timestamp(h['providerUpdatedAt'])!=timestamp(a['providerUpdatedAt']):
            continue
        ph,pa=(break_even(q['odds']) for q in (h,a))
        if not 1<=ph+pa<=1.15:
            continue
        result[book]=(h,a)
    return result


def _leg(pair,side,observed):
    q=next(q for q in pair if q['selection']==side)
    p=break_even(q['odds'])
    return {'line':q['line'],'price':q['odds'],'breakEven':p,'marketNoVig':p/sum(break_even(x['odds']) for x in pair),
            'updatedAt':q['providerUpdatedAt'],'observedAt':observed.isoformat()}


def _move(old,new):
    a,b=old['line'],new['line']
    spread=b-a
    if spread==0 and old['price']==new['price']:
        return None
    lo,hi=sorted((a,b))
    keys=tuple(k for base in KEY_NUMBERS for k in (-base,base))
    result={'kind':'spread' if spread else 'price_only','spreadChange':spread,
            'crossedKeyNumbers':[k for k in keys if lo<k<hi],
            'touchedKeyNumbers':[k for k in keys if spread and k in (lo,hi)],
            'from':old,'to':new}
    if not spread:
        result['breakEvenChange']=new['breakEven']-old['breakEven']
    return result


def market_report(history, *, event_id, kickoff, home, away, selection, cutoff,
                  lookback=timedelta(hours=6), freshness=timedelta(minutes=15)):
    """Only market observations received before cutoff qualify; never call first saved the opener."""
    if selection not in (home,away) or not cutoff<kickoff:
        raise ValueError('Invalid pregame team or cutoff')
    by_book=defaultdict(dict)
    ambiguous=set()
    for snapshot in history:
        at=timestamp(snapshot.get('ingestedAt'))
        if not at or not timedelta(0)<=cutoff-at<=lookback:
            continue
        for book,pair in _pairs(snapshot,event_id,kickoff,home,away).items():
            leg=_leg(pair,selection,at)
            t=timestamp(leg['updatedAt'])
            old=by_book[book].get(t)
            if old and (old['line'],old['price'])!=(leg['line'],leg['price']):
                ambiguous.add((book,t))
            if not old or at<timestamp(old['observedAt']):
                by_book[book][t]=leg
    result={}
    for book, legs in by_book.items():
        if any(b==book for b,_ in ambiguous):
            continue
        points=[q for _,q in sorted(legs.items())]
        if not points or cutoff-timestamp(points[-1]['updatedAt'])>freshness:
            continue
        changes=[m for a,b in zip(points,points[1:]) if (m:=_move(a,b))]
        net=_move(points[0],points[-1])
        result[book]={'firstSaved':points[0],'latestSaved':points[-1],'observations':len(points),
                      'net':net,'transitions':changes}
    improving=sum((b['net'] or {}).get('spreadChange',0)>0 for b in result.values())
    worsening=sum((b['net'] or {}).get('spreadChange',0)<0 for b in result.values())
    return {'state':'observed' if result else 'missing','selection':selection,'books':result,
            'spreadAgreement':{'morePoints':improving,'fewerPoints':worsening},
            'causalityVerified':False,'usedInForecast':False,'publishPicks':False}


def close_comparison(history, *, entry, kickoff, closing_window=timedelta(minutes=5)):
    """Compare the exact string of saved offers to a near-close observation, not a profit estimate."""
    entry_at=timestamp(entry.get('capturedAt'))
    quote_at=timestamp(entry.get('providerUpdatedAt'))
    if (not entry_at or not quote_at or quote_at>entry_at or entry_at>=kickoff
        or timestamp(entry.get('kickoff'))!=kickoff or entry.get('selection') not in (entry.get('home'),entry.get('away'))
        or entry.get('bookKey') not in BOOKS or type(entry.get('odds')) is not int
        or not 100<=abs(entry['odds'])<=1000 or type(entry.get('line')) not in (int,float) or not isfinite(entry['line'])):
        return {'state':'unverified_entry'}
    candidates=[]
    for snap in history:
        at=timestamp(snap.get('ingestedAt'))
        if not at or not entry_at<at<kickoff or kickoff-at>closing_window:
            continue
        pair=_pairs(snap,entry['eventId'],kickoff,entry['home'],entry['away']).get(entry['bookKey'])
        if pair:
            leg=_leg(pair,entry['selection'],at)
            if kickoff-timestamp(leg['updatedAt'])<=closing_window:
                candidates.append(leg)
    if not candidates:
        return {'state':'no_near_close_quote'}
    final=max(candidates,key=lambda q:(timestamp(q['updatedAt']),timestamp(q['observedAt'])))
    if any(q['updatedAt']==final['updatedAt'] and (q['line'],q['price'])!=(final['line'],final['price'])
           for q in candidates):
        return {'state':'ambiguous_near_close_quote'}
    old={'line':entry['line'],'price':entry['odds'],'breakEven':break_even(entry['odds']),
         'updatedAt':entry['providerUpdatedAt'],'observedAt':entry_at.isoformat()}
    move=_move(old,final)
    return {'state':'near_close_saved','market':final,'entry':old,'change':move,
            'profitabilityNotInferred':True}
