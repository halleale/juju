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


def pdf_page(raw, page=1):
    converter=shutil.which('pdftotext')
    if not converter or not raw.startswith(b'%PDF-') or len(raw)>12_000_000:
        raise ValueError('Official PDF was not readable.')
    try:
        return subprocess.run([converter,'-f',str(page),'-l',str(page),'-layout','-','-'],input=raw,
                              capture_output=True,check=True,timeout=8).stdout.decode('utf-8')
    except (subprocess.SubprocessError,UnicodeError):
        raise ValueError('Official PDF was not readable.') from None


def first_page(raw):
    return pdf_page(raw)


UK_INDEX='https://ukathletics.com/2026-27-mens-basketball-game-notes/'
UK_PAIR=('Louisville Cardinals','Kentucky Wildcats')
UK_PDF_NAMES={'Kentucky Notes','Louisville Notes'}


class NotesTable(HTMLParser):
    def __init__(self, raw):
        super().__init__()
        self.rows=[]
        self.row=self.cells=self.href=None
        self.feed(raw.decode('utf-8'))

    def handle_starttag(self, tag, attrs):
        if tag=='tr':
            self.row=[]
        elif tag=='td' and self.row is not None:
            self.cells=[]
            self.href=[]
        elif tag=='a' and self.cells is not None:
            self.href.append(dict(attrs).get('href',''))

    def handle_data(self, data):
        if self.cells is not None:
            self.cells.append(data)

    def handle_endtag(self, tag):
        if tag=='td' and self.cells is not None:
            self.row.append((' '.join(' '.join(self.cells).split()),self.href))
            self.cells=self.href=None
        elif tag=='tr' and self.row is not None:
            self.rows.append(self.row)
            self.row=None


def discover_uk_notes(raw, day):
    season=day.year if day.month>=7 else day.year-1
    if season!=2026:
        return None
    date_text=f'{day:%b}. {day.day}'
    matches=[row for row in NotesTable(raw).rows if len(row)==4 and
             (row[0][0],row[1][0])==(date_text,'Louisville') and
             {cell[0] for cell in row[2:]}==UK_PDF_NAMES]
    if len(matches)!=1:
        return None
    prefix=fr'https://storage\.googleapis\.com/ukathletics-com/{day:%Y/%m}/'
    urls={}
    for label, links in matches[0][2:]:
        if len(links)!=1 or not re.fullmatch(prefix+r'[a-z0-9_-]+\.pdf',links[0],re.I):
            return None
        urls[label]=links[0]
    return urls if len(set(urls.values()))==2 else None


def verify_uk_cover(text, day, team):
    month=day.strftime('%b').upper()
    match=(r'KENTUCKY \(\d+-\d+\) VS (?:#\d+/\d+ )?LOUISVILLE \(\d+-\d+\)' if team=='Kentucky' else
           r'LOUISVILLE \(\d+-\d+,.*?\) AT (?:RV/RV )?KENTUCKY \(\d+-\d+,.*?\)')
    cover=' '.join(text.upper().split())
    # Louisville's title and kickoff are on different lines/columns.
    if team=='Louisville':
        cover=' '.join(' '.join(line[:58].upper().split()) for line in text.splitlines())
        # Empty physical lines do not change the match.
        cover=' '.join(cover.split())
    date=rf'{month}\. {day.day}\b\s*[|•]\s*4 P\.M\. ET'
    if not (re.search(match,cover) and re.search(date,cover) and 'RUPP ARENA' in cover):
        raise ValueError('Official Kentucky note identity was not verified.')


