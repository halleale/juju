"""Extract only identity and scheduled tip from the official NBA game cards."""
from datetime import timedelta
from html.parser import HTMLParser
import json
import re

from .nba_injuries import ET, TEAMS
from .providers import timestamp

SOURCE='https://www.nba.com/games?date='


class GamePage(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.capturing=False
        self.payload=[]
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag=='script':
            self.capturing=dict(attrs).get('id')=='__NEXT_DATA__'

    def handle_endtag(self, tag):
        if tag=='script':
            self.capturing=False

    def handle_data(self, data):
        if self.capturing:
            self.payload.append(data)


def parse_schedule(body, day, *, finals=None):
    """The page contains other sports, advertising cards and final results; ignore them."""
    try:
        props=json.loads(''.join(GamePage(body.decode('utf-8')).payload))['props']['pageProps']
        if props['selectedDate']!=day or props.get('hasError') is not False:
            raise ValueError('NBA date was not verified.')
        rows={}
        scores={}
        names={code:name for name,code in TEAMS.items()}
        for module in props['gameCardFeed']['modules']:
            for card in module.get('cards',[]):
                g=card.get('cardData')
                if not isinstance(g,dict) or g.get('leagueId')!='00':
                    continue
                gid=g.get('gameId')
                tip=timestamp(g.get('gameTimeUtc'))
                home=g.get('homeTeam',{}).get('teamTricode')
                away=g.get('awayTeam',{}).get('teamTricode')
                state=g.get('gameStatus')
                if (not re.fullmatch(r'\d{10}',gid or '') or not tip or
                        day!=tip.astimezone(ET).date().isoformat() or
                        home not in TEAMS.values() or away not in TEAMS.values() or home==away or
                        type(state) is not int or state not in (1,2,3)):
                    continue
                projection=dict(gameId=gid,tip=tip.isoformat(),home=home,away=away,status=state)
                if gid in rows and rows[gid]!=projection:
                    raise ValueError('The NBA schedule contained conflicting game cards.')
                rows[gid]=projection
                if (finals is not None and state==3 and isinstance(g.get('gameStatusText'),str)
                        and re.fullmatch(r'Final(?:/\d*OT)?',g['gameStatusText'])):
                    hs,aws=(g[k].get('score') for k in ('homeTeam','awayTeam'))
                    if all(type(n) is int and 0<n<=250 for n in (hs,aws)) and hs!=aws:
                        if gid in scores and scores[gid]!=(hs,aws):
                            raise ValueError('Conflicting NBA scores')
                        scores[gid]=(hs,aws)
        for gid,(hs,aws) in scores.items():
            row=rows[gid]
            finals.append(dict(eventId='nba:nba:'+gid,sourceEventId=gid,kickoff=row['tip'],
                               home=names[row['home']],away=names[row['away']],homeScore=hs,awayScore=aws))
        return list(rows.values())
    except (KeyError, AttributeError, TypeError, UnicodeError):
        raise ValueError('NBA game cards were not readable.') from None


def collect_schedule(db, day, now, transport):
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',day):
        raise ValueError('Invalid NBA schedule date.')
    prior=db.latest('nba-official-schedule',day)
    if prior and timedelta(0)<=now-timestamp(prior['ingestedAt'])<=timedelta(minutes=10):
        return prior['data']['games']
    body,_=transport(SOURCE+day)
    finals=[]
    games=parse_schedule(body,day,finals=finals)
    if finals:
        from .alternate_scores import save
        save(db,'nba',day,finals,now)
    if games:
        db.save('nba-official-schedule',day,{'games':games},now)
    return games


def official_game(schedule, quote):
    """Unique same-day ordered matchup. Large clock disagreements stay unverified."""
    start=timestamp(quote.get('kickoff'))
    home,away=TEAMS.get(quote['home']),TEAMS.get(quote['away'])
    if not start or not home or not away:
        return None
    matches=[]
    for row in schedule:
        tip=timestamp(row['tip'])
        if (row['home']==home and row['away']==away and tip and
                tip.astimezone(ET).date()==start.astimezone(ET).date()):
            matches.append((row,tip))
    if len(matches)!=1:
        return None
    row,tip=matches[0]
    return row if abs(tip-start)<=timedelta(minutes=15) else None


def back_to_back(schedule, game, quote):
    """Use only verified previous-day games marked final, not inferred days off."""
    tip=timestamp(game['tip'])
    yesterday=tip.astimezone(ET).date()-timedelta(days=1)
    signals=[]
    for side in ('away','home'):
        team=game[side]
        played=[g for g in schedule if g['status']==3 and team in (g['home'],g['away'])
                and timestamp(g['tip']).astimezone(ET).date()==yesterday]
        if len(played)!=1:
            continue
        prior=played[0]
        signals.append(dict(kind='rest',team=quote[side],title='Back-to-back',
                            detail=f"{quote[side]} played the previous night and is on a back-to-back."
                            if timestamp(prior['tip']).astimezone(ET).hour>=17 else
                            f"{quote[side]} played the previous day and is on a back-to-back.",
                            sourceUrl=f"https://www.nba.com/game/{prior['gameId']}"))
    return signals
