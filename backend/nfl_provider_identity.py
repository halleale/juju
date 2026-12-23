"""Audit saved NFL provider event identities against an independent manifest.

Observations are snapshot-specific, not aliases for rewriting frozen quotes.
No provider calls, forecast changes, or publication.
"""
from collections import defaultdict
from .providers import timestamp
from .pregame_scheduler import plan


def audit_identity(fixtures, quotes, observed_at):
    """Require an exact oriented matchup, scheduled kickoff and unique identity.

    An odds event cannot add a fixture. A timestamp mismatch (even seconds)
    is diagnostic only; never normalize it into an exact forecast.
    """
    observed = timestamp(observed_at)
    if not observed:
        raise ValueError('Snapshot must have a verified observation time')
    groups = plan(fixtures)
    if any(group.league != 'nfl' for group in groups):
        raise ValueError('Expected independent NFL fixtures')
    events = defaultdict(set)
    malformed = 0
    for quote in quotes:
        if not isinstance(quote, dict) or quote.get('league') != 'nfl':
            malformed += 1
            continue
        event, home, away = (quote.get(key) for key in ('eventId','home','away'))
        tip = timestamp(quote.get('kickoff'))
        if not all(isinstance(v,str) and v.strip() for v in (event,home,away)) or not tip or home == away:
            malformed += 1
            # Poison an otherwise identifiable provider event.
            if isinstance(event,str) and event.strip():
                events[event].add((None,None,None))
            continue
        events[event].add((home,away,tip))
    by_matchup = defaultdict(set)
    for event, signatures in events.items():
        for home, away, tip in signatures:
            by_matchup[home,away].add(event)
    items = []
    for group in groups:
        for stable, home, away, _ in group.fixtures:
            candidates = by_matchup[home,away]
            exact = {event for event in candidates if (home,away,group.tip) in events[event]}
            item = dict(eventId=stable, kickoff=group.tip.isoformat())
            if any(len(events[event]) != 1 for event in candidates):
                state = 'conflicting_provider_identity'
            elif len(exact) > 1:
                state = 'ambiguous_provider_identity'
            elif len(exact) == 1:
                # Refuse a second ID at a different tip too: this may be a rekey.
                if len(candidates) != 1:
                    state = 'ambiguous_provider_identity'
                elif observed >= group.tip:
                    state = 'not_pregame'
                else:
                    state = 'exact_identity'
                    item['providerEventId'] = next(iter(exact))
            elif candidates:
                state = 'kickoff_mismatch'
            elif by_matchup[away,home]:
                state = 'orientation_mismatch'
            else:
                state = 'provider_event_missing'
            item['state'] = state
            items.append(item)
    # Exact matches must also be one-to-one on the independent schedule side.
    mapped = defaultdict(list)
    for item in items:
        if item['state'] == 'exact_identity':
            mapped[item['providerEventId']].append(item)
    for duplicates in mapped.values():
        if len(duplicates)>1:
            for item in duplicates:
                item['state']='ambiguous_schedule_identity'
                item.pop('providerEventId')
    return {'observedAt':observed.isoformat(),'expectedGames':len(items),
            'malformedRows':malformed,'games':items}


def audit_snapshot_history(fixtures, snapshots):
    """Audit chronological saved snapshots without revising earlier decisions.

    Exact associations are observations, not persistent aliases. Once either
    side of an association has been observed with multiple identities, later
    exact observations in that history are quarantined rather than remapped.
    A skipped/missing snapshot cannot erase earlier evidence.
    """
    fixtures = list(fixtures)
    provider_by_game = defaultdict(set)
    game_by_provider = defaultdict(set)
    previous = None
    reports = []
    for snapshot in snapshots:
        observed = timestamp(snapshot.get('observedAt'))
        if not observed or (previous is not None and observed <= previous):
            raise ValueError('Require strictly increasing verified snapshot times')
        previous = observed
        quotes = snapshot.get('quotes')
        if not isinstance(quotes, list):
            raise ValueError('Require saved snapshot quote rows')
        report = audit_identity(fixtures, quotes, observed.isoformat())
        # Register all current exact observations before classifying any.
        # Neither missing nor contradictory rows establish a new association.
        for item in report['games']:
            if item['state'] == 'exact_identity':
                stable, provider = item['eventId'], item['providerEventId']
                provider_by_game[stable].add(provider)
                game_by_provider[provider].add(stable)
        for item in report['games']:
            if item['state'] != 'exact_identity':
                continue
            stable, provider = item['eventId'], item['providerEventId']
            # Priority is provider reuse; multiple event identities are unsafe
            # even if the current snapshot in isolation looks unambiguous.
            if len(game_by_provider[provider]) > 1:
                item['state'] = 'cross_snapshot_provider_reused'
            elif len(provider_by_game[stable]) > 1:
                item['state'] = 'cross_snapshot_provider_rekey'
            else:
                continue
            item.pop('providerEventId')
        reports.append(report)
    return reports
