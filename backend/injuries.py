"""Narrow reader for the NFL's public weekly game-status tables.

Match both teams and the Eastern game date. A blank/unmatched report is not
evidence of availability, and checking time is not a publication timestamp.
"""
import re
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from .providers import ProviderError, request, timestamp

SOURCE = 'https://www.nfl.com/injuries/'
EASTERN = ZoneInfo('America/New_York')
STATES = {'Out': 0, 'Doubtful': 1, 'Questionable': 2}


class Cells(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.parts = None
        self.cells = []
        self.feed(body)

    def handle_starttag(self, tag, attrs):
        if tag == 'td':
            self.parts = []

    def handle_endtag(self, tag):
        if tag == 'td' and self.parts is not None:
            self.cells.append(' '.join(''.join(self.parts).split()))
            self.parts = None

    def handle_data(self, data):
        if self.parts is not None:
            self.parts.append(data)


def parse_report(html, q, checked_at):
    kickoff = timestamp(q['kickoff']).astimezone(EASTERN)
    if checked_at >= kickoff:
        return None
    season = kickoff.year - (kickoff.month < 3)
    if not re.search(rf'>\s*{season} NFL Injury Report\s*<', html):
        return None
    targets = tuple(team.lower().replace(' ', '-') for team in (q['away'], q['home']))
    heading = rf'{kickoff:%A}, {kickoff:%B} {kickoff.day}(?:ST|ND|RD|TH)'
    found = []
    parts = re.split(r'<h2 class="d3-o-section-title">\s*([^<]+)\s*</h2>', html, flags=re.I)
    for day, segment in zip(parts[1::2], parts[2::2]):
        if not re.fullmatch(heading, day.strip(), flags=re.I):
            continue
        for section in re.findall(r'<section class="nfl-o-injury-report__unit">(.*?)</section>', segment, re.S):
            teams = re.findall(r'class="nfl-c-matchup-strip__team-fullname" href="/teams/([a-z0-9-]+)/"[^>]*>\s*([^<]+?)\s*<', section)
            if tuple(slug for slug, _ in teams) != targets:
                continue
            tables = re.findall(r'<div class="[^"]*d3-o-section-sub-title[^"]*">\s*<span>\s*([^<]+?)\s*</span>.*?<table[^>]*>(.*?)</table>', section, re.S)
            if not tables or any(nick not in {label for _, label in teams} for nick, _ in tables):
                continue
            rows = []
            for nick, table in tables:
                if not re.search(r'<th>\s*Game Status\s*</th>', table):
                    continue
                for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', table, re.S):
                    cells = Cells(tr).cells
                    if len(cells) != 5 or cells[4] not in STATES or not cells[0]:
                        continue
                    rows.append({'team': nick, 'teamName': q['away'] if nick==teams[0][1] else q['home'], 'player': cells[0], 'position': cells[1], 'status': cells[4]})
            # Prefer quarterbacks, then listed severity. Never infer starter, causality or probability.
            rows.sort(key=lambda r: (r['position'] != 'QB', STATES[r['status']], r['player']))
            # Keep the most material statuses for each club, not just one side.
            found.append({'checkedAt': checked_at.isoformat(), 'entries':
                          [row for _,nick in teams for row in [r for r in rows if r['team']==nick][:3]]})
    return found[0] if len(found) == 1 else None


class InjuryReader:
    def __init__(self, clock, transport=request):
        self.clock, self.transport = clock, transport
        self.checked_at = None
        self.html = ''

    def check(self, q):
        now = self.clock()
        if self.checked_at is None or (now - self.checked_at).total_seconds() >= 600:
            try:
                body, _ = self.transport(SOURCE)
                self.html = body.decode('utf-8')
            except (ProviderError, UnicodeError):
                self.html = ''
            self.checked_at = self.clock()
        return parse_report(self.html, q, self.checked_at)


def capture_flags(client, games, room):
    """One public weekly report per slot, shared across imminent NFL games."""
    reader = InjuryReader(client.clock, client.transport)
    matched = 0
    for game in games:
        if not room():
            break
        if not all(isinstance(game.get(key), str) and game[key] for key in ('eventId','home','away','kickoff')):
            continue
        report = reader.check(game)
        if not report:
            continue
        evidence = [dict(kind='availability', sourceUrl=SOURCE, checkedAt=report['checkedAt'],
                         team=r['teamName'], position=r['position'], player=r['player'], status=r['status'])
                    for r in report['entries']]
        data = {key:game[key] for key in ('eventId','home','away','kickoff')}
        client.store.save('nfl-pregame-flags',game['eventId'],dict(data,league='nfl',evidence=evidence),client.clock())
        matched += 1
    return matched
