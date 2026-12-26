"""Convert a saved independent NFL regular-season schedule to fixture rows; no network."""
import argparse
from datetime import timezone
import json
from pathlib import Path
import re

from .nfl_matchup_stats import SCHEDULE, TEAMS, kickoff, read_rows

_TEAM_NAMES = {code: name for name, code in TEAMS.items()}


def normalize_week(rows, season, week):
    """Reject malformed or ambiguous rows rather than silently dropping fixtures."""
    expected_prefix = f'{season}_{week:02d}'
    fixtures = {}
    for row in rows:
        if (row.get('season'), row.get('week'), row.get('game_type')) != (str(season), str(week), 'REG'):
            continue
        event, home, away = (row.get(k) for k in ('game_id', 'home_team', 'away_team'))
        if (home not in _TEAM_NAMES or away not in _TEAM_NAMES or home == away
                or event != f'{expected_prefix}_{away}_{home}'):
            raise ValueError('Unverified NFL schedule identity in requested week')
        day, time = row.get('gameday'), row.get('gametime')
        if (not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day or '')
                or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', time or '')
                or not (tip := kickoff(row))):
            raise ValueError('Unverified NFL kickoff in requested week')
        fixture = dict(league='nfl', eventId=event, home=_TEAM_NAMES[home],
                       away=_TEAM_NAMES[away], kickoff=tip.astimezone(timezone.utc).isoformat(),
                       scheduleSource=SCHEDULE)
        if event in fixtures:
            raise ValueError('Duplicate NFL schedule identity in requested week')
        fixtures[event] = fixture
    if not fixtures:
        raise ValueError('No regular-season NFL fixtures in requested week')
    return sorted(fixtures.values(), key=lambda f: (f['kickoff'], f['eventId']))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('csv', type=Path, help='Previously saved nflverse games.csv')
    p.add_argument('--season', type=int, required=True)
    p.add_argument('--week', type=int, choices=range(1, 19), required=True)
    a = p.parse_args()
    try:
        fixtures = normalize_week(read_rows(a.csv), a.season, a.week)
    except (ValueError, OSError) as error:
        p.error(str(error))
    print(json.dumps(fixtures, indent=2))


if __name__ == '__main__':
    main()
