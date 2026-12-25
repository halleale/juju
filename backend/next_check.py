"""Pregame follow-up questions across NFL, NBA, and men's college basketball."""
from .providers import timestamp

KEY_NBA = {'Out', 'Doubtful', 'Questionable'}


def next_check(row):
    """Choose the first missing fact that could change how the matchup is read."""
    league = row.get('league')
    if league == 'nfl':
        return _nfl(row)
    if league == 'nba':
        return _nba(row)
    if league == 'ncaab':
        return _ncaab(row)
    return {'kind': 'unsupported_league', 'teams': [row.get('home'), row.get('away')],
            'detail': 'No follow-up recipe is defined for this league.', 'status': 'open'}


def _nfl(row):
    if row.get('nflLineupUpdates'):
        update = row['nflLineupUpdates'][0]
        return _item('verify_replacement', [update['team']],
                     'The earlier availability question is resolved. Confirm the replacement starter from an official team or game-day source.',
                     player=update.get('player'))
    evidence = row.get('evidence', [])
    statuses = [e for e in evidence if e.get('kind') == 'availability']
    for item in sorted(statuses, key=lambda e: e.get('status') != 'Out'):
        if item.get('position') == 'QB' and item.get('status') in {'Out', 'Questionable', 'Doubtful'}:
            return _item('confirm_quarterback', [item['team']],
                         'Confirm who starts and who would replace him if he sits. A game status alone does not verify the starter.',
                         player=item.get('player'))
    missing = [team for team in (row['away'], row['home']) if not any(e.get('team') == team for e in statuses)]
    if missing:
        return _item('verify_lineup', missing,
                     'Check the official game-day lineup. Missing report data does not mean the team is healthy.')
    if row.get('moves'):
        return _item('check_market_change', [row['home'], row['away']],
                     'Compare the same book with the next verified quote and check for contemporaneous news. The move does not prove a cause.')
    return _item('verify_protection', [row['home'], row['away']],
                 'Compare confirmed offensive-line availability against the pass rush. The team sack rates describe past games, not the starting five.')


def _nba(row):
    evidence = row.get('evidence', [])
    statuses = [e for e in evidence if e.get('kind') == 'availability']
    flagged = [e for e in statuses if e.get('status') in KEY_NBA]
    if flagged:
        player = flagged[0]
        return _item('estimate_rotation', [player.get('team')],
                     'Confirm official status and who absorbs the minutes if this player sits. Listed status is not a minutes estimate.',
                     player=player.get('player'))
    missing = [team for team in (row['away'], row['home']) if not any(e.get('team') == team for e in statuses)]
    if missing:
        return _item('verify_nba_availability', missing,
                     'Check the official NBA injury report. An unmatched or empty report never declares a roster healthy.')
    rest = [e for e in evidence if e.get('kind') == 'rest']
    if rest:
        return _item('confirm_rotation_on_rest', [row['home'], row['away']],
                     'A back-to-back is schedule context. Confirm whether the expected rotation actually changes.')
    return _item('confirm_nba_tip', [row['home'], row['away']],
                 'Confirm the official tip and that the saved offer still matches that contest.')


def _ncaab(row):
    research = row.get('basketballResearch') or {}
    if research.get('neutralSite', {}).get('status') != 'verified':
        return _item('verify_neutral_site', [row['home'], row['away']],
                     'Confirm whether the game is on a neutral court from an official schedule or venue source. Home designation from the odds feed is not enough.')
    if research.get('efficiency', {}).get('status') != 'verified':
        return _item('verify_adjusted_efficiency', [row['home'], row['away']],
                     'Opponent-adjusted efficiency is unavailable. Missing ratings are a coverage gap, not average strength.')
    if research.get('pace', {}).get('status') != 'verified':
        return _item('verify_pace', [row['home'], row['away']],
                     'Pace/tempo is unverified. Do not infer possessions from the spread.')
    if not row.get('collegeNote'):
        return _item('verify_college_notes', [row['home'], row['away']],
                     'No first-party matchup notes are attached. Market-only coverage is not a researched read.')
    return _item('confirm_college_tip', [row['home'], row['away']],
                 'Confirm official tip and venue before treating the saved offer as the decision quote.')


def _item(kind, teams, detail, player=None):
    item = {'kind': kind, 'teams': [t for t in teams if t], 'detail': detail, 'status': 'open'}
    if player:
        item['player'] = player
    return item


def resolve(item, evidence, now, cutoff):
    """Mark a follow-up resolved only from official evidence observed before the cutoff."""
    if not item or item.get('status') == 'resolved':
        return item
    start = timestamp(cutoff) if not hasattr(cutoff, 'tzinfo') else cutoff
    if start and now >= start:
        return {**item, 'status': 'expired', 'detail': item['detail'] + ' The pregame cutoff passed before this question was resolved.'}
    kind = item.get('kind')
    official = [e for e in evidence if e.get('kind') in {'availability', 'lineup', 'venue'}]
    if kind in {'confirm_quarterback', 'verify_replacement'} and item.get('player'):
        match = next((e for e in official if e.get('player') == item['player'] and e.get('status') in {'Out', 'Active', 'Starter'}), None)
        if match and match.get('sourceUrl'):
            return {**item, 'status': 'resolved', 'resolvedAt': now.isoformat(),
                    'resolution': match.get('detail') or match.get('status'), 'sourceUrl': match['sourceUrl']}
    if kind in {'verify_lineup', 'verify_nba_availability'}:
        covered = {e.get('team') for e in official if e.get('team')}
        if item.get('teams') and set(item['teams']) <= covered:
            source = next((e.get('sourceUrl') for e in official if e.get('sourceUrl')), None)
            return {**item, 'status': 'resolved', 'resolvedAt': now.isoformat(),
                    'resolution': 'Official availability rows now cover the previously missing teams.', 'sourceUrl': source}
    if kind == 'verify_neutral_site':
        venue = next((e for e in evidence if e.get('kind') == 'venue' and e.get('sourceUrl')), None)
        if venue:
            return {**item, 'status': 'resolved', 'resolvedAt': now.isoformat(),
                    'resolution': venue.get('detail') or 'Official venue recorded.', 'sourceUrl': venue['sourceUrl']}
    return item
