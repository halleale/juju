"""NFL team evidence from completed pregame weeks. Never emits a cover forecast."""
import csv
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .providers import timestamp
from .spread_replay import number

ET=ZoneInfo('America/New_York')
SOURCE='https://github.com/nflverse/nflverse-data/releases/tag/stats_team'
SCHEDULE='https://github.com/nflverse/nfldata/blob/master/data/games.csv'
TEAMS=dict(zip(
    ('Arizona Cardinals|Atlanta Falcons|Baltimore Ravens|Buffalo Bills|Carolina Panthers|Chicago Bears|'
     'Cincinnati Bengals|Cleveland Browns|Dallas Cowboys|Denver Broncos|Detroit Lions|Green Bay Packers|'
     'Houston Texans|Indianapolis Colts|Jacksonville Jaguars|Kansas City Chiefs|Las Vegas Raiders|Los Angeles Chargers|'
     'Los Angeles Rams|Miami Dolphins|Minnesota Vikings|New England Patriots|New Orleans Saints|New York Giants|New York Jets|'
     'Philadelphia Eagles|Pittsburgh Steelers|San Francisco 49ers|Seattle Seahawks|Tampa Bay Buccaneers|'
     'Tennessee Titans|Washington Commanders').split('|'),
    'ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LV LAC LA MIA MIN NE NO NYG NYJ PHI PIT SF SEA TB TEN WAS'.split()))


def read_rows(path):
    with Path(path).open(newline='',encoding='utf-8-sig') as handle:
        return list(csv.DictReader(handle))


def kickoff(q):
    try:
        return datetime.fromisoformat(q['gameday']+'T'+q['gametime']).replace(tzinfo=ET)
    except (KeyError, ValueError, TypeError):
        return None


def eligible_history(schedule, stats, season, week, checked, *, measure=None):
    prior={}
    dup=set()
    for game in schedule:
        tip=kickoff(game)
        if (game.get('season')==season and game.get('game_type')=='REG' and
            (num:=number(game.get('week',''))) is not None and num<int(week)
            and tip and tip+timedelta(hours=24)<=checked
            and all(number(game.get(side+'_score','')) is not None for side in ('home','away'))):
            gid=game['game_id']
            if gid in prior:
                dup.add(gid)
            prior[gid]=game
    grouped=defaultdict(dict)
    for row in stats:
        gid,team=row.get('game_id'),row.get('team')
        if gid in prior and gid not in dup:
            if team in grouped[gid]:
                dup.add(gid)
            grouped[gid][team]=row
    out=[]
    for gid, sides in grouped.items():
        game=prior[gid]
        home,away=game['home_team'],game['away_team']
        if gid in dup or set(sides)!={home,away}:
            continue
        parsed=[]
        for team,other in ((home,away),(away,home)):
            r=sides[team]
            if (r.get('season')!=season or r.get('week')!=game['week'] or r.get('season_type')!='REG'
                or r.get('opponent_team')!=other):
                break
            if measure is not None:
                value = measure(r)
                if value is None:
                    break
                parsed.append((team,other,*value,0))
            else:
                epa,att,sacks=(number(r.get(key,'')) for key in ('passing_epa','attempts','sacks_suffered'))
                if None in (epa,att,sacks) or att<10 or sacks<0:
                    break
                parsed.append((team,other,epa,att+sacks,sacks))
        if len(parsed)==2:
            out.extend(parsed)
    return out


def adjusted_totals(games):
    """Fit weighted offense/defense with shrinkage; positive defense means more allowed."""
    total=sum(drops for _,_,_,drops,_ in games)
    if not total:
        return {},{},{}
    base=sum(epa for _,_,epa,_,_ in games)/total
    off,defn=defaultdict(float),defaultdict(float)
    counts,sacked,forced=defaultdict(int),defaultdict(int),defaultdict(int)
    by_off,by_def=defaultdict(list),defaultdict(list)
    for team,opp,epa,drops,sacks in games:
        counts[team]+=1
        sacked[team]+=sacks
        forced[opp]+=sacks
        by_off[team].append((opp,epa,drops))
        by_def[opp].append((team,epa,drops))
    def solve(target,groups,other):
        for team,obs in groups.items():
            target[team]=sum(epa-n*(base+other[opp]) for opp,epa,n in obs)/(200+sum(n for _,_,n in obs))
    for _ in range(18):
        solve(off,by_off,defn)
        solve(defn,by_def,off)
    return ({team:{'games':counts[team],'passOff':off[team],'passAllowed':defn[team],
                   'sackTakenRate':sacked[team]/sum(n for _,_,n in by_off[team]),
                   'sackMadeRate':forced[team]/sum(n for _,_,n in by_def[team])}
             for team in by_off},off,defn)


class MatchupStats:
    def __init__(self,schedule,stats,observed):
        self.schedule,self.stats,self.observed=schedule,stats,observed
        self.cache={}

    def for_game(self,row,checked):
        start=timestamp(row.get('kickoff'))
        if not start or not self.observed or not self.observed<=checked<start:
            return None
        home,away=TEAMS.get(row['home']),TEAMS.get(row['away'])
        if not home or not away:
            return None
        matches=[x for x in self.schedule if x.get('home_team')==home and x.get('away_team')==away
                 and x.get('game_type')=='REG' and (tip:=kickoff(x)) and abs(start-tip)<=timedelta(minutes=2)]
        if len(matches)!=1 or checked>=kickoff(matches[0]):
            return None
        season,week=matches[0]['season'],matches[0]['week']
        cache_key=(season,week,checked)
        if cache_key not in self.cache:
            self.cache[cache_key]=adjusted_totals(eligible_history(self.schedule,self.stats,season,week,checked))[0]
        stats=self.cache[cache_key]
        if not all(team in stats and stats[team]['games']>=6 for team in (home,away)):
            return None
        names={home:row['home'],away:row['away']}
        return {'week':int(week)-1,'observedAt':self.observed.isoformat(),'source':SOURCE,'scheduleSource':SCHEDULE,
                'teams':{names[team]:stats[team] for team in (away,home)},'usedInForecast':False}


STATS_CSV='https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_{season}.csv'
SCHEDULE_CSV='https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv'
MAX_STATS_AGE=timedelta(days=10)


def fetch_matchup_stats(transport, clock, day):
    """Fetch two known sources; refuse an unverifiable publication time or stale file."""
    from email.utils import parsedate_to_datetime
    from .providers import ProviderError
    season=day.year-int(day.month<3)
    schedule,_=transport(SCHEDULE_CSV)
    raw,headers=transport(STATS_CSV.format(season=season))
    h={k.lower():v for k,v in headers.items()}
    try:
        source_time=parsedate_to_datetime(h['last-modified'])
        now=clock()
        if source_time.tzinfo is None or not timedelta(0)<=now-source_time<=MAX_STATS_AGE:
            raise ValueError('invalid publication time')
        sched=list(csv.DictReader(schedule.decode('utf-8-sig').splitlines()))
        stats=list(csv.DictReader(raw.decode('utf-8-sig').splitlines()))
        if not any(r.get('season')==str(season) and r.get('gameday')==day.isoformat() for r in sched):
            raise ValueError('season and game date not covered')
        if not any(r.get('season')==str(season) and r.get('passing_epa') for r in stats):
            raise ValueError('stats schema or season unavailable')
    except (ValueError, KeyError, TypeError, UnicodeError) as exc:
        raise ProviderError('Could not verify the pregame team-stat source.') from exc
    return MatchupStats(sched,stats,source_time)
