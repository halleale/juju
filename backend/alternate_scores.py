"""Secondary basketball finals only. Never infer venue or prices from a scoreboard."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import re

from .providers import ProviderError, timestamp
from .schedule_feed import ET, failure_reason

# Explicit NCAA school identifiers. Leave unfamiliar schools unmatched.
SCHOOLS = {
    "toledo": "Toledo Rockets",
    "michigan": "Michigan Wolverines",
    "chattanooga": "Chattanooga Mocs",
    "western-caro": "Western Carolina Catamounts",
    "new-haven": "New Haven Chargers",
    "nebraska": "Nebraska Cornhuskers",
    "boston-u": "Boston University Terriers",
    "loyola-maryland": "Loyola Maryland Greyhounds",
    "stanford": "Stanford Cardinal",
    "notre-dame": "Notre Dame Fighting Irish",
    "army": "Army Black Knights",
    "holy-cross": "Holy Cross Crusaders",
    "temple": "Temple Owls",
    "rice": "Rice Owls",
    "culver-stockton": "Culver Stockton Wildcats",
    "western-ill": "Western Illinois Leathernecks",
    "california": "California Golden Bears",
    "north-carolina": "North Carolina Tar Heels",
    "lafayette": "Lafayette Leopards",
    "navy": "Navy Midshipmen",
    "oregon": "Oregon Ducks",
    "ohio-st": "Ohio State Buckeyes",
    "seton-hall": "Seton Hall Pirates",
    "depaul": "DePaul Blue Demons",
    "american": "American University Eagles",
    "lehigh": "Lehigh Mountain Hawks",
    "tennessee-tech": "Tennessee Tech Golden Eagles",
    "wofford": "Wofford Terriers",
    "southern-california": "USC Trojans",
    "purdue": "Purdue Boilermakers",
    "st-johns-ny": "St. John's Red Storm",
    "providence": "Providence Friars",
    "northern-ill": "Northern Illinois Huskies",
    "youngstown-st": "Youngstown State Penguins",
    "furman": "Furman Paladins",
    "vmi": "VMI Keydets",
    "east-tenn-st": "East Tennessee State Buccaneers",
    "mercer": "Mercer Bears",
    "green-bay": "Green Bay Phoenix",
    "oakland": "Oakland Golden Grizzlies",
    "milwaukee": "Milwaukee Panthers",
    "detroit": "Detroit Mercy Titans",
    "iu-indy": "IU Indianapolis Jaguars",
    "northern-ky": "Northern Kentucky Norse",
    "colgate": "Colgate Raiders",
    "bucknell": "Bucknell Bison",
    "talladega": "Talladega Tornadoes",
    "alabama-st": "Alabama State Hornets",
    "robert-morris": "Robert Morris Colonials",
    "ipfw": "Purdue Fort Wayne Mastodons",
    "la-salle": "La Salle Explorers",
    "dayton": "Dayton Flyers",
    "rhode-island": "Rhode Island Rams",
    "saint-josephs": "Saint Joseph's Hawks",
    "richmond": "Richmond Spiders",
    "george-mason": "George Mason Patriots",
    "wright-st": "Wright State Raiders",
    "cleveland-st": "Cleveland State Vikings",
    "citadel": "The Citadel Bulldogs",
    "unc-greensboro": "UNC Greensboro Spartans",
    "saint-louis": "Saint Louis Billikens",
    "fordham": "Fordham Rams",
    "davidson": "Davidson Wildcats",
    "duquesne": "Duquesne Dukes",
    "thomas-ga": "Thomas Night Hawks",
    "florida-am": "Florida A&M Rattlers",
    "duke": "Duke Blue Devils",
    "georgia-tech": "Georgia Tech Yellow Jackets",
    "tulane": "Tulane Green Wave",
    "uab": "UAB Blazers",
    "covenant": "Covenant Fighting Scots",
    "samford": "Samford Bulldogs",
    "william-carey": "William Carey Crusaders",
    "alabama-am": "Alabama A&M Bulldogs",
    "louisville": "Louisville Cardinals",
    "virginia-tech": "Virginia Tech Hokies",
    "xavier": "Xavier Musketeers",
    "georgetown": "Georgetown Hoyas",
    "stetson": "Stetson Hatters",
    "ualr": "Little Rock Trojans",
    "vcu": "VCU Rams",
    "st-bonaventure": "St. Bonaventure Bonnies",
    "south-fla": "South Florida Bulls",
    "tulsa": "Tulsa Golden Hurricane",
    "george-washington": "George Washington Revolutionaries",
    "loyola-chicago": "Loyola Chicago Ramblers",
    "colorado-st": "Colorado State Rams",
    "wisconsin": "Wisconsin Badgers",
    "lincoln-mo": "Lincoln (MO) Blue Tigers",
    "umkc": "Kansas City Roos",
    "lindenwood-mo": "Lindenwood Lions",
    "siu-edwardsville": "SIU Edwardsville Cougars",
    "morehead-st": "Morehead State Eagles",
    "ut-martin": "UT Martin Skyhawks",
    "minn-morris": "Minnesota Morris Cougars",
    "north-dakota": "North Dakota Fighting Hawks",
    "east-carolina": "East Carolina Pirates",
    "memphis": "Memphis Tigers",
    "western-ore": "Western Oregon Wolves",
    "oregon-st": "Oregon State Beavers"
}


def url(league, day):
    if league == 'nba':
        return 'https://www.nba.com/games?date=' + day
    return 'https://ncaa-api.henrygd.me/scoreboard/basketball-men/d1/' + day.replace('-', '/')


def college_finals(body, day):
    games = [item['game'] for item in json.loads(body)['games']]
    ids = Counter(g['gameID'] for g in games)
    rows = []
    for game in games:
        if game.get('gameState') != 'final' or not re.fullmatch(r'FINAL(?:/\d*OT)?',game.get('finalMessage','')):
            continue
        key = game['gameID']
        if not isinstance(key,str) or not key.isdigit() or ids[key] != 1:
            raise ValueError('Invalid or duplicate contest')
        tip = datetime.fromtimestamp(int(game['startTimeEpoch']), timezone.utc)
        if tip.astimezone(ET).date().isoformat() != day or tip.astimezone(ET).strftime('%m/%d/%Y') != game['startDate']:
            raise ValueError('Wrong contest date')
        h, a = game['home'], game['away']
        home, away = (SCHOOLS.get(team['names']['seo']) for team in (h,a))
        if not home or not away or home == away:
            continue
        if not all(re.fullmatch(r'[0-9]{1,3}', str(t['score'])) for t in (h,a)):
            continue
        hs, aws = int(h['score']), int(a['score'])
        if (not 0 < min(hs,aws) <= max(hs,aws) <= 250 or hs == aws or
                h.get('winner') is not (hs > aws) or a.get('winner') is not (aws > hs)):
            continue
        rows.append(dict(eventId='ncaa:ncaab:'+key,sourceEventId=key,home=home,away=away,
                         kickoff=tip.isoformat(),homeScore=hs,awayScore=aws))
    return rows


def save(db, league, day, games, now):
    provider = 'alternate-finals-' + league
    rows = [g for g in games if timestamp(g['kickoff']) < now]
    if rows:
        data = dict(ok=True, day=day, sourceUrl=url(league,day), games=rows)
        if (db.latest(provider,day) or {}).get('data') != data:
            db.save(provider,day,data,now)
    return len(rows)


def collect_college(client):
    now = client.clock()
    local = now.astimezone(ET)
    # Cover late West Coast games after midnight Eastern.
    day = (local.date() - timedelta(days=int(local.hour < 5))).isoformat()
    provider = 'ncaa-score-check'
    last = client.store.latest(provider,day)
    if last:
        wait = 360 if last['data'].get('reason') in ('http_401','http_403','http_429') else 25
        if now - timestamp(last['ingestedAt']) < timedelta(minutes=wait):
            return dict(status='cooldown')
    try:
        body, _ = client.transport(url('ncaab',day))
        rows = college_finals(body,day)
        count = save(client.store,'ncaab',day,rows,client.clock())
        result = dict(status='observed',day=day,finals=count)
    except (ProviderError,ValueError,KeyError,TypeError,AttributeError,OverflowError,OSError) as exc:
        result = dict(status='unavailable',reason=failure_reason(exc))
    client.store.save(provider,day,result,client.clock())
    return result
