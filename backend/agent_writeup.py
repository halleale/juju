"""Deterministic match write-ups from checked market and source records."""
from collections import defaultdict
from datetime import timedelta

from .briefing import active_quotes, break_even
from .providers import timestamp

BOOK_NAMES={'draftkings':'DraftKings','fanduel':'FanDuel','betmgm':'BetMGM'}


def evidence_moves(snap, earlier, event, home):
    """Compare same-book, home-side quotes saved up to 24h apart, never infer cause."""
    if not snap or not earlier:
        return []
    now=timestamp(snap['ingestedAt'])
    then=timestamp(earlier['ingestedAt'])
    if not now or not then or not timedelta(0)<now-then<=timedelta(hours=24):
        return []
    current=active_quotes(snap,now)
    previous=active_quotes(earlier,then)
    moves=[]
    for key,q in current.items():
        old=previous.get(key)
        if (key[0]!=event or q['selection']!=home or q['market']!='Spread' or not old or
            any(q[k]!=old[k] for k in ('home','away','kickoff','market')) or
            timestamp(q['providerUpdatedAt'])<=timestamp(old['providerUpdatedAt'])):
            continue
        change=q['line']-old['line']
        price=break_even(q['odds'])-break_even(old['odds'])
        if abs(change)>=.5 or (not change and abs(price)>=.02):
            moves.append({'kind':'spread' if change else 'price','selection':home,'bookKey':q['bookKey'],
                'fromLine':old['line'],'toLine':q['line'],'fromOdds':old['odds'],'toOdds':q['odds'],
                'fromUpdatedAt':old['providerUpdatedAt'],'toUpdatedAt':q['providerUpdatedAt']})
    return moves


def narrative(row):
    parts=[]
    moves=row['moves']
    if moves:
        grouped=defaultdict(set)
        for m in moves:
            kind=m['kind']
            raw=(m['toLine']-m['fromLine'] if kind=='spread' else
                 break_even(m['fromOdds'])-break_even(m['toOdds']))
            grouped[m['selection'],kind,raw>0].add(m['bookKey'])
        m=max(moves,key=lambda r:(r['kind']=='spread',abs(r['toLine']-r['fromLine']),
            abs(break_even(r['toOdds'])-break_even(r['fromOdds']))))
        who=m['selection']
        book=BOOK_NAMES.get(m['bookKey'],m['bookKey'])
        if m['kind']=='spread':
            direction=m['toLine']>m['fromLine']
            read=f"{who} moved from {m['fromLine']:+g} to {m['toLine']:+g} at {book} between saved scans."
        else:
            direction=break_even(m['toOdds'])<break_even(m['fromOdds'])
            effect='improved' if direction else 'got worse'
            read=(f"{who} held at {m['toLine']:+g} at {book}, but the payout {effect} "
                  f"from {m['fromOdds']:+d} to {m['toOdds']:+d}.")
        similar=len(grouped[who,m['kind'],direction])
        opposite=len(grouped[who,m['kind'],not direction])
        if opposite:
            read+=' Another tracked book moved in the opposite direction.'
        elif similar>1:
            read+=f' {similar} tracked books moved in that direction.'
        read+=' That changes the offer, but does not establish what caused the move or which side is undervalued.'
        parts.append({'title':'What changed','text':read,'sources':[row['sourceUrl']]})
    else:
        parts.append({'title':'What changed','text':'The saved comparisons did not identify a material movement we can verify. That is not proof the market was quiet.','sources':[row['sourceUrl']]})

    # A whole point next to the half point changes exactly one final margin.
    for team in (row['home'],row['away']):
        offered=[o for o in row.get('offers',[]) if o['selection']==team and o['line']>0]
        choices={}
        for o in sorted(offered,key=lambda x:break_even(x['odds'])):
            choices.setdefault(o['line'],o)
        pair=next(((choices[k-.5],choices[k]) for k in sorted(choices) if k%1==0 and k-.5 in choices),None)
        if pair:
            smaller,larger=pair
            venue=lambda o:BOOK_NAMES.get(o['bookKey'],o['bookKey'])
            price_tradeoff=(' The extra half-point comes with a lower payout on a win.'
                if break_even(larger['odds'])>break_even(smaller['odds']) else '')
            explanation=(f"{team} was {smaller['line']:+g} ({smaller['odds']:+d}) at {venue(smaller)} and "
                         f"{larger['line']:+g} ({larger['odds']:+d}) at {venue(larger)}. "
                         f"A {larger['line']:g}-point loss loses at {smaller['line']:+g} and pushes at {larger['line']:+g}."
                         +price_tradeoff+' We haven’t estimated how likely that margin is.')
            parts.append({'title':'Why the exact line matters','text':explanation,'sources':[row['sourceUrl']]})
            break

    status=[x for x in row['evidence'] if x['kind']=='availability']
    weather=[x for x in row['evidence'] if x['kind']=='weather']
    if status:
        qb=any(x.get('position')=='QB' for x in status)
        message='; '.join(x['detail'] for x in status[:3])+'. '
        message+=('Quarterback availability could affect the matchup, but this is not a confirmed depth chart or a measured spread adjustment.'
                  if qb else 'These are listed player statuses, not proof of a lineup change or the reason a price moved.')
        parts.append({'title':'What the reports say','text':message,'sources':list(dict.fromkeys(
            x['sourceUrl'] for x in status[:3] if x.get('sourceUrl')))})
    elif row['league']=='ncaab':
        parts.append({'title':'What’s missing','text':'Juju did not verify an availability report for this college matchup. No news was not treated as good news.','sources':[]})
    else:
        parts.append({'title':'What’s missing','text':'Juju did not verify player availability for this pairing at the time of the check.','sources':[]})
    for w in weather[:1]:
        parts.append({'title':'Kickoff weather','text':w['detail']+' That is forecast context, not a spread adjustment.',
                      'sources':[w['sourceUrl']] if w.get('sourceUrl') else []})
    parts.append({'title':'Why Juju passed','text':'These checks can flag a game worth looking at. Without a tested cover forecast, they cannot establish a betting edge at this spread and price.','sources':[]})
    return parts
