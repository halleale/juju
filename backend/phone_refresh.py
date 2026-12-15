"""One idempotent provider scan and an atomic private saved-page render."""
import argparse
import json
import os
import re
from pathlib import Path

from .live_pilot import LEAGUES, run
from .nba_injuries import collect_report
from .phone_today import render
from .providers import ProviderError, Providers, timestamp
from .store import BudgetExceeded, Store


def refresh(client, slot, output, nba_report=collect_report, collector=run):
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}-[a-z0-9]{1,16}',slot):
        raise ValueError('Expected a dated publication slot.')
    marker=Path(client.store.path).parent / f'phone-refresh-{slot}.json'
    # Consume the slot before any request; never repeat paid calls after failure.
    with marker.open('x',encoding='utf-8') as file:
        file.write(json.dumps({'status':'started'}))
    try:
        try:
            report=nba_report(client.store,client.clock())
        except (ProviderError,ValueError,OSError):
            report=None
        def cached_report(*_):
            if report is None:
                raise ValueError('No confirmed NBA report.')
            return report
        started=client.clock()
        scan=collector(client,nba_report=cached_report)
        checks=scan.get('leagueChecks',{})
        if set(checks)!=set(LEAGUES) or any(c.get('status')!='saved' or
                  not c.get('freshEvents') or not c.get('capturedAt') or
                  timestamp(c['capturedAt'])<started for c in checks.values()):
            raise ValueError('Incomplete fresh capture. Kept the prior phone page.')
        page,summary=render(client.store,client.clock())
        if set(summary)!=set(LEAGUES) or any(not s['games'] or s['capturedAt']!=checks[k]['capturedAt'] for k,s in summary.items()):
            raise ValueError('Capture does not match the scan. Kept the prior phone page.')
        tmp=output.with_suffix('.tmp')
        tmp.write_text(page,encoding='utf-8')
        tmp.replace(output)
        result={'scan':scan,'page':summary}
        marker.write_text(json.dumps(result),encoding='utf-8')
        return result
    except (ProviderError,BudgetExceeded,ValueError,OSError):
        marker.write_text(json.dumps({'status':'failed; do not retry paid calls for this slot'}),encoding='utf-8')
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--slot',required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    try:
        print(json.dumps(refresh(Providers(Store(os.environ['RESEARCH_DB_PATH'])),args.slot,args.out),indent=2))
    except FileExistsError:
        raise SystemExit('That slot was already attempted; no new calls sent.') from None
    except (ProviderError,BudgetExceeded,ValueError,OSError) as exc:
        raise SystemExit(str(exc)) from None


if __name__=='__main__':
    main()
