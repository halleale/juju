"""Sport-specific matchup factors. Missing sources fail closed and never become averages."""
from datetime import timedelta

from .basketball_research import college_context, nba_rotation
from .providers import timestamp

UNAVAILABLE = 'unavailable'


def matchup_depth(row, db=None, now=None):
    league = row.get('league')
    if league == 'nfl':
        factors = _nfl(row, db)
    elif league == 'nba':
        factors = _nba(row, db, now)
    elif league == 'ncaab':
        factors = _ncaab(row, db)
    else:
        factors = [_factor('unsupported_league', UNAVAILABLE, 'No matchup recipe is defined for this league.')]
    verified = [f for f in factors if f['status'] == 'verified']
    missing = [f for f in factors if f['status'] != 'verified']
    return {
        'league': league,
        'factors': factors,
        'verifiedCount': len(verified),
        'missingCount': len(missing),
        'coverage': 'sourced' if verified and not missing else 'partial' if verified else 'market_only',
        'missingNeverHealthy': True,
        'publishPicks': False,
    }


def factor_tags(depth):
    tags = []
    for factor in depth.get('factors') or []:
        if factor['status'] == 'verified':
            tags.append(factor['id'])
        else:
            tags.append(f"missing_{factor['id']}")
    return tags


def _nfl(row, db):
    evidence = row.get('evidence') or []
    injuries = [e for e in evidence if e.get('kind') == 'availability']
    weather = [e for e in evidence if e.get('kind') == 'weather']
    rest = [e for e in evidence if e.get('kind') == 'rest']
    stats = row.get('nflMatchupStats') or {}
    factors = [
        _availability(row, injuries, 'nfl_injuries',
                      'Official NFL availability is attached.' if injuries else
                      'No verified NFL injury rows. Missing reports do not mean healthy.'),
        _weather(weather),
        _rest(row, rest, db, 'nfl'),
        _efficiency_from_stats(row, stats),
    ]
    return factors


def _nba(row, db, now):
    evidence = row.get('evidence') or []
    injuries = [e for e in evidence if e.get('kind') == 'availability']
    rest = [e for e in evidence if e.get('kind') == 'rest']
    minutes = None
    ratings = None
    if db is not None:
        minutes = db.latest('nba-minutes', row.get('eventId')) or db.latest('nba-minutes', 'nba')
        ratings = db.latest('nba-ratings', row.get('eventId')) or db.latest('nba-ratings', 'nba')
    rotation = row.get('basketballResearch') or nba_rotation(row, minutes)
    density = _schedule_density(row, db, now)
    return [
        _availability(row, injuries, 'nba_injuries',
                      'Official NBA availability is attached.' if injuries else
                      'No verified NBA injury rows. An unmatched report never declares a roster healthy.'),
        _b2b(rest),
        density,
        _rotation(rotation),
        _ratings_pair(row, ratings, 'nba_pace_net', 'pace', 'netRating',
                      'NBA pace and net rating'),
        _home_away(row, evidence),
    ]


def _ncaab(row, db):
    evidence = row.get('evidence') or []
    injuries = [e for e in evidence if e.get('kind') == 'availability']
    ratings = None
    if db is not None:
        ratings = db.latest('ncaab-ratings', row.get('eventId')) or db.latest('ncaab-ratings', 'ncaab')
    research = row.get('basketballResearch') or college_context(row, ratings)
    travel = next((e for e in evidence if e.get('kind') in {'travel', 'conference', 'rest'} and e.get('sourceUrl')), None)
    return [
        _metric_status(research.get('efficiency'), 'ncaab_efficiency',
                       'Opponent-adjusted efficiency'),
        _metric_status(research.get('pace'), 'ncaab_tempo', 'Adjusted tempo'),
        _metric_status(research.get('neutralSite'), 'ncaab_home_court', 'Home-court or neutral site'),
        _factor('ncaab_travel_spot', 'verified' if travel else UNAVAILABLE,
                travel.get('detail') if travel else
                'Conference, travel, and rest spots are unverified. The odds-feed home label is not a travel claim.',
                source=travel.get('sourceUrl') if travel else None,
                observed=travel.get('observedAt') or travel.get('checkedAt') if travel else None),
        _availability(row, injuries, 'ncaab_roster',
                      'College availability rows are attached.' if injuries else
                      'No verified college roster availability. Missing notes are not a healthy roster.'),
    ]


