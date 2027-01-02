"""Private recent rotation estimates from matched final box scores."""
from collections import defaultdict
from .providers import timestamp
from .season_archive import completed

COLUMNS = ['game_id','game_date_time','team_display_name','team_id','team_score',
           'athlete_id','athlete_display_name','minutes','starter','did_not_play']
SEEDS = {'nba':'06827b522916fe82415f8597ff716d327478bd292249075f00db485401ede29d',
         'ncaab':'5614b956faf6d90f403fba5c4d41cad6df03bb90b959ad8365b31817e538ad39'}


def summarize(league,fixtures,players,now):
    # Use the last five team games, including zero minutes for a missed
    # appearance. Do not substitute older games for incomplete box scores.
    by_id = {r['game_id']:r for r in fixtures}
    history,boxes = defaultdict(list),defaultdict(list)
    for g in completed(fixtures,league,now):
        event = int(g['eventId'].split(':')[-1])
        for side in ('home','away'):
            history[g[side]].append((timestamp(g['kickoff']),event,by_id[event][side+'_id'],g[side+'Score']))
    for r in players:
        if r['did_not_play'] is False and type(r['minutes']) in (int,float) and r['minutes']>0:
            boxes[r['game_id'],r['team_id']].append(r)
    result = {}
    for team,games in history.items():
        recent = sorted(games,reverse=True)[:5]
        if len(recent)!=5 or len({g[2] for g in recent})!=1:
            continue
        totals,names,lineups = defaultdict(float),defaultdict(set),[]
        by_game = []
        for tip,event,team_id,score in recent:
            rows = boxes[event,team_id]
            starters = {r['athlete_id'] for r in rows if r['starter'] is True}
            if (len(starters)!=5 or len({r['athlete_id'] for r in rows})!=len(rows)
                    or not all(r['game_date_time']==tip and r['team_display_name']==team and r['team_score']==score
                               and type(r['athlete_id']) is int and r['athlete_id']>0 and r['athlete_display_name']
                               and r['minutes']<=65 for r in rows)):
                break
            minutes = sum(r['minutes'] for r in rows)
            if not (230 if league=='nba' else 190)<=minutes<=330:
                break
            if league == 'nba':
                by_game.append({r['athlete_id']: round(240*r['minutes']/minutes, 4) for r in rows})
            lineups.append(starters)
            for r in rows:
                totals[r['athlete_id']]+=r['minutes']
                names[r['athlete_id']].add(r['athlete_display_name'])
        if len(lineups)!=5:
            continue
        result[team] = dict(lastStart=recent[0][0].isoformat(),
                            starterContinuity=sum(len(a&b) for a,b in zip(lineups,lineups[1:]))/20)
        if league=='nba':
            result[team]['players'] = [dict(team=team,player=next(iter(names[k])),minutes=v/5,
                                           regulationMinutes=[box.get(k, 0) for box in by_game],
                                           startsLastFive=sum(k in lineup for lineup in lineups))
                                      for k,v in totals.items() if len(names[k])==1 and v<=240]
    return result


def minutes_gain(player, teammates, unavailable):
    """Largest observed teammate gain per 48 team minutes when this player didn't play.

    Five matched boxes, at least two appearances and two non-appearances.
    Observational only. A non-appearance says nothing about injury or roster status.
    """
    from .pregame_features import numeric
    def valid(p):
        games = p.get('regulationMinutes')
        return (isinstance(games, list) and len(games) == 5
                and all(numeric(x, 0, 50) for x in games))
    if not valid(player):
        return None
    played = [i for i, m in enumerate(player['regulationMinutes']) if m > 0]
    if len(played) not in (2, 3):
        return None
    gains = []
    for other in teammates:
        if (other['player'] == player['player'] or other['player'] in unavailable
                or not valid(other)):
            continue
        games = other['regulationMinutes']
        with_player = sum(games[i] for i in played)/len(played)
        without = sum(m for i,m in enumerate(games) if i not in played)/(5-len(played))
        gains.append(without-with_player)
    if gains:
        return round(max(0, max(gains)), 2)
    return None
