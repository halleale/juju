"""Offline import of verified legacy Juju receipts, never a provider call.

Native projections are limited to independently verified NBA schedule card proof.
Everything else belongs to an explicitly archival, non-forecast namespace.
"""
import argparse
import base64
import hashlib
import json
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .store import Store
from .nba_injuries import ET, TEAMS, from_pdf, parse_report
from .providers import timestamp

ARCHIVE = 'legacy-audit-v1'
TABLES = {
    'readmodel': {'events': None, 'slate_observations': 'observed_at',
                  'schedule_observations': 'observed_at', 'revisions': 'observed_at'},
    'situational-nba': {'artifact': None, 'fixture': None, 'evidence': 'observed_at',
                        'forecast': 'frozen_at', 'association': None, 'grade': 'final_observed_at'},
    'situational-nfl': {'artifact': None, 'fixture': None, 'evidence': 'observed_at',
                        'forecast': 'frozen_at', 'association': None, 'grade': 'final_observed_at'},
    'odds-1330': {'epoch': 'start', 'claims': 'attempted', 'identity': None,
                  'quarantine': None, 'raw_responses': 'observedAt'},
    'odds-1600': {'epoch': 'start', 'claims': 'attempted', 'identity': None,
                  'quarantine': None, 'raw_responses': 'observedAt'},
}
# No use of this sentinel as a fact timestamp: source records without observation times
# (identities/artifact metadata) are explicitly marked undated.
UNDATED = '1970-01-01T00:00:00+00:00'

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)

def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def encode(value):
    if isinstance(value, bytes):
        return {'encoding': 'base64', 'bytes': base64.b64encode(value).decode(),
                'sha256': hashlib.sha256(value).hexdigest()}
    return value

def valid_time(value):
    if not value:
        return None
    parsed = timestamp(value)
    if parsed is None or parsed.tzinfo is None:
        raise ValueError('invalid source observation timestamp')
    return parsed.astimezone(timezone.utc).isoformat()

def sqlite_rows(path, table):
    if not path.is_file():
        raise FileNotFoundError(path)
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        columns = db.execute(f'PRAGMA table_info({table})').fetchall()
        if not columns:
            raise ValueError('missing table '+table)
        pk = [r['name'] for r in sorted(columns,key=lambda r:r['pk']) if r['pk']]
        if not pk:
            raise ValueError('missing stable primary key '+table)
        for row in db.execute(f'SELECT * FROM {table}'):
            yield dict(row), pk

def archive_records(label, path):
    for table, at_col in TABLES[label].items():
        for row, pk in sqlite_rows(path,table):
            if table=='raw_responses':
                if hashlib.sha256(row['body']).hexdigest()!=row['sha256']:
                    raise ValueError('raw odds digest mismatch')
                # Only allow quota header names, never authorization headers.
                headers = json.loads(row['quotaHeaders'])
                if any(k.lower() not in {'x-requests-used','x-requests-last','x-requests-remaining'} for k,v in headers):
                    raise ValueError('unexpected persisted provider header')
            if table=='artifact' and hashlib.sha256(row['bytes']).hexdigest()!=row['digest']:
                raise ValueError('raw evidence digest mismatch')
            at = valid_time(row.get(at_col)) if at_col else None
            values = {k:encode(v) for k,v in row.items()}
            key = [values[k] for k in pk]
            identity = {'source':label,'table':table,'primaryKey':key}
            payload = {**identity,'record':values,'sourceObservedAt':at,
                       'archivalOnly':True,'forecastsEnabled':False}
            yield ARCHIVE, label+':'+table+':'+digest(identity), at or UNDATED, payload

def schedule_records(root):
    """Project only official card proofs (never infer scheduled status from kickoff)."""
    for path in sorted(set(root.glob('basketball-horizon-runs/*/nba-*/proof.json')) |
                       set(root.glob('nba-injury-near-tip/*/schedule-proof.json'))):
        doc = json.loads(path.read_text())
        if doc.get('status')!='verified':
            continue
        at = valid_time(doc['observedAt'])
        url = doc['sourceUrl']
        if not url.startswith('https://www.nba.com/games?date='):
            raise ValueError('unexpected official schedule URL')
        day = url.rsplit('=',1)[1]
        proof=doc['proof']
        if not proof['noPagination'] or proof['calendarCount']!=proof['cardCount'] or len(proof['cards'])!=proof['cardCount']:
            raise ValueError('incomplete official schedule source')
        games = []
        for card in proof['cards']:
            tip = timestamp(card['tip'])
            if (not tip or tip.astimezone(ET).date().isoformat()!=day or
                card['home'] not in TEAMS.values() or card['away'] not in TEAMS.values() or
                card['status'] not in (1,2,3)):
                raise ValueError('invalid official card proof')
            games.append({**{k:card[k] for k in ('gameId','home','away','status')},'tip':tip.isoformat()})
        if len({g['gameId'] for g in games})!=len(games):
            raise ValueError('duplicate official card')
        games.sort(key=lambda g:g['gameId'])
        identity = {'source':'official-nba-proof','table':'schedule','primaryKey':[day,at,doc['sha256']]}
        yield ARCHIVE, 'official-nba-proof:schedule:'+digest(identity), at, {
            **identity, 'record':doc, 'sourceObservedAt':at,'archivalOnly':True,'forecastsEnabled':False}
        yield 'nba-official-schedule', day, at, {'games':games, 'legacySourceSha256':doc['sha256'],
             'sourceUrl':url, 'sourceObservedAt':at, 'notLiveRefresh':True}

