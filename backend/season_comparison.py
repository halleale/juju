"""Owner-only, descriptive season context. Never feed this read-time view into a forecast."""
from collections import Counter
from datetime import timedelta
import re

from .pregame_features import numeric
from .providers import timestamp
from .schedule_feed import normalize
from .team_history import season_for


def _team(name):
    # Restrict these exact feed aliases to the descriptive comparison.
    key = normalize(name)
    return {'san jose st spartans': 'san jose state spartans',
            'mississippi st bulldogs': 'mississippi state bulldogs'}.get(key, key)


def index(db, league, now):
    """One saved league snapshot per slate. Never fetch new data for an individual game."""
    code = {'nba': 'nba', 'ncaab': 'mbb'}.get(league)
    if not code:
        return None
    item = db.latest(league + '-ratings', league) or {}
    data = item.get('data') or {}
    if not isinstance(data, dict) or data.get('rolling') is not True or data.get('sample'):
        return None
    stored = timestamp(item.get('ingestedAt'))
    seen, through = timestamp(data.get('observedAt')), timestamp(data.get('through'))
    rev = data.get('revision')
    if not (seen and through and stored and now-timedelta(days=7) <= through < seen <= stored <= now
            and isinstance(rev, str) and re.fullmatch('[a-f0-9]{40}', rev)):
        return None
    repo = f'sportsdataverse/hoopR-{code}-data'
    path = f'{code}/team_box/parquet/team_box_2027.parquet'
    if data.get('sourceUrl') != f'https://raw.githubusercontent.com/{repo}/{rev}/{path}':
        return None
    teams = data.get('teams')
    if not isinstance(teams, dict) or not all(isinstance(k, str) for k in teams):
        return None
    counts = Counter(_team(k) for k in teams)
    valid = {}
    for name, team in teams.items():
        key = _team(name)
        if not key or counts[key] != 1 or not isinstance(team, dict):
            continue
        last = timestamp(team.get('lastStart'))
        if (last and now-timedelta(days=21 if league == 'ncaab' else 7) <= last <= through
                and type(team.get('games')) is int and 3 <= team['games'] <= 100
                and numeric(team.get('pace'), 30, 150)
                and numeric(team.get('opponentAdjustedNet'), -100, 100)):
            valid[key] = dict(games=team['games'], through=last.isoformat(),
                              pace=round(team['pace'], 1), adjustedNet=round(team['opponentAdjustedNet'], 1))
    return dict(league=league, teams=valid, observedAt=seen.isoformat(),
                sourceUrl=f'https://github.com/{repo}/blob/{rev}/{path}')


def compare(game, ratings, now):
    if (not ratings or game.get('league') != ratings['league'] or game.get('sample')
            or game.get('scheduleOnly') or game.get('scheduleChanged')):
        return None
    tip = timestamp(game.get('kickoff'))
    if not tip or tip <= now or season_for(game['league'], tip) != 2026:
        return None
    if not all(isinstance(game.get(s), str) for s in ('away', 'home')):
        return None
    away, home = (_team(game[s]) for s in ('away', 'home'))
    teams = ratings['teams']
    if away == home or away not in teams or home not in teams:
        return None
    return dict(away=teams[away], home=teams[home], observedAt=ratings['observedAt'],
                sourceUrl=ratings['sourceUrl'])
