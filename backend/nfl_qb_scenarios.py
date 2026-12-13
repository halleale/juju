"""Shadow-only QB scenario evidence from point-in-time, normalized receipts.

QB game fields come from the nflreadr player-stats dictionary (GSIS player ID,
attempts, sacks suffered, passing EPA). A trusted importer must join a unique
official game ID plus actual final time and record the data-version publication
and ingestion times. Raw player-stat files are not point-in-time receipts.
"""
from collections import defaultdict
from datetime import timedelta
from math import isfinite
from urllib.parse import urlsplit

from .providers import timestamp

STATS_SCHEMA = 'https://nflreadr.nflverse.com/articles/dictionary_player_stats.html'
DEFAULT_OFFICIAL_HOSTS = frozenset({'nfl.com', 'www.nfl.com'})
MIN_GAMES = 3
MIN_DROPBACKS = 60
MAX_GAMES = 8
LOOKBACK_DAYS = 365
PRIOR_DROPBACKS = 100
PRIOR_EPA_PER_DROPBACK = 0.0
BASELINE_ROLES = frozenset({'confirmed_starter', 'verified_usual_starter'})
REPLACEMENT_ROLES = frozenset({'official_named_backup', 'confirmed_replacement_starter'})


def _time(value):
    return timestamp(value) if isinstance(value, str) else None


