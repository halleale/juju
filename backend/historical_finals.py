"""As-of, event-deduplicated basketball training inputs from stored source receipts."""
from collections import defaultdict
from datetime import timedelta
from hashlib import sha256
import json

from .providers import timestamp

MAX_SNAPSHOTS = 2048
MAX_DECISIONS = 10000


def _identity(row):
    tip = timestamp(row.get('kickoff'))
    event, home, away = (row.get(k) for k in ('eventId', 'home', 'away'))
    if tip and all(isinstance(v, str) and v for v in (event, home, away)) and home != away:
        return event, home, away, tip.isoformat()
    return None


def as_of_finals(db, league, cutoff, days):
    """Use the latest unambiguous observed result as of cutoff per exact event.

    Explicit site facts may come from a pregame saved decision with traceable
    source/time. The provider's home label alone never proves a home venue.
    A correction only wins if its provider timestamp is strictly newer.
    """
    venues = defaultdict(set)
    for item in db.recent('agent-decision', league, MAX_DECISIONS):
        row = item['data']
        ident, stored = _identity(row), timestamp(item['ingestedAt'])
        tip = timestamp(row.get('kickoff'))
        site = (row.get('basketballResearch') or {}).get('neutralSite') or {}
        observed = timestamp(site.get('observedAt'))
        if (ident and not row.get('sample') and tip and stored and observed and observed <= stored < tip
                and stored <= cutoff and site.get('status') == 'verified'
                and site.get('site') in {'home', 'neutral'}
                and isinstance(site.get('sourceUrl'), str) and site['sourceUrl'].startswith('https://')):
            venues[ident].add(site['site'])
    # A venue can first become available after the initial game brief.
    # Only use it for later games if it was frozen before this game began.
    for item in db.recent(f'agent-validation-{league}', limit=MAX_DECISIONS):
        row = item['data']
        site = row.get('neutralSite') or {}
        ident = _identity(row)
        stored = timestamp(item['ingestedAt'])
        observed = timestamp(site.get('observedAt'))
        if (ident and row.get('league') == league and not row.get('sample')
                and stored and stored == timestamp(row.get('registeredAt'))
                and observed and observed <= stored < timestamp(row['kickoff']) and stored <= cutoff
                and site.get('status') == 'verified' and site.get('site') in {'home', 'neutral'}
                and isinstance(site.get('sourceUrl'), str) and site['sourceUrl'].startswith('https://')):
            venues[ident].add(site['site'])
    candidates = defaultdict(list)
    snapshots = db.recent('odds-finals', league, MAX_SNAPSHOTS)
    for item in snapshots:
        stored = timestamp(item['ingestedAt'])
        data = item['data']
        if not stored or stored > cutoff or data.get('sample'):
            continue
        for row in data.get('results') or []:
            if not isinstance(row, dict):
                continue
            ident = _identity(row)
            tip, updated = timestamp(row.get('kickoff')), timestamp(row.get('providerUpdatedAt'))
            if (not ident or not tip or not updated
                    or not cutoff - timedelta(days=days) <= tip < updated <= stored <= cutoff
                    or any(type(row.get(k)) is not int or not 0 <= row[k] <= 250
                           for k in ('homeScore', 'awayScore')) or row['homeScore'] == row['awayScore']):
                continue
            candidates[ident[0]].append((ident, updated, stored, item['snapshotId'], row))

    games, excluded = [], defaultdict(int)
    for event, entries in sorted(candidates.items()):
        if len({e[0] for e in entries}) != 1:
            excluded['identity_conflict'] += 1
            continue
        latest = max(e[1] for e in entries)
        current = [e for e in entries if e[1] == latest]
        if len({(e[4]['homeScore'], e[4]['awayScore']) for e in current}) != 1:
            excluded['result_conflict'] += 1
            continue
        ident, updated, stored, receipt_id, row = min(current, key=lambda e: (e[2], e[3]))
        # The stored result may carry an explicit, sourced site observation.
        explicit = {('neutral' if e[4]['neutral'] else 'home') for e in entries
                    if type(e[4].get('neutral')) is bool
                    and isinstance(e[4].get('neutralSourceUrl'), str)
                    and e[4]['neutralSourceUrl'].startswith('https://')}
        facts = venues.get(ident, set()) | explicit
        if len(facts) != 1:
            excluded['venue_missing_or_conflicting'] += 1
            continue
        games.append({**row, 'league': league, 'neutral': next(iter(facts)) == 'neutral',
                      'resultSnapshotId': receipt_id, 'resultObservedAt': stored.isoformat()})
    from .training_results import supplement
    original_count = len(games)
    supplement(db, league, cutoff, days, games, excluded)
    from .season_archive import supplement as archive_supplement
    archive_count = archive_supplement(db, league, cutoff, days, games)
    digest = sha256(json.dumps(games, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
    return games, {'historyAsOf': cutoff.isoformat(), 'historyDigest': digest,
                   'historyGames': len(games), 'scoreboardGames': len(games) - original_count - archive_count,
                   'archiveGames': archive_count, 'excluded': dict(excluded),
                   'sourceSnapshotLimitReached': len(snapshots) == MAX_SNAPSHOTS}