def _availability(row, injuries, factor_id, detail):
    covered = {e.get('team') for e in injuries}
    missing = [team for team in (row.get('away'), row.get('home')) if team not in covered]
    if injuries and not missing:
        source = next((e.get('sourceUrl') for e in injuries if e.get('sourceUrl')), None)
        observed = next((e.get('checkedAt') or e.get('observedAt') for e in injuries if e.get('checkedAt') or e.get('observedAt')), None)
        return _factor(factor_id, 'verified', detail, source=source, observed=observed,
                       extra={'listed': len(injuries), 'flagged': [
                           {'team': e.get('team'), 'player': e.get('player'), 'status': e.get('status')}
                           for e in injuries if e.get('status') in {'Out', 'Doubtful', 'Questionable'}]})
    if injuries:
        return _factor(factor_id, 'partial',
                       f"{detail} Coverage is incomplete for {', '.join(missing)}.",
                       extra={'missingTeams': missing, 'listed': len(injuries)})
    return _factor(factor_id, UNAVAILABLE, detail, extra={'missingTeams': missing})


def _weather(rows):
    if not rows:
        return _factor('nfl_weather', UNAVAILABLE,
                       'No verified outdoor kickoff forecast. Missing weather is not calm conditions.')
    row = rows[0]
    wind = row.get('windMph') or row.get('gustMph')
    detail = row.get('detail') or 'Verified kickoff weather is attached.'
    if isinstance(wind, (int, float)) and wind >= 15:
        detail += ' Wind at or above 15 mph is a totals/weather flag, not a spread adjustment.'
    return _factor('nfl_weather', 'verified', detail, source=row.get('sourceUrl'),
                   observed=row.get('observedAt') or row.get('checkedAt'),
                   extra={'windMph': row.get('windMph'), 'gustMph': row.get('gustMph')})


def _rest(row, rest, db, league):
    if rest:
        return _factor(f'{league}_rest', 'verified', rest[0].get('detail') or 'Verified rest context is attached.',
                       source=rest[0].get('sourceUrl'), observed=rest[0].get('observedAt') or rest[0].get('checkedAt'))
    schedule = db.latest('nflverse') if db is not None and league == 'nfl' else None
    if schedule:
        return _factor(f'{league}_rest', UNAVAILABLE,
                       'A schedule snapshot exists, but rest days were not verified for this matchup.')
    return _factor(f'{league}_rest', UNAVAILABLE,
                   'Rest and travel are unverified. Days off are not inferred from the kickoff clock.')


def _efficiency_from_stats(row, stats):
    teams = stats.get('teams') if isinstance(stats, dict) else None
    source = stats.get('source') or stats.get('sourceUrl') if isinstance(stats, dict) else None
    observed = stats.get('observedAt') if isinstance(stats, dict) else None
    if not isinstance(teams, dict) or not source or not observed:
        return _factor('nfl_matchup_efficiency', UNAVAILABLE,
                       'NFL matchup efficiency is unavailable. Missing stats are not league-average strength.')
    home, away = teams.get(row.get('home')), teams.get(row.get('away'))
    if not isinstance(home, dict) or not isinstance(away, dict):
        return _factor('nfl_matchup_efficiency', UNAVAILABLE,
                       'Matchup stats are missing for one or both teams.')
    return _factor('nfl_matchup_efficiency', 'verified',
                   'Opponent-adjusted NFL matchup stats are descriptive context, not a cover probability.',
                   source=source, observed=observed, extra={'home': home, 'away': away})


def _b2b(rest):
    if rest:
        return _factor('nba_back_to_back', 'verified',
                       '; '.join(e.get('detail') or 'Back-to-back' for e in rest),
                       source=rest[0].get('sourceUrl'), observed=rest[0].get('observedAt'))
    return _factor('nba_back_to_back', UNAVAILABLE,
                   'Back-to-back status is unverified. Absence of a rest note is not proof of normal rest.')