def uk_box_scores(text, day, team):
    if not (re.search(rf"^\s*2026-27 {team} Men.s Basketball\s*$",text,re.M) and
            re.search(r'^\s*All games\s*$',text,re.M)):
        raise ValueError('Wrong official team-stat page.')
    dates=re.findall(r'(?<!\d)(\d{2}/\d{2}/\d{4})(?!\d)',text)
    if not dates or any(datetime.strptime(d,'%m/%d/%Y').date()>=day for d in dates):
        raise ValueError('Official team-stat page was not pregame.')
    values=[]
    for label in ('Field goal pct','3-point FG pct'):
        hits=re.findall(rf'^\s*{label}\s+(\.\d{{3}})\s+(\.\d{{3}})\s',text,re.M)
        if len(hits)!=1 or any(not 0<float(v)<1 for v in hits[0]):
            raise ValueError('Official team-stat page was ambiguous.')
        values.extend(f'{float(v)*100:.1f}' for v in hits[0])
    attempts=[]
    for label in ('Field goals-att','3 point fg-att'):
        hits=re.findall(rf'^\s*{label}\s+\d+-(\d+)\s+\d+-(\d+)\s',text,re.M)
        if len(hits)!=1:
            raise ValueError('Official shot attempts were not verified.')
        attempts.append(tuple(map(int,hits[0])))
    if any(not 0<three<=all_shots for all_shots,three in zip(*attempts)):
        raise ValueError('Official shot attempts were inconsistent.')
    share=[f'{100*three/all_shots:.0f}' for all_shots,three in zip(*attempts)]
    return (*values,*share)


def uk_context(day, transport, extract):
    raw,_=transport(UK_INDEX)
    selected=discover_uk_notes(raw,day)
    if not selected:
        raise ValueError('Official Kentucky note row could not be verified.')
    metrics,sources={},{}
    for team, page in [('Kentucky',42),('Louisville',38)]:
        src=selected[team+' Notes']
        pdf,_=transport(src)
        verify_uk_cover(extract(pdf,1),day,team)
        metrics[team]=uk_box_scores(extract(pdf,page),day,team)
        sources[team]=f'{src}#page={page}'
    k,l=metrics['Kentucky'],metrics['Louisville']
    evidence=list(sources.values())
    return [
        {'title':'Kentucky’s case: limit Louisville’s shooting',
         'text':f"Louisville came in making {l[0]}% of its shots, but Kentucky had held opponents to {k[1]}%. If Kentucky can sustain that defense against Louisville, it can take away one of the Cardinals’ strengths.",
         'sources':evidence},
        {'title':'Louisville’s countercase: attack from three',
         'text':f"Kentucky’s opponents took {k[5]}% of their shots from three, and Louisville already takes {l[4]}% of its shots there. Louisville’s path is to get clean looks from the perimeter, though it only made {l[2]}% of those shots coming in. These are unadjusted season-to-date rates, not a forecast for the saved spread.",
         'sources':evidence}]



class OfficialNotes:
    """Two registered formats. At most one lookup per format per cycle."""
    def __init__(self, clock, transport=request, extract=first_page, extract_page=pdf_page):
        self.clock,self.transport,self.extract=clock,transport,extract
        self.extract_page=extract_page
        self.attempted=set()
        self.status='not_applicable'

    def for_game(self,row):
        quoted=timestamp(row.get('kickoff'))
        pair=row.get('away'),row.get('home')
        if pair in self.attempted or pair not in {(AWAY,HOME),UK_PAIR} or not quoted:
            return None
        local=quoted.astimezone(ET)
        tip=local.replace(hour=16 if pair==UK_PAIR else 12,minute=0,second=0,microsecond=0)
        if abs(quoted-tip)>timedelta(minutes=2) or self.clock()>=tip:
            return None
        self.attempted.add(pair)
        if pair==UK_PAIR:
            try:
                note=uk_context(local.date(),self.transport,self.extract_page)
            except (ProviderError,ValueError,OSError):
                self.status='source_not_verified'
                return None
            checked=self.clock()
            if checked>=tip:
                self.status='tip_passed'
                return None
            self.status='verified'
            return {'researchCutoff':tip.isoformat(),'collegeSourceCheckedAt':checked.isoformat(),
                    'collegeDiscovery':UK_INDEX,'collegeNote':note}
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
