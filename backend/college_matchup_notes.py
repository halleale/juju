"""Bounded first-party college research: discover notes, verify, then write."""
from datetime import datetime, timedelta
from html.parser import HTMLParser
import re
import shutil
import subprocess
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .providers import ProviderError, request, timestamp

INDEX='https://goheels.com/sports/2026/10/6/media-central-basketball-2026-27'
AWAY='North Carolina Tar Heels'
HOME='Georgetown Hoyas'
ET=ZoneInfo('America/New_York')


class DocumentLinks(HTMLParser):
    def __init__(self, raw):
        super().__init__()
        self.links=set()
        self.feed(raw.decode('utf-8'))

    def handle_starttag(self, tag, attrs):
        if tag!='a':
            return
        url=dict(attrs).get('href','')
        match=re.fullmatch(r'(?:https://goheels\.com)?(/documents/\d{4}/\d{1,2}/\d{1,2}/\d+opp-atGeorgetown\.pdf)',url,re.I)
        if match:
            self.links.add('https://goheels.com'+match.group(1))


def discover_notes(index, game_day):
    """Require exactly one intended opponent PDF dated in the pregame window."""
    matches=set()
    for url in DocumentLinks(index).links:
        year,month,day=urlsplit(url).path.split('/')[2:5]
        try:
            source_day=datetime(int(year),int(month),int(day)).date()
        except ValueError:
            continue
        if timedelta(0)<=game_day-source_day<=timedelta(days=3):
            matches.add(url.replace('/documents/','/documents/download/',1))
    return next(iter(matches)) if len(matches)==1 else None


def parse_first_page(layout, game_day=None):
    normalized=' '.join(layout.upper().split())
    game_day=game_day or datetime(2026,12,12).date()
    if (f'{game_day:%B} {game_day.day}, {game_day.year} (NOON ET)'.upper() not in normalized or
        'CAPITAL ONE ARENA (WASHINGTON, D.C.)' not in normalized or
        not re.search(r'GEORGETOWN\s*\(\d+-\d+\)\s+(?:VS\.?\s+)?NORTH CAROLINA\s*\(\d+-\d+\)',normalized)):
        raise ValueError('Official note identity was not verified.')
    metrics={}
    for label, pattern in [('fg','FG%'),('defense',r'OPP\s+FG%'),('threes',r'3PT%')]:
        values=re.findall(r'(\d{2}\.\d)\s+'+pattern+r'\s+(\d{2}\.\d)(?:\s|$)',layout)
        if len(values)!=1 or any(not 0<float(n)<100 for n in values[0]):
            raise ValueError('Official note numbers could not be verified.')
        metrics[label]=values[0]
    return metrics


def first_page(raw):
    converter=shutil.which('pdftotext')
    if not converter or not raw.startswith(b'%PDF-') or len(raw)>12_000_000:
        raise ValueError('Official PDF was not readable.')
    try:
        return subprocess.run([converter,'-f','1','-l','1','-layout','-','-'],input=raw,
                              capture_output=True,check=True,timeout=8).stdout.decode('utf-8')
    except (subprocess.SubprocessError,UnicodeError):
        raise ValueError('Official PDF was not readable.') from None


class OfficialNotes:
    """One supported notes format. At most one source lookup per worker cycle."""
    def __init__(self, clock, transport=request, extract=first_page):
        self.clock,self.transport,self.extract=clock,transport,extract
        self.attempted=False
        self.status='not_applicable'

    def for_game(self,row):
        quoted=timestamp(row.get('kickoff'))
        if (self.attempted or (row.get('away'),row.get('home'))!=(AWAY,HOME) or not quoted):
            return None
        local=quoted.astimezone(ET)
        tip=local.replace(hour=12,minute=0,second=0,microsecond=0)
        if abs(quoted-tip)>timedelta(minutes=2) or self.clock()>=tip:
            return None
        self.attempted=True
        try:
            raw,_=self.transport(INDEX)
            source=discover_notes(raw,local.date())
            if not source:
                self.status='source_not_verified'
                return None
            pdf,_=self.transport(source)
            m=parse_first_page(self.extract(pdf),local.date())
        except (ProviderError,ValueError,OSError):
            self.status='source_not_verified'
            return None
        checked=self.clock()
        if checked>=tip:
            self.status='tip_passed'
            return None
        self.status='verified'
        gf,uf=m['fg']; gd,ud=m['defense']; gt,ut=m['threes']
        return {'researchCutoff':tip.isoformat(),'collegeSourceCheckedAt':checked.isoformat(),
                'collegeDiscovery':INDEX,'collegeNote':[
            {'title':'Georgetown’s case: make shots at home',
             'text':f"The Hoyas entered shooting {gf}% overall and {gt}% from three, compared with UNC’s {uf}% and {ut}%. If Georgetown can keep generating clean looks, that’s the offensive case for the Hoyas.",
             'sources':[source+'#page=1']},
            {'title':'UNC’s countercase: take away those looks',
             'text':f"UNC had held opponents to {ud}% shooting, compared with {gd}% for Georgetown. The matchup question is whether UNC can keep Georgetown below its usual shooting level. These season-to-date rates aren’t adjusted for schedule strength or shot quality and don’t tell us which side covers the saved line.",
             'sources':[source+'#page=1']}]}


def official_brief(report, now, transport=request):
    """Preview compatibility path using exactly the same reader as the worker."""
    worker=OfficialNotes(lambda:now,transport)
    for row in report['leagues']['ncaab']['decisions']:
        note=worker.for_game(row)
        if note:
            row.update(note)
            return True
    return False
