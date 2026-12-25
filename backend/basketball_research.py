"""NBA rotation and men's college basketball context. Missing sources fail closed."""
from math import isfinite

UNAVAILABLE_MINUTES = {
    'status': 'unavailable',
    'reason': 'minutes_source_unavailable',
    'detail': 'No verified minutes or rotation snapshot is stored. Missing minutes are not evidence of a healthy rotation.',
}
UNAVAILABLE_EFFICIENCY = {
    'status': 'unavailable',
    'reason': 'efficiency_source_unavailable',
    'detail': 'Opponent-adjusted efficiency is unavailable. Missing ratings are not treated as league-average strength.',
}
UNAVAILABLE_PACE = {
    'status': 'unavailable',
    'reason': 'pace_source_unavailable',
    'detail': 'Pace/tempo is unverified. Possessions are not inferred from the spread or the final score.',
}
UNAVAILABLE_SITE = {
    'status': 'unavailable',
    'reason': 'neutral_site_unverified',
    'detail': 'Home/neutral designation is unverified. The odds-feed home team is not treated as a confirmed home court.',
}


def nba_rotation(row, minutes_snapshot):
    """Estimate who might absorb minutes only from verified minutes plus listed statuses."""
    listed = [e for e in row.get('evidence', []) if e.get('kind') == 'availability']
    flagged = [e for e in listed if e.get('status') in {'Out', 'Doubtful', 'Questionable'}]
    if not minutes_snapshot:
        return {**UNAVAILABLE_MINUTES, 'flaggedPlayers': [_player(e) for e in flagged],
                'missingAvailabilityTeams': _missing_teams(row, listed)}
    data = minutes_snapshot.get('data') if 'data' in minutes_snapshot else minutes_snapshot
    players = data.get('players') if isinstance(data, dict) else None
    source = data.get('sourceUrl') if isinstance(data, dict) else None
    observed = data.get('observedAt') if isinstance(data, dict) else None
    if not isinstance(players, list) or not source or not observed:
        return {**UNAVAILABLE_MINUTES, 'reason': 'minutes_snapshot_unverified',
                'detail': 'A minutes snapshot was present but lacked players, source, or observation time.',
                'flaggedPlayers': [_player(e) for e in flagged]}
    by_team = {}
    for player in players:
        if not _valid_minutes_row(player):
            continue
        by_team.setdefault(player['team'], []).append(player)
    impacts = []
    for item in flagged:
        team_rows = by_team.get(item.get('team'), [])
        match = next((p for p in team_rows if p['player'] == item.get('player')), None)
        if not match:
            impacts.append({**_player(item), 'status': 'unmatched',
                            'detail': 'Listed status has no verified minutes row. No rotation impact is estimated.'})
            continue
        remaining = sorted((p for p in team_rows if p['player'] != match['player']),
                           key=lambda p: -p['minutes'])[:5]
        impacts.append({
            **_player(item), 'status': 'estimated', 'minutes': match['minutes'],
            'candidates': [{'player': p['player'], 'minutes': p['minutes']} for p in remaining],
            'detail': (f"{match['player']} averaged {match['minutes']:.1f} verified minutes. "
                       'Replacement candidates are descriptive only and are not a spread adjustment.'),
            'sourceUrl': source, 'observedAt': observed,
        })
    return {'status': 'verified' if impacts else 'no_flagged_players', 'sourceUrl': source,
            'observedAt': observed, 'impacts': impacts,
            'missingAvailabilityTeams': _missing_teams(row, listed),
            'publishPicks': False}


def college_context(row, ratings_snapshot, venue_entries=None):
    """Join opponent-adjusted efficiency, pace, and neutral-site only from verified sources."""
    venue = _venue(row, venue_entries or row.get('evidence') or [])
    ratings = _ratings(row, ratings_snapshot)
    return {
        'efficiency': ratings['efficiency'],
        'pace': ratings['pace'],
        'neutralSite': venue,
        'publishPicks': False,
    }


def _ratings(row, snapshot):
    if not snapshot:
        return {'efficiency': dict(UNAVAILABLE_EFFICIENCY), 'pace': dict(UNAVAILABLE_PACE)}
    data = snapshot.get('data') if 'data' in snapshot else snapshot
    teams = data.get('teams') if isinstance(data, dict) else None
    source = data.get('sourceUrl') if isinstance(data, dict) else None
    observed = data.get('observedAt') if isinstance(data, dict) else None
    if not isinstance(teams, dict) or not source or not observed:
        gap = {'status': 'unavailable', 'reason': 'ratings_snapshot_unverified',
               'detail': 'A ratings snapshot lacked teams, source, or observation time.'}
        return {'efficiency': {**UNAVAILABLE_EFFICIENCY, **gap}, 'pace': {**UNAVAILABLE_PACE, **gap}}
    home, away = teams.get(row['home']), teams.get(row['away'])
    efficiency = _pair_metric(home, away, 'adjEm', source, observed, UNAVAILABLE_EFFICIENCY,
                              'Opponent-adjusted efficiency')
    pace = _pair_metric(home, away, 'pace', source, observed, UNAVAILABLE_PACE, 'Pace')
    return {'efficiency': efficiency, 'pace': pace}


def _pair_metric(home, away, key, source, observed, unavailable, label):
    if not (_metric(home, key) and _metric(away, key)):
        return {**unavailable, 'reason': f'{key}_missing_for_team',
                'detail': f'{label} is missing for one or both teams. The gap is not filled with a league average.'}
    return {'status': 'verified', 'home': home[key], 'away': away[key],
            'sourceUrl': source, 'observedAt': observed,
            'detail': f'{label} is descriptive context, not a cover probability.'}


def _venue(row, evidence):
    verified = next((e for e in evidence if e.get('kind') == 'venue' and e.get('sourceUrl')
                     and e.get('site') in {'home', 'away', 'neutral'}), None)
    if verified:
        return {'status': 'verified', 'site': verified['site'], 'venue': verified.get('venue'),
                'sourceUrl': verified['sourceUrl'], 'observedAt': verified.get('observedAt') or verified.get('checkedAt'),
                'detail': 'Venue comes from a verified source record, not the odds-feed home label.'}
    if type(row.get('neutral')) is bool and row.get('neutralSourceUrl'):
        return {'status': 'verified', 'site': 'neutral' if row['neutral'] else 'home',
                'sourceUrl': row['neutralSourceUrl'], 'detail': 'Neutral-site flag was stored with its source.'}
    return dict(UNAVAILABLE_SITE)


def _valid_minutes_row(player):
    return (isinstance(player, dict) and isinstance(player.get('team'), str) and isinstance(player.get('player'), str)
            and type(player.get('minutes')) in (int, float) and isfinite(player['minutes']) and 0 <= player['minutes'] <= 48)


def _metric(team, key):
    return isinstance(team, dict) and type(team.get(key)) in (int, float) and isfinite(team[key])


def _player(entry):
    return {k: entry.get(k) for k in ('team', 'player', 'status', 'sourceUrl') if entry.get(k)}


def _missing_teams(row, listed):
    covered = {e.get('team') for e in listed}
    return [team for team in (row.get('away'), row.get('home')) if team not in covered]
