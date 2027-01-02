"""Aggregate pregame inputs only. Missing reports never imply availability."""


def observe(counts, league, factors):
    counts['packets'] += 1
    availability = factors['availability']
    players = availability.get('players') or []
    values = factors['efficiency'].get('values') or {}
    if league == 'nfl':
        counts['quarterbackFlags'] += int(any(p.get('position') == 'QB' for p in players))
        counts['quarterbackChanges'] += int(any(p.get('position') == 'QB' and p.get('priorFlag')
            and p['priorFlag'] != p.get('status') for p in players))
        counts['quarterbacksOut'] += int(any(p.get('position') == 'QB' and p.get('status') == 'Out'
                                             for p in players))
        counts['windMatchups'] += int('passingWindInteraction' in values)
    else:
        counts['paceAndEfficiency'] += int('pace' in values and 'opponentAdjustedNet' in values)
        if league == 'nba':
            absent = [p for p in players if p.get('status') == 'Out']
            counts['absences'] += int(bool(absent))
            counts['matchedAbsences'] += int(bool(absent) and availability.get('bothTeamsListed') is True
                and availability.get('minutesScope') == 'last_five_team_games'
                and all('observedAverageMinutes' in p for p in absent))
            counts['rotationComparisons'] += int(len(absent) == 1 and availability.get('bothTeamsListed') is True
                and 'teammateMinutesGain' in absent[0])
