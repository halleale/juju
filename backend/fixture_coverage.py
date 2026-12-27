"""Point-in-time fixture coverage independent of successful odds collection.

These are observed fixtures, not a claim that the provider covers every official
game. Only already-saved source records are read; no external requests.
"""
from collections import defaultdict
from datetime import timedelta
from hashlib import sha256
import json

from .providers import timestamp

LEAGUES = ('nfl', 'nba', 'ncaab')
LIMIT = 10000
WINDOW_END = timedelta(minutes=60)


def identity(row):
    tip = timestamp(row.get('kickoff'))
    keys = tuple(row.get(k) for k in ('league', 'home', 'away'))
    if not tip or not all(isinstance(k, str) and k for k in keys) or keys[1] == keys[2]:
        return None
    return (*keys, tip.isoformat())


def known_rows(db, league, now):
    from .agent_cycle import saved_upcoming
    from .legacy_schedule import provider_schedule, upcoming_schedule
    from .schedule_feed import observed as public_schedule

    native = [dict(r, fixtureSource='saved_brief') for r in saved_upcoming(db, league, now)
              if not r.get('sample')]
    listed = [dict(r, fixtureSource='provider_schedule')
              for r in provider_schedule(db, league, now, native_rows=native)]
    independent = [dict(r, fixtureSource='verified_archived_schedule')
                   for r in upcoming_schedule(db, league, now, native_rows=native + listed)]
    public, _ = public_schedule(db, league, now, native + listed + independent)
    public = [dict(r, fixtureSource='public_scoreboard') for r in public]
    rows = {}
    for row in native + listed + independent + public:
        key = identity(row)
        event = row.get('eventId')
        observed = timestamp(row.get('scheduleObservedAt') or row.get('savedAt'))
        if not key or not isinstance(event, str) or not event or not observed or observed > now:
            continue
        rows.setdefault((key, event), row)
    return list(rows.values())


def _key(row):
    return sha256(json.dumps([identity(row), row['eventId']], separators=(',', ':')).encode()).hexdigest()


def observe(db, rows, now):
    """Save the first real worker observation, even if no current quote exists."""
    # The caller holds the shared research-cycle lock. Batch local/remote DB
    # operations to avoid one connection per game on a large basketball slate.
    with db.connect() as conn:
        for row in rows:
            tip = timestamp(row.get('kickoff'))
            if not tip or tip <= now or row.get('sample'):
                continue
            provider = f"agent-fixture-{row['league']}"
            key = _key(row)
            if conn.execute(db._sql('SELECT 1 FROM snapshots WHERE provider=? AND target=? LIMIT 1'),
                            (provider, key)).fetchone():
                continue
            body = {
                **{k: row[k] for k in ('league', 'eventId', 'home', 'away', 'kickoff')},
                'source': row['fixtureSource'], 'observedAt': now.isoformat(),
                'sourceObservedAt': row.get('scheduleObservedAt') or row.get('savedAt'),
                'sourceDigest': row.get('scheduleSourceDigest'),
                'beforeCutoffEnd': now <= tip - WINDOW_END,
                'recommendationsEnabled': False,
            }
            conn.execute(db._sql('INSERT INTO snapshots(provider,target,at,body) VALUES(?,?,?,?)'),
                         (provider, key, now.isoformat(), json.dumps(body, allow_nan=False)))


def conflicting(rows):
    """Don't manufacture an identity join across distinct, unverified event IDs."""
    by_event, by_matchup = defaultdict(set), defaultdict(set)
    for row in rows:
        key, event = identity(row), row['eventId']
        by_event[event].add(key)
        by_matchup[key].add(event)
    return {key for key, ids in by_matchup.items()
            if len(ids) != 1 or any(len(by_event[event]) != 1 for event in ids)}


def report(db, league, now, days=28):
    """Count pregame-known fixtures that never reached a registered forecast.

    Different IDs on the same exact ordered matchup are ambiguous, not silently
    merged. Multiple times for the same provider ID are also ambiguous because
    reschedules aren't independently reconciled in this ledger.
    """
    observations = db.recent(f'agent-fixture-{league}', limit=LIMIT)
    fixtures = defaultdict(dict)
    starts = {}
    by_event = defaultdict(set)
    for item in reversed(observations):
        row = item['data']
        key, tip, observed = identity(row), timestamp(row.get('kickoff')), timestamp(item['ingestedAt'])
        if (not key or not tip or not observed or timestamp(row.get('observedAt')) != observed
                or not observed < tip or not now - timedelta(days=days) <= tip <= now
                or row.get('league') != league):
            continue
        event = row['eventId']
        fixtures[key].setdefault(event, row)
        starts[key] = tip
        by_event[event].add(key)
    registrations = defaultdict(set)
    for item in db.recent(f'agent-validation-{league}', limit=LIMIT):
        row = item['data']
        key, observed = identity(row), timestamp(item['ingestedAt'])
        if key in fixtures and observed and observed < starts[key] and row.get('eventId') in fixtures[key]:
            registrations[key].add(row['eventId'])
    eligible = registered = missed = late = ambiguous = 0
    sources = defaultdict(int)
    for key, events in fixtures.items():
        if len(events) != 1 or any(len(by_event[event]) != 1 for event in events):
            ambiguous += 1
            continue
        row = next(iter(events.values()))
        sources[row['source']] += 1
        if not row.get('beforeCutoffEnd'):
            late += 1
            continue
        eligible += 1
        if registrations.get(key):
            registered += 1
        else:
            missed += 1
    return {
        'basis': 'pregame_worker_observed_not_official_complete',
        'observedGames': len(fixtures), 'knownBeforeCutoffEnd': eligible,
        'registeredBeforeStart': registered, 'missingRegistration': missed,
        'lateDiscovery': late, 'ambiguousIdentity': ambiguous,
        'registrationRate': registered / eligible if eligible else None,
        'sources': dict(sources), 'historyLimitReached': len(observations) == LIMIT,
        'officialComplete': False,
    }


def schedule_status(db, league, now):
    """A provider listing can be fresh, even if there are zero listed games."""
    from .legacy_schedule import FRESH
    snapshot = db.latest('provider-events', league)
    at = timestamp((snapshot or {}).get('ingestedAt'))
    data = (snapshot or {}).get('data') or {}
    events = data.get('events')
    proof = (data.get('source') == 'The Odds API events'
             and data.get('providerCoverageOnly') is True and isinstance(events, list)
             and not data.get('sample'))
    state = ('unavailable' if not at or not proof else 'future_timestamp' if at > now
             else 'stale' if now - at >= FRESH else 'fresh')
    return {'state': state, 'observedAt': at.isoformat() if at else None,
            'listedUpcoming': (sum(bool((tip := timestamp(r.get('kickoff'))) and tip > now)
                                   for r in events if isinstance(r, dict)) if state == 'fresh' else None),
            'officialComplete': False, 'basis': 'provider_listing_only'}
