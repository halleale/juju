"""Pregame team counts from a secondary conference-report index. No roster inference."""
from datetime import datetime, timedelta
from html import unescape
import re
from zoneinfo import ZoneInfo

from .providers import timestamp
from .schedule_feed import normalize, same_fixture

SOURCE = 'https://tipoffstatus.com/'
PROVIDER = 'college-game-day'
PT = ZoneInfo('America/Los_Angeles')
LABELS = {'out':('Out','Out'),'questionable':('Quest.','Questionable'),
          'probable':('Prob.','Probable'),'doubtful':('Doubt.','Doubtful'),
          'gtd':('GTD','Game Time Decision')}


def counts(html):
    if html=='<span class="pill s-available">none listed</span>':
        return {'Out':0}
    result = {}
    while html.strip():
        match = re.match(r'<span class="pill s-([a-z]+)">([1-9]\d?) ([^<]+)</span>',html.strip())
        if not match or match[1] not in LABELS:
            return None
        label,key = LABELS[match[1]]
        if key in result or label!=match[3] or int(match[2])>25:
            return None
        result[key] = int(match[2])
        html = html.strip()[match.end():]
    return result or None


def parse(body,now):
    text = body.decode('utf-8')
    stamp, = re.findall(r'Last updated <time datetime="([^"]+)"',text)
    seen = timestamp(stamp)
    if not seen or not timedelta(0)<=now-seen<=timedelta(minutes=45):
        raise ValueError('stale index')
    games = []
    for card in text.split('<a class="card game" href="')[1:]:
        path,_,details = card.partition('">')
        details = details.partition('</a>')[0]
        day = re.fullmatch(r'/games/(\d{4}-\d\d-\d\d)-[a-z0-9-]+/',path)
        meta = re.search(r' · (\w{3} \w{3} \d{1,2}) · (\d{1,2}:\d\d [AP]M) PT</span><span class="stage">Game Day · (\w{3}) (\d{1,2}:\d\d [AP]M) PT</span>',details)
        teams = re.findall(r'<div class="team-line"><span class="nm">([^<]+)</span><span class="counts">(.*?)</span></div>',details)
        if not day or not meta or len(teams)!=2 or not teams[1][0].startswith('@ '):
            continue
        def local(clock):
            return datetime.strptime(day[1]+' '+clock,'%Y-%m-%d %I:%M %p').replace(tzinfo=PT)
        tip,posted = local(meta[2]),local(meta[4])
        if (meta[1]!=tip.strftime('%a %b %-d') or meta[3]!=tip.strftime('%a')
                or not posted<=seen<=now<tip or tip-posted>timedelta(hours=12)):
            continue
        away,home = teams
        values = dict(away=counts(away[1]),home=counts(home[1]))
        if all(values.values()):
            games.append(dict(away=unescape(away[0]),home=unescape(home[0][2:]),kickoff=tip.isoformat(),
                              publishedAt=posted.isoformat(),sourceUrl=SOURCE.rstrip('/')+path,counts=values))
    return dict(observedAt=seen.isoformat(),games=games,sourceUrl=SOURCE)


def collect(client):
    body,_ = client.transport(SOURCE)
    at = client.clock()
    data = parse(body,at)
    client.store.save(PROVIDER,'ncaab',data,at)
    return dict(status='observed',games=len(data['games']))


def availability(reader,row,cutoff):
    from .pregame_features import missing,ref
    receipts = reader.asof(PROVIDER,'ncaab',cutoff,4)
    if not receipts:
        return missing('college_report_missing')
    latest = receipts[0]
    data = latest['data']
    seen = timestamp(data['observedAt'])
    if (data['sourceUrl']!=SOURCE or not seen
            or not cutoff-timedelta(minutes=75)<=seen<=timestamp(latest['ingestedAt'])):
        return missing('college_report_stale')
    ratings = reader._ratings(row,cutoff)
    fixtures = [v for v in ratings['data']['venues'] if same_fixture(v,row)] if ratings else []
    if len(fixtures)!=1:
        return missing('college_fixture_unverified')
    v = fixtures[0]
    sides = ('home','away')
    schools = {k:v.get(k+'School') for k in sides}
    if not all(schools.values()) or normalize(schools['home'])==normalize(schools['away']):
        return missing('college_school_unverified')
    games = [g for g in data['games'] if same_fixture(g,dict(schools,kickoff=v['kickoff']))
             and same_fixture(g,dict(schools,kickoff=row['kickoff']))]
    if len(games)!=1:
        return missing('college_game_day_counts_unverified')
    g = games[0]
    if (not g['sourceUrl'].startswith(SOURCE+'games/') or not timestamp(g['publishedAt'])<=seen
            or cutoff>=min(timestamp(x['kickoff']) for x in (g,row,v))):
        return missing('college_report_unverified')
    return dict(status='partial',scope='secondary_game_day_counts_only',counts=g['counts'],
                bothTeamsListed=True,fullRosterVerified=False,unlistedPlayerStatus='unknown',
                sourceUrl=g['sourceUrl'],publishedAt=g['publishedAt'],
                receipts=[ref(latest,data['observedAt']),ref(ratings,ratings['data']['observedAt'])])
