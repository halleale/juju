"""Import a bounded, official NBA injury report. No inferred status for unlisted players."""
from datetime import datetime, timedelta
from html.parser import HTMLParser
import re
import shutil
import subprocess
from zoneinfo import ZoneInfo

from .providers import request, timestamp

ET=ZoneInfo('America/New_York')
INDEX='https://www.nba.com/players/injury-report'
PDF=re.compile(r'https://ak-static\.cms\.nba\.com/referee/injury/Injury-Report_(\d{4}-\d\d-\d\d)_(\d\d_\d\d[AP]M)\.pdf')
STATE={'Out','Doubtful','Questionable','Probable','Available'}


class Links(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.reports=[]
        self.feed(html)

    def handle_starttag(self, name, attrs):
        if name!='a':
            return
        value=dict(attrs).get('href','')
        match=PDF.fullmatch(value)
        if match:
            try:
                date,time=match.groups()
                self.reports.append((datetime.strptime(f'{date} {time}','%Y-%m-%d %I_%M%p').replace(tzinfo=ET),value))
            except ValueError:
                return


def parse_report(layout):
    header=re.search(r'Injury\s+Report:\s+(\d{2}/\d{2}/\d{2}\s+\d{2}:\d{2}\s+[AP]M)',layout)
    if not header:
        raise ValueError('NBA injury report timestamp could not be verified.')
    published=datetime.strptime(' '.join(header.group(1).split()),'%m/%d/%y %I:%M %p').replace(tzinfo=ET)
    date=None
    clock_group=None
    tip=None
    matchup=None
    team=None
    fields=None
    rows=[]
    for line in layout.splitlines():
        if re.match(r"^\s*(?:Injury\s+Report:|Page\s+\d+\s+of\s+\d+\s*$)",line):
            continue
        if all(k in line for k in ('Game Date','Game Time','Matchup','Team','Player Name','Current Status','Reason')):
            fields=[line.index(k) for k in ('Game Date','Game Time','Matchup','Team','Player Name','Current Status','Reason')]
            continue
        if not fields or not line.strip() or len(line)<fields[3]:
            continue
        g,t,m,tm,n,s,r=fields
        d=line[g:t].strip()
        clock=line[t:m].strip()
        sides=line[m:tm].strip()
        club=line[tm:n].strip()
        # NBA merges the date/time cells for matchups sharing a tip.
        # A new date or invalid explicit group cannot inherit the prior time.
        if d:
            valid_date=re.fullmatch(r'\d{2}/\d{2}/\d{4}',d)
            if not valid_date:
                date=clock_group=tip=matchup=team=None
                continue
            if d!=date:
                date=d
                clock_group=tip=matchup=team=None
        if clock:
            clock_group=None
            tip=matchup=team=None
            if date and re.fullmatch(r'(?:0[1-9]|1[0-2]):[0-5]\d \(ET\)',clock):
                try:
                    clock_group=datetime.strptime(f'{date} {clock[:5]}','%m/%d/%Y %H:%M').replace(tzinfo=ET)
                except ValueError:
                    pass
        if sides:
            team=None
            matchup=sides if re.fullmatch(r'[A-Z]{2,3}@[A-Z]{2,3}',sides) else None
            tip=clock_group if matchup else None
            if not matchup:
                clock_group=None
        if club:
            team=club
        player=line[n:s].strip()
        status=line[s:r].strip()
        reason=line[r:].strip()
        if (tip and matchup and team and status in STATE and ',' in player
            and 0<len(team)<48 and 0<len(player)<70 and len(reason)<150):
            rows.append({'gameDate':tip.date().isoformat(),'wallTime':tip.strftime('%I:%M'),'matchup':matchup,'team':team,'player':player,'status':status,'reason':reason})
    return published,rows


def from_pdf(raw):
    if not raw.startswith(b'%PDF-') or len(raw)>3_000_000:
        raise ValueError('Unexpected NBA PDF response.')
    converter=shutil.which('pdftotext')
    if not converter:
        raise ValueError('Install Poppler pdftotext on the private research server.')
    try:
        # Fixed-pitch layout keeps column positions stable on pages without the header.
        return subprocess.run([converter,'-layout','-fixed','4','-','-'],input=raw,capture_output=True,check=True,timeout=8).stdout.decode('utf-8')
    except (subprocess.SubprocessError, UnicodeError):
        raise ValueError('NBA PDF text was not readable.') from None


def collect_report(db,now,transport=request,extract=from_pdf):
    previous=db.latest('nba-official','injuries')
    if previous and timedelta(0)<=now-timestamp(previous['ingestedAt'])<timedelta(minutes=10):
        return previous['data']
    html,_=transport(INDEX)
    available={(at,url) for at,url in Links(html.decode('utf-8')).reports if timedelta(0)<=now-at<=timedelta(hours=4)}
    if not available:
        raise ValueError('No recent published NBA report was found.')
    at,url=max(available)
    raw,_=transport(url)
    published,rows=parse_report(extract(raw))
    if published!=at or not rows:
        raise ValueError('Official NBA report could not be matched or parsed; no player status saved.')
    data={'publishedAt':published.isoformat(),'url':url,'rows':rows}
    db.save('nba-official','injuries',data,now)
    return data


# Exact name-to-code mapping; no fuzzy joins for player statuses.
TEAMS=dict(zip(
    ('Atlanta Hawks','Boston Celtics','Brooklyn Nets','Charlotte Hornets','Chicago Bulls','Cleveland Cavaliers','Dallas Mavericks',
     'Denver Nuggets','Detroit Pistons','Golden State Warriors','Houston Rockets','Indiana Pacers','Los Angeles Clippers','LA Clippers',
     'Los Angeles Lakers','Memphis Grizzlies','Miami Heat','Milwaukee Bucks','Minnesota Timberwolves','New Orleans Pelicans',
     'New York Knicks','Oklahoma City Thunder','Orlando Magic','Philadelphia 76ers','Phoenix Suns','Portland Trail Blazers',
     'Sacramento Kings','San Antonio Spurs','Toronto Raptors','Utah Jazz','Washington Wizards'),
    ('ATL','BOS','BKN','CHA','CHI','CLE','DAL','DEN','DET','GSW','HOU','IND','LAC','LAC','LAL','MEM','MIA','MIL','MIN','NOP',
     'NYK','OKC','ORL','PHI','PHX','POR','SAC','SAS','TOR','UTA','WAS')))


def matched_report(result,q,now):
    h,a=TEAMS.get(q['home']),TEAMS.get(q['away'])
    kickoff=timestamp(q['kickoff'])
    if not result or not h or not a or not kickoff or now>=kickoff:
        return None, []
    published=timestamp(result['publishedAt'])
    if not published or not timedelta(0)<=now-published<timedelta(minutes=60) or published>=kickoff:
        return None, []
    local=kickoff.astimezone(ET)
    matching=[]
    for row in result['rows']:
        legacy=timestamp(row.get('kickoff'))
        game_date=row.get('gameDate') or (legacy.astimezone(ET).date().isoformat() if legacy else None)
        clock=row.get('wallTime') or (legacy.astimezone(ET).strftime('%I:%M') if legacy else None)
        # The PDF uses a local 12-hour time without AM/PM. Match the local
        # date, wall time and exact ordered matchup before using the quote kickoff.
        if (row['matchup']==f'{a}@{h}' and game_date==local.date().isoformat()
                and clock==local.strftime('%I:%M') and TEAMS.get(row['team']) in (a,h)):
            matching.append(row)
    return published, matching


def report_coverage(result,q,now):
    published, rows=matched_report(result,q,now)
    teams=[name for name in (q['away'],q['home']) if any(row['status'] in STATE
           and TEAMS.get(row['team'])==TEAMS.get(name) for row in rows)]
    return {'teamsWithListedStatus': teams, 'publishedAt': published.isoformat() if rows else None,
            'scope': 'listed_players_only' if teams else 'unverified'}


def for_game(result,q,now,team=None):
    published, rows=matched_report(result,q,now)
    kickoff=timestamp(q['kickoff'])
    evidence=[]
    rows=sorted(rows,key=lambda row: ('Out','Doubtful','Questionable','Probable','Available').index(row['status'])
                if row['status'] in STATE else 5)
    for row in rows:
        if team and TEAMS.get(row['team'])!=TEAMS.get(team):
            continue
        if row['status'] in {'Out','Doubtful','Questionable','Probable'}:
            reason=f" · {row['reason']}" if row['reason'] else ''
            evidence.append({'kind':'availability','title':'Official NBA injury report','detail':f"{row['player']} ({row['team']}) · {row['status']}{reason}",
                             'url':result['url'],'team':team or row['team'],'player':row['player'],'status':row['status'],
                             'observedAt':published.isoformat(),
                             'validThrough':min(kickoff,published+timedelta(minutes=60)).isoformat()})
    return evidence[:4] if team else evidence[:12]


def current_evidence(db,row,now):
    """Replace frozen availability for display only, using the latest exact game."""
    from .nba_schedule import official_game
    tip = timestamp(row.get('kickoff'))
    if not tip or now>=tip or row.get('sample') or row.get('scheduleChanged'):
        return []
    day = tip.astimezone(ET).date().isoformat()
    schedule = db.latest('nba-official-schedule',day)
    report = db.latest('nba-official','injuries')
    for snap in (schedule,report):
        if (not snap or snap['data'].get('sample') or not timestamp(snap['ingestedAt'])
                or timestamp(snap['ingestedAt'])>now):
            return []
    game = official_game(schedule['data']['games'],row)
    if not game or game['status']!=1 or now>=timestamp(game['tip']):
        return []
    data = report['data']
    match = PDF.fullmatch(data.get('url') or '')
    published = timestamp(data.get('publishedAt'))
    if (not match or not published or published>timestamp(report['ingestedAt'])
            or published.astimezone(ET).strftime('%Y-%m-%d %I_%M%p')!=' '.join(match.groups())):
        return []
    _,rows = matched_report(data,dict(row,kickoff=game['tip']),now)
    names = {TEAMS[row[k]]:row[k] for k in ('home','away')}
    statuses = {}
    for entry in rows:
        key = (names[TEAMS[entry['team']]],entry['player'])
        status = entry['status']
        if not key[1] or status not in STATE or statuses.get(key,status)!=status:
            return []
        statuses[key] = status
    return [dict(kind='availability',team=team,player=player,status=status,
                 sourceUrl=data['url'],observedAt=data['publishedAt'],
                 detail=f'{player} ({team}) · {status}')
            for (team,player),status in statuses.items()]
