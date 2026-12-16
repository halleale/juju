"""Read stored college odds only. Prepare fixed-cutoff paired offers for validation."""
import argparse
import json
import sqlite3
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from .agent_writeup import BOOK_NAMES
from .briefing import active_quotes, break_even
from .providers import timestamp

LEAD=timedelta(minutes=60)
CAPTURE_TOLERANCE=timedelta(minutes=15)
BOOK_ORDER=tuple(BOOK_NAMES)


def qualifying_offer_pairs(snapshots, league='ncaab'):
    """One game, one cutoff, one preferred complete book per event. Keep pushes possible."""
    if league not in ('nba','ncaab'):
        raise ValueError('Unsupported basketball league')
    seen=defaultdict(set)
    candidates=defaultdict(list)
    for snap in snapshots:
        captured=timestamp(snap.get('ingestedAt'))
        if not captured:
            continue
        for row in snap['data']['quotes']:
            if row.get('league')==league and row.get('market')=='Spread':
                if tip:=timestamp(row.get('kickoff')):
                    seen[row['eventId']].add((row['home'],row['away'],tip))
        books=defaultdict(dict)
        for (event,book,side),row in active_quotes(snap,captured).items():
            tip=timestamp(row.get('kickoff'))
            if (row.get('league')!=league or row.get('market')!='Spread' or book not in BOOK_ORDER
                or not tip or not CAPTURE_TOLERANCE >= tip-LEAD-captured >= timedelta(0)
                or row['line']%.5 or type(row['odds']) is not int or abs(row['odds'])<100):
                continue
            books[event,book,row['home'],row['away'],tip][side]=row
        for (event,book,home,away,tip),sides in books.items():
            if home==away or set(sides)!={home,away}:
                continue
            h,a=sides[home],sides[away]
            if h['line']!=-a['line']:
                continue
            ph,pa=break_even(h['odds']),break_even(a['odds'])
            if not 1<=ph+pa<=1.15:
                continue
            candidates[event].append((captured,BOOK_ORDER.index(book),{
                'eventId':event,'home':home,'away':away,'tip':tip.isoformat(),
                'cutoff':(tip-LEAD).isoformat(),'capturedAt':captured.isoformat(),'book':book,
                'homeSpread':h['line'],'homePrice':h['odds'],'awaySpread':a['line'],'awayPrice':a['odds'],
                'homeUpdatedAt':h['providerUpdatedAt'],'awayUpdatedAt':a['providerUpdatedAt'],
                'marketHomeConditionalNoPush':ph/(ph+pa)
            }))
    result=[]
    for event, rows in candidates.items():
        if len(seen[event])!=1:
            continue
        latest=max(x[0] for x in rows)
        tie=[x for x in rows if x[0]==latest]
        pref=min(x[1] for x in tie)
        matching=[x[2] for x in tie if x[1]==pref]
        if all(row==matching[0] for row in matching):
            result.append(matching[0])
    return {'observedEvents':len(seen),'qualifyingEvents':len(result),'skippedEvents':len(seen)-len(result),
            'ambiguousIdentities':sum(len(identities)>1 for identities in seen.values()),
            'recommendationsEnabled':False},sorted(result,key=lambda x:(x['tip'],x['eventId']))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('ledger',type=Path)
    args=p.parse_args()
    uri=args.ledger.resolve().as_uri()+'?mode=ro'
    with sqlite3.connect(uri,uri=True) as db:
        scans=[{'ingestedAt':at,'data':json.loads(data)} for at,data in db.execute(
            "SELECT at,body FROM snapshots WHERE provider='odds' AND target='ncaab:spreads'")]
    summary,_=qualifying_offer_pairs(scans)
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    main()
