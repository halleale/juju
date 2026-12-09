"""Pregame reporting from saved quotes only. Never a forecast or bet recommendation."""
from datetime import timedelta
from statistics import median

from .briefing import active_quotes, break_even
from .providers import timestamp


def favorable(selection, point):
    return -point if selection == 'Over' else point


def paired_quote(rows, q):
    if q['market'] == 'Total':
        side, point = ('Under' if q['selection'] == 'Over' else 'Over'), q['line']
    else:
        side = q['home'] if q['selection'] == q['away'] else q['away']
        point = -q['line']
    other = rows.get((q['eventId'], q['bookKey'], side))
    if other and other['line'] == point and other['providerUpdatedAt'] == q['providerUpdatedAt']:
        return other
    return None


def same_game(a, b):
    return all(a[k] == b[k] for k in ('kickoff', 'home', 'away', 'market'))



def lag_for(q, peers, earlier):
    old = earlier.get((q['eventId'],q['bookKey'],q['selection']))
    if (not old or not same_game(old,q) or (old['line'],old['odds']) != (q['line'],q['odds'])
        or timestamp(q['providerUpdatedAt']) < timestamp(old['providerUpdatedAt'])):
        return []
    moved=[]
    for p in peers:
        prev=earlier.get((q['eventId'],p['bookKey'],q['selection']))
        if (prev and same_game(prev,p) and prev['line']==old['line'] and
            timestamp(p['providerUpdatedAt']) > timestamp(prev['providerUpdatedAt']) and
            favorable(q['selection'],q['line']) >= favorable(q['selection'],p['line'])+.5 and q['odds']>=p['odds']):
            moved.append({'book':p['book'],'line':p['line'],'odds':p['odds'],'at':p['providerUpdatedAt']})
    return moved if len(moved)>=2 else []


def anchors(snapshots, now):
    indexed=[]
    for snap in snapshots[1:]:
        at=timestamp(snap['ingestedAt'])
        if not at or not timedelta(0) <= now-at <= timedelta(minutes=20):
            break
        indexed.append(active_quotes(snap,at))
    return indexed


def retained_lag(q, peers, history):
    key=(q['eventId'],q['bookKey'],q['selection'])
    # Walk backward to the last common number, only while the original offer
    # was continuously observed at the same point and price. Verify peers
    # never became better than the held offer between the origin and now.
    unbroken=list(peers)
    for earlier in history:
        old=earlier.get(key)
        if (not old or not same_game(old,q) or (old['line'],old['odds'])!=(q['line'],q['odds']) or
            timestamp(old['providerUpdatedAt'])>timestamp(q['providerUpdatedAt'])):
            return []
        unbroken=[p for p in unbroken if (prev:=earlier.get((q['eventId'],p['bookKey'],p['selection']))) and
                  same_game(p,prev) and timestamp(prev['providerUpdatedAt'])<=timestamp(p['providerUpdatedAt']) and
                  favorable(q['selection'],prev['line'])<=favorable(q['selection'],q['line'])]
        if len(unbroken)<2:
            return []
        lag=lag_for(q,unbroken,earlier)
        if lag:
            return lag
    return []


def holdouts(snapshots, now):
    history=anchors(snapshots,now)
    if not history:
        return []
    groups={}
    for q in active_quotes(snapshots[0],now).values():
        groups.setdefault((q['eventId'],q['selection']),[]).append(q)
    found=[]
    for peers in groups.values():
        for q in peers:
            lag=retained_lag(q,[p for p in peers if p['bookKey']!=q['bookKey'] and same_game(p,q)],history)
            if lag:
                found.append({'eventId':q['eventId'],'bookKey':q['bookKey'],'selection':q['selection'],
                              'line':q['line'],'odds':q['odds'],'at':q['providerUpdatedAt'],'peers':lag})
    return found

def analysis(snapshots, event, now, contexts):
    if not snapshots:
        return {'offers': [], 'contexts': []}
    current = [q for q in active_quotes(snapshots[0], now).values() if q['eventId'] == event]
    if not current:
        return {'offers': [], 'contexts': []}
    safe_history = []
    for snap in snapshots:
        observed = timestamp(snap['ingestedAt'])
        if observed and now - timedelta(hours=72) <= observed <= now:
            safe_history.append((observed, active_quotes(snap, observed)))
    recent_index = anchors(snapshots,now)
    cur_lookup = {(q['eventId'], q['bookKey'], q['selection']): q for q in current}
    offers = []
    for q in current:
        key = (event,q['bookKey'],q['selection'])
        points = []
        for at, rows in reversed(safe_history):
            old = rows.get(key)
            if not old or not same_game(old, q):
                continue
            point = {'line': old['line'], 'odds':old['odds'], 'at':old['providerUpdatedAt']}
            if not points or timestamp(point['at']) > timestamp(points[-1]['at']):
                points.append(point)
        if not points or points[-1]['at'] != q['providerUpdatedAt'] or points[-1]['line'] != q['line'] or points[-1]['odds'] != q['odds']:
            points = []  # conflicting timestamp history; don't attribute a move
        peers = [p for p in current if p['selection'] == q['selection'] and p['bookKey'] != q['bookKey'] and same_game(p,q)]
        lag = retained_lag(q,peers,recent_index)
        refs = []
        # Whole lines can push. Don't present a binary cover probability on those lines.
        if abs(q['line']) % 1 == .5:
            for p in peers:
                if p['line'] == q['line'] and (other := paired_quote(cur_lookup,p)):
                    a,b = break_even(p['odds']),break_even(other['odds'])
                    refs.append({'book':p['book'],'forOdds':p['odds'],'againstOdds':other['odds'],'fair':a/(a+b),'at':p['providerUpdatedAt']})
        p = median(r['fair'] for r in refs) if len(refs) >= 2 else None
        history = points
        if len(points) > 8:
            # Keep first, most extreme observed points and the most recent updates.
            indices = {0, max(range(len(points)),key=lambda i:points[i]['line']),
                       min(range(len(points)),key=lambda i:points[i]['line']), *range(len(points)-5,len(points))}
            history = [points[i] for i in sorted(indices)]
        offers.append({'bookKey': q['bookKey'], 'book':q['book'], 'selection':q['selection'], 'line':q['line'],
                       'odds':q['odds'], 'at':q['providerUpdatedAt'], 'history':history,
                       'lag':lag if len(lag) >= 2 else [], 'marketProbability':p,
                       'references':refs if p is not None else [], 'breakEven':break_even(q['odds'])})
    kickoff = timestamp(current[0]['kickoff'])
    return {'offers':offers,'contexts':[row for row in contexts if timestamp(row['observedAt']) <= now < timestamp(row['validThrough']) <= kickoff]}
