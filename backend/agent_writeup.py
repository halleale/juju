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


def teams_without_availability(row):
    """A named player's status is evidence only for that player's team."""
    covered={e.get('team') for e in row['evidence'] if e['kind']=='availability'}
    return [team for team in (row['away'],row['home']) if team not in covered]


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
    for team, opponent in ((row['away'],row['home']),(row['home'],row['away'])):
        listed=[x for x in status if x.get('team')==team]
        rest=[x for x in row['evidence'] if x['kind']=='rest' and x.get('team')==team]
        if not (listed or rest):
            continue  # A missing report isn't evidence of health or rest.
        details=[x['detail'] for x in listed[:3]]+[x['detail'] for x in rest]
        qb=next((x for x in listed if x.get('position')=='QB' and x.get('status') in ('Out','Doubtful','Questionable')),None)
        if qb:
            question=f"The deciding matchup question: who takes the snaps, and can that quarterback and protection hold up against {opponent}’s pass rush? Juju hasn’t verified the starter or measured that matchup."
        elif row['league']=='nba':
            question=('The next check is who absorbs the missing minutes and whether the expected rotation holds up '
                      'on short rest.' if listed and rest else
                      'The next check is who absorbs the minutes if these players sit.' if listed else
                      'Check rotation changes before assigning any impact to the short turnaround.')
        else:
            question='These are listed statuses, not a verified change in the starting lineup.'
        links=list(dict.fromkeys(url for x in listed[:3]+rest for url in
            (x.get('sourceUrl'),x.get('scheduleUrl')) if url))
        parts.append({'title':f'{team}: what could change the matchup','text':' · '.join(details)+
                      (' ' if details[-1].endswith('.') else '. ')+question,'sources':links})
    if status and not any(x.get('team') in (row['away'],row['home']) for x in status):
        parts.append({'title':'What the reports say','text':'; '.join(x['detail'] for x in status[:3])+'.',
                      'sources':list(dict.fromkeys(x['sourceUrl'] for x in status[:3] if x.get('sourceUrl')))})
    missing=teams_without_availability(row)
    if missing:
        if row['league']=='ncaab' and len(missing)==2:
            gap='Juju hasn’t verified player availability, opponent-adjusted team strength, or the effect of venue and pace here.'
        else:
            gap=f"Juju did not verify any player status to show for {' or '.join(missing)} at the time of the check."
        parts.append({'title':'What’s missing','text':gap+' That does not mean everyone is available.','sources':[]})
    for w in weather[:1]:
        parts.append({'title':'Kickoff weather','text':w['detail']+' That is forecast context, not a spread adjustment.',
                      'sources':[w['sourceUrl']] if w.get('sourceUrl') else []})
    parts.append({'title':'Why there’s no pick','text':'These checks can flag a game worth looking at. Without a tested cover forecast, they cannot establish a betting edge at this spread and price.','sources':[]})
    return parts