def _name(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _secure_source(url):
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
            return None
        return parsed.hostname
    except ValueError:
        return None


def _base(event_id, team, cutoff, status):
    return {'eventId':event_id, 'team':team, 'cutoffAt':cutoff.isoformat() if cutoff else None,
            'status':status, 'researchOnly':True, 'pointsAdjustment':None,
            'coverProbability':None, 'recommendationsEnabled':False}


def _lineup(receipts, event_id, team, kickoff, cutoff, hosts):
    buckets = defaultdict(list)
    for row in receipts:
        if (row.get('eventId') != event_id or row.get('team') != team
                or _time(row.get('kickoffAt')) != kickoff or row.get('verified') is not True
                or _secure_source(row.get('sourceUrl')) not in hosts
                or not _name(row.get('playerId')) or row.get('position') != 'QB'):
            continue
        pub, obs = _time(row.get('publishedAt')), _time(row.get('observedAt'))
        if not pub or not obs or not cutoff-timedelta(days=7) <= pub <= obs <= cutoff:
            continue
        role = row.get('role')
        if role in BASELINE_ROLES:
            side = 'baseline'
        elif role in REPLACEMENT_ROLES:
            side = 'replacement'
        else:
            continue
        buckets[side].append((obs, pub, row))
    picked = {}
    for side in ('baseline', 'replacement'):
        claims = buckets[side]
        if not claims:
            return None, 'lineup_unverified'
        if len({r['playerId'] for _, _, r in claims}) != 1:
            return None, 'lineup_ambiguous'
        # Same-ID updates can upgrade a named backup to an official replacement.
        obs, pub, r = max(claims, key=lambda item: (*item[:2], item[2]['role'], item[2]['sourceUrl']))
        if len({other['role'] for seen, _, other in claims if seen == obs}) != 1:
            return None, 'lineup_ambiguous'
        picked[side] = {'playerId':r['playerId'], 'role':r['role'], 'sourceUrl':r['sourceUrl'],
                        'publishedAt':pub.isoformat(), 'observedAt':obs.isoformat()}
    if (picked['baseline']['playerId'] == picked['replacement']['playerId']
        or ((picked['baseline']['role'] == 'confirmed_starter') !=
            (picked['replacement']['role'] == 'official_named_backup'))):
        return None, 'lineup_ambiguous'
    return picked, None


def _nonnegative_integer(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _past_games(qb_games, player_ids, target_id, cutoff):
    staged = defaultdict(set)
    for row in qb_games:
        player, game = row.get('player_id'), row.get('game_id')
        if (player not in player_ids or not _name(game) or game == target_id or row.get('position') != 'QB'
                or not _secure_source(row.get('sourceUrl'))):
            continue
        final, pub, obs = (_time(row.get(k)) for k in ('completedAt','publishedAt','observedAt'))
        if not final or not pub or not obs or not cutoff-timedelta(days=LOOKBACK_DAYS) <= final <= pub <= obs <= cutoff:
            continue
        a, s, epa = (row.get(k) for k in ('attempts','sacks_suffered','passing_epa'))
        if (not _nonnegative_integer(a) or not _nonnegative_integer(s) or not 1 <= a+s <= 100
                or not isinstance(epa, (int,float)) or isinstance(epa,bool)
                or not -20*(a+s) <= epa <= 20*(a+s) or not isfinite(epa)):
            continue
        staged[player,game].add((final,pub,obs,a+s,float(epa),row['sourceUrl']))
    result = defaultdict(list)
    for (player,game),versions in staged.items():
        latest = max(x[1] for x in versions)
        asof = [x for x in versions if x[1] == latest]
        if len({(x[0], x[3], x[4]) for x in asof}) != 1:
            continue  # Conflicting values for latest data version are not evidence.
        final,pub,obs,n,epa,url = min(asof,key=lambda x:(x[2],x[5]))
        result[player].append((final,game,pub,obs,n,epa,url))
    return result


def _estimate(rows):
    selected = sorted(rows, key=lambda x:(x[0],x[1]),reverse=True)[:MAX_GAMES]
    n = sum(r[4] for r in selected)
    info = {'games':len(selected), 'dropbacks':n}
    if len(selected) < MIN_GAMES or n < MIN_DROPBACKS:
        return info
    epa = sum(r[5] for r in selected)

    def shrink(total, volume):
        return (total + PRIOR_DROPBACKS*PRIOR_EPA_PER_DROPBACK)/(volume + PRIOR_DROPBACKS)

    sensitivity = [shrink(epa,n), *(shrink(epa-r[5], n-r[4]) for r in selected)]
    return {**info, 'shrunkEpaPerDropback':shrink(epa,n),
            'leaveOneGameOutRange':[min(sensitivity),max(sensitivity)],
            'gamesUsed':[{'gameId':g,'completedAt':f.isoformat(),'publishedAt':p.isoformat(),
                          'observedAt':o.isoformat(),'sourceUrl':source}
                         for f,g,p,o,_,_,source in selected]}


def build_qb_scenario(*, event_id, team, kickoff_at, cutoff_at, lineup_receipts, qb_games,
                      official_hosts=DEFAULT_OFFICIAL_HOSTS):
    """Compare verified same-team starter and named replacement; never infer starters.

    Each lineup receipt names eventId, team, kickoffAt, position=QB, playerId
    (normalized GSIS), role, verified=True, sourceUrl, publishedAt, observedAt.
    Use confirmed_starter + official_named_backup for a hypothetical swap;
    use verified_usual_starter + confirmed_replacement_starter for a verified change.
    Caller must validate source and identity before setting verified; allowed
    hosts are exact and default to NFL.com. An Out designation is not a role.
    qb_games are trusted enriched nflverse player-game rows; include
    completedAt, publishedAt, observedAt and sourceUrl for each version.
    """
    tip, cutoff = _time(kickoff_at), _time(cutoff_at)
    if not tip or not cutoff or cutoff >= tip or not _name(event_id) or not _name(team):
        return _base(event_id,team,cutoff,'invalid_event_or_cutoff')
    lineup, gap = _lineup(lineup_receipts,event_id,team,tip,cutoff,official_hosts)
    if gap:
        return _base(event_id,team,cutoff,gap)
    players = {x['playerId'] for x in lineup.values()}
    games = _past_games(qb_games,players,event_id,cutoff)
    for detail in lineup.values():
        detail.update(_estimate(games[detail['playerId']]))
    baseline, replacement = lineup['baseline'], lineup['replacement']
    if any('shrunkEpaPerDropback' not in p for p in lineup.values()):
        return {**_base(event_id,team,cutoff,'insufficient_qb_history'), **lineup}
    delta = replacement['shrunkEpaPerDropback']-baseline['shrunkEpaPerDropback']
    rb, re = baseline['leaveOneGameOutRange'], replacement['leaveOneGameOutRange']
    return {**_base(event_id,team,cutoff,'scenario_only'), **lineup, 'statsSchema':STATS_SCHEMA,
            'scenarioKind':'verified_change' if replacement['role']=='confirmed_replacement_starter' else 'hypothetical_swap',
            'matchupDelta':{'unit':'passing EPA per dropback', 'replacementMinusBaseline':delta,
                            'leaveOneGameOutSensitivity':[re[0]-rb[1],re[1]-rb[0]],'calibrated':False},
            'method':{'priorDropbacks':PRIOR_DROPBACKS,'priorEpaPerDropback':PRIOR_EPA_PER_DROPBACK,
                      'maxRecentGames':MAX_GAMES,'lookbackDays':LOOKBACK_DAYS},
            'limitations':['Same-opponent comparison; historical player rates are not opponent-adjusted.',
                           'Sensitivity range omits one game at a time; it is not a confidence interval.',
                           'QB and team context are correlated; there is no validated conversion to spread points.']}
