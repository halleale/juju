"""NBA and men's college rolling margin baselines for private research only."""
from collections import Counter, defaultdict
from datetime import timedelta
from math import erf, sqrt

from .providers import timestamp

# Initial research settings, not calibrated or meant for public picks.
CONFIG={'nba':(90,8,3,2.0,13.),'ncaab':(120,12,3,3.0,14.)}


def basketball_forecast(league, home, away, cutoff, home_line, finals, *, neutral):
    """Use only scores whose final observation predates the fixed cutoff.

    Callers must supply an explicitly verified home/neutral flag. No null-as-home
    fallback, spread-derived team features, player adjustments, or current ratings.
    """
    if league not in CONFIG or type(neutral) is not bool or not cutoff or cutoff.tzinfo is None:
        return None
    if not home or not away or home==away or type(home_line) not in (int,float) or not -60<=home_line<=60 or home_line%.5:
        return None
    days,prior,minimum,home_adv,sigma_floor=CONFIG[league]
    from .schedule_feed import normalize
    home, away = normalize(home), normalize(away)
    if home == away:
        return None
    eligible=[]
    for game in finals:
        start,final=timestamp(game.get('kickoff')),timestamp(game.get('providerUpdatedAt') or game.get('resultObservedAt'))
        h,a=game.get('home'),game.get('away')
        score=(game.get('homeScore'),game.get('awayScore'))
        key=game.get('eventId')
        if (game.get('league')!=league or not isinstance(key,str) or not key or not h or not a or h==a
            or type(game.get('neutral')) is not bool or not start or not final
            or not cutoff-timedelta(days=days)<=start<final<cutoff
            or any(type(v) is not int or not 0<=v<=250 for v in score)):
            continue
        adj=0. if game['neutral'] else home_adv
        eligible.append((key,normalize(h),normalize(a),score[0]-score[1]-adj))
    counts=Counter(g[0] for g in eligible)
    games=[g for g in eligible if counts[g[0]]==1]
    observations=defaultdict(list)
    for _,h,a,diff in games:
        observations[h].append((a,diff))
        observations[a].append((h,-diff))
    if len(games)<20 or min(len(observations[home]),len(observations[away]))<minimum:
        return None
    ratings={t:0. for t in observations}
    for _ in range(30):
        ratings={t:sum(ratings[opp]+diff for opp,diff in g)/(len(g)+prior) for t,g in observations.items()}
    team_margin=ratings[home]-ratings[away]+(0. if neutral else home_adv)
    anchor=-home_line
    # Structural starting point for shadow tests, not a fitted blend.
    delta=max(-3.,min(3.,.25*(team_margin-anchor)))
    def distribution(mean):
        def norm(x):
            return .5*(1+erf((x-mean)/(sigma_floor*sqrt(2))))
        target=-home_line
        lo=norm(target-.5 if home_line%1==0 else target)
        is_integer=home_line%1==0
        hi=norm(target+.5) if is_integer else lo
        return {'cover':1-hi,'push':hi-lo,'loss':lo}
    return {'model':distribution(anchor+delta),'market':distribution(anchor),
            'teamOnly':distribution(team_margin),'marginAdjustments':{'adjusted_team_margin':delta},
            'historyGames':len(games),'teamHistory':[len(observations[home]),len(observations[away])],
            'publishPicks':False}
