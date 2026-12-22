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