def injury_records(root):
    for pdf in sorted(root.glob('nba-injury-near-tip/*/raw-official-report/report.pdf')):
        doc=json.loads((pdf.parent.parent/'source-report.json').read_text())
        terminal=json.loads((pdf.parent.parent/'result.json').read_text())
        report=doc['report']
        sha=hashlib.sha256(pdf.read_bytes()).hexdigest()
        at=valid_time(report['retrievedAt'])
        if terminal['status']!='complete' or sha!=report['pdfSha256'] or sha!=terminal['reportSHA256']:
            raise ValueError('raw NBA injury report digest mismatch')
        published, rows=parse_report(from_pdf(pdf.read_bytes()))
        key=lambda r:tuple(r.get(k) for k in ('gameDate','wallTime','matchup','team','player','status'))
        listed=[r for r in report['rows'] if r.get('submission')=='listed']
        if (valid_time(published.isoformat())!=valid_time(report['publishedAt']) or
            set(map(key,rows))!=set(map(key,listed)) or len(rows)!=len(listed)):
            raise ValueError('native NBA injury parser disagrees with verified source')
        # Native contract intentionally omits not-submitted teams; full report remains archival.
        identity={'source':'official-nba-proof','table':'injury','primaryKey':[sha,at]}
        yield ARCHIVE, 'official-nba-proof:injury:'+digest(identity),at,{
            **identity,'record':{'report':report,'rawPdf':encode(pdf.read_bytes())},
            'sourceObservedAt':at,'archivalOnly':True,'forecastsEnabled':False}
        yield 'nba-official','injuries',at,{'publishedAt':published.isoformat(),'url':report['url'],
                 'rows':rows,'legacySourceSha256':sha,'sourceObservedAt':at,'notLiveRefresh':True}

def run(store, source_root):
    root=Path(source_root)
    files={
        'readmodel': root/'free-source-rebuild/isolated-readmodel.sqlite',
        'situational-nba':root/'situational-learning-20261225/nba-isolated.sqlite',
        'situational-nfl':root/'situational-learning-20261225/isolated.sqlite',
        'odds-1330':root/'today-epoch-1330Z/ledger.sqlite',
        'odds-1600':root/'today-continuation-1600Z/ledger.sqlite',
    }
    counts=Counter()
    rows=[]
    for label,path in files.items():
        rows.extend(archive_records(label,path))
    rows.extend(schedule_records(root/'free-source-rebuild'))
    rows.extend(injury_records(root/'free-source-rebuild'))
    # Validate sources before writing; preserve date order for latest native projections.
    rows.sort(key=lambda r:(r[2],r[0],r[1]))
    with store.connect() as db:
        if store.backend=='sqlite':
            db.execute('BEGIN IMMEDIATE')
        else:
            db.execute('SELECT pg_advisory_xact_lock(87236427)')
        for provider,target,at,body in rows:
            existing=db.execute(store._sql('SELECT at,body FROM snapshots WHERE provider=? AND target=? ORDER BY id DESC'),(provider,target)).fetchall()
            same=[r for r in existing if valid_time(r[0])==at]
            if any(canonical(json.loads(r[1]))==canonical(body) for r in same):
                counts['duplicate']+=1;continue
            if provider==ARCHIVE and existing:
                raise ValueError('immutable archive conflict '+target)
            if provider!=ARCHIVE and any(timestamp(r[0])>=timestamp(at) for r in existing):
                # Never insert an older projection after a current native row.
                counts['nativeSkippedExistingNewer']+=1;continue
            db.execute(store._sql('INSERT INTO snapshots(provider,target,at,body) VALUES(?,?,?,?)'),
                       (provider,target,at,canonical(body)))
            counts['archiveInserted' if provider==ARCHIVE else ('nativeScheduleInserted' if provider=='nba-official-schedule' else 'nativeInjuryInserted')]+=1
            if provider==ARCHIVE:
                counts[body['source']+':'+body['table']]+=1
    return dict(counts)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source-root', required=True,type=Path)
    p.add_argument('--target-sqlite', required=True,type=Path, help='explicit isolated SQLite file; no ambient DATABASE_URL')
    p.add_argument('--apply',action='store_true',required=True)
    args=p.parse_args()
    if args.target_sqlite.resolve().is_relative_to(args.source_root.resolve()):
        raise ValueError('target cannot be inside source root')
    print(json.dumps(run(Store(path=args.target_sqlite),args.source_root),sort_keys=True))

if __name__=='__main__':
    main()