def _schedule_density(row, db, now):
    if db is None:
        return _factor('nba_schedule_density', UNAVAILABLE,
                       'Schedule density is unverified without an official NBA slate.')
    tip = timestamp(row.get('kickoff'))
    games = []
    if tip:
        for offset in range(0, 8):
            day = (tip - timedelta(days=offset)).date().isoformat()
            snap = db.latest('nba-official-schedule', day)
            if snap:
                games.extend(snap['data'].get('games') or [])
    if not games:
        return _factor('nba_schedule_density', UNAVAILABLE,
                       'No official NBA schedule window is stored. Density is not inferred.')
    return _factor('nba_schedule_density', 'verified',
                   f'{len(games)} official NBA game card(s) are stored in the surrounding week. Density is context, not a rest guarantee.',
                   extra={'gamesInWindow': len(games)})


def _rotation(rotation):
    status = (rotation or {}).get('status')
    if status in {'verified', 'no_flagged_players', 'estimated'}:
        return _factor('nba_load_management', 'verified' if status != 'unavailable' else UNAVAILABLE,
                       rotation.get('detail') or 'Rotation impact uses verified minutes only.',
                       source=rotation.get('sourceUrl'), observed=rotation.get('observedAt'),
                       extra={'rotationStatus': status})
    return _factor('nba_load_management', UNAVAILABLE,
                   (rotation or {}).get('detail') or
                   'No verified minutes snapshot. Missing minutes are not a healthy rotation.')


def _ratings_pair(row, snapshot, factor_id, pace_key, rating_key, label):
    if not snapshot:
        return _factor(factor_id, UNAVAILABLE,
                       f'{label} is unavailable. Missing ratings are not treated as league average.')
    data = snapshot.get('data') if 'data' in snapshot else snapshot
    teams = data.get('teams') if isinstance(data, dict) else None
    source = data.get('sourceUrl') if isinstance(data, dict) else None
    observed = data.get('observedAt') if isinstance(data, dict) else None
    home = (teams or {}).get(row.get('home')) if isinstance(teams, dict) else None
    away = (teams or {}).get(row.get('away')) if isinstance(teams, dict) else None
    if not (isinstance(home, dict) and isinstance(away, dict) and source and observed
            and _num(home.get(pace_key)) and _num(away.get(pace_key))
            and _num(home.get(rating_key)) and _num(away.get(rating_key))):
        return _factor(factor_id, UNAVAILABLE,
                       f'{label} is missing for one or both teams. The gap is not filled with an average.')
    return _factor(factor_id, 'verified', f'{label} is descriptive context, not a cover probability.',
                   source=source, observed=observed,
                   extra={'home': {pace_key: home[pace_key], rating_key: home[rating_key]},
                          'away': {pace_key: away[pace_key], rating_key: away[rating_key]}})


def _home_away(row, evidence):
    venue = next((e for e in evidence if e.get('kind') == 'venue' and e.get('sourceUrl')), None)
    if venue:
        return _factor('nba_home_away', 'verified', venue.get('detail') or 'Verified venue is attached.',
                       source=venue.get('sourceUrl'), observed=venue.get('observedAt') or venue.get('checkedAt'))
    splits = next((e for e in evidence if e.get('kind') == 'home_away_split' and e.get('sourceUrl')), None)
    if splits:
        return _factor('nba_home_away', 'verified', splits.get('detail') or 'Verified home/away splits are attached.',
                       source=splits.get('sourceUrl'))
    return _factor('nba_home_away', UNAVAILABLE,
                   'Home/away splits are unverified. The odds-feed home team is not a confirmed home-court edge.')


def _metric_status(metric, factor_id, label):
    metric = metric or {}
    if metric.get('status') == 'verified':
        return _factor(factor_id, 'verified', metric.get('detail') or f'{label} is verified.',
                       source=metric.get('sourceUrl'), observed=metric.get('observedAt'), extra=metric)
    return _factor(factor_id, UNAVAILABLE, metric.get('detail') or f'{label} is unverified.')


def _factor(factor_id, status, detail, source=None, observed=None, extra=None):
    row = {'id': factor_id, 'status': status, 'detail': detail}
    if source:
        row['sourceUrl'] = source
    if observed:
        row['observedAt'] = observed
    if extra:
        row['values'] = extra
    return row


def _num(value):
    return type(value) in (int, float)
