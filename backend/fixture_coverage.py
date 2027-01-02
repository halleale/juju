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


def fixture_history(observations, league, now):
    """Group exact observations for reporting only. Never translate prices or grades."""
    fixtures = defaultdict(dict)
    by_event = defaultdict(set)
    first = None
    for item in observations:
        row = item['data']
        key, observed = identity(row), timestamp(item['ingestedAt'])
        event = row.get('eventId')
        if (not key or row.get('league') != league or row.get('sample')
                or not isinstance(event, str) or not event or not observed or observed > now
                or timestamp(row.get('observedAt')) != observed or observed >= timestamp(row['kickoff'])):
            continue
        first = min(first or observed, observed)
        by_event[event].add(key)
        existing = fixtures[key].get(event)
        if not existing or observed < timestamp(existing['observedAt']):
            fixtures[key][event] = row
    conflicts, aliases = set(), set()
    for key, events in fixtures.items():
        if any(len(by_event[event]) != 1 for event in events):
            conflicts.add(key)
            continue
        if len(events) == 1:
            continue
        # Exact ordered teams, league and UTC instant are already part of key.
        # Permit only a single known scoreboard ID and one market provider ID.
        prefixes = (f'espn:{league}:', 'nba:official:') if league == 'nba' else (f'espn:{league}:',)
        public = [e for e,r in events.items() if r.get('source') == 'public_scoreboard'
                  and e.startswith(prefixes) and e.split(':')[-1].isdigit()]
        market = [e for e,r in events.items() if r.get('source') in ('provider_schedule','saved_brief')
                  and ':' not in e]
        if len(events) == 2 and len(public) == len(market) == 1:
            aliases.add(key)
        else:
            conflicts.add(key)
    return fixtures, conflicts, aliases, first


def redundant_listings(records, league):
    """Reporting only. Pair one unpriced listing with one brief at the same UTC tip.

    Preserve all records for grading. Never use an alias to attach a quote,
    resolve duplicate provider IDs or change when a brief was first observed.
    """
    from .schedule_feed import normalize
    if league not in ('nba', 'ncaab'):
        return {}
    groups = defaultdict(list)
    counts = defaultdict(int)
    for item in records:
        row = item['data']
        key = identity(row)
        event = row.get('eventId')
        if not key or key[0] != league or not isinstance(event, str) or not event:
            continue
        counts[event] += 1
        h, a = normalize(key[1]), normalize(key[2])
        if h and a and h != a:
            groups[h, a, key[-1]].append(row)
    result = {}
    prefixes = ('espn:nba:', 'nba:official:') if league == 'nba' else ('espn:ncaab:',)
    for pair in groups.values():
        if len(pair) != 2 or any(counts[r['eventId']] != 1 for r in pair):
            continue
        public, market = sorted(pair, key=lambda r: r.get('fixtureSource') != 'public_scoreboard')
        event = public['eventId']
        if (public.get('fixtureSource') == 'public_scoreboard'
                and any(event.startswith(p) and event[len(p):].isdigit() for p in prefixes)
                and public.get('status') == 'not_evaluated'
                and public.get('reason') in ('no_saved_brief','spread_without_saved_brief',
                                             'no_matching_spread_in_scan','no_recent_spread_scan')
                and not any(public.get(k) for k in ('offers','forecast','originalDecisionKey','sample'))
                and market.get('fixtureSource') == 'saved_brief' and market.get('originalDecisionKey')
                and not market.get('sample') and ':' not in market['eventId']
                and identity(public) != identity(market)):
            result[event] = market['eventId']
    return result


def report(db, league, now, days=28):
    """Count fixtures once, excluding conflicting IDs even across interval boundaries."""
    observations = db.recent(f'agent-fixture-{league}', limit=LIMIT)
    history, conflicts, aliases, _ = fixture_history(observations, league, now)
    fixtures = {key: events for key, events in history.items()
                if now - timedelta(days=days) <= timestamp(key[-1]) <= now}
    registrations = defaultdict(set)
    records = db.recent(f'agent-validation-{league}', limit=LIMIT)
    for item in records:
        row = item['data']
        key, observed = identity(row), timestamp(item['ingestedAt'])
        if (key in fixtures and observed and observed < timestamp(key[-1]) and row.get('eventId') in fixtures[key]
                and timestamp(fixtures[key][row['eventId']]['observedAt']) <= observed):
            registrations[key].add(row['eventId'])
    # Keep the market's own discovery timestamp. Only omit a separate
    # schedule row when both observations and registrations are unambiguous.
    singles = {next(iter(events)): key for key, events in fixtures.items()
               if key not in conflicts and len(events) == 1 and len(registrations[key]) == 1}
    omitted = 0
    for public, market in redundant_listings(records, league).items():
        if public in singles and market in singles:
            del fixtures[singles[public]]
            omitted += 1
    eligible = registered = missed = late = ambiguous = 0
    sources = defaultdict(int)
    for key, events in fixtures.items():
        if key in conflicts or len(registrations[key]) > 1:
            ambiguous += 1
            continue
        row = min(events.values(), key=lambda r: timestamp(r['observedAt']))
        sources[row['source']] += 1
        if timestamp(row['observedAt']) > timestamp(key[-1]) - WINDOW_END:
            late += 1
            continue
        eligible += 1
        if registrations.get(key):
            registered += 1
        else:
            missed += 1
    return {
        'basis': 'pregame_worker_observed_not_official_complete',
        'crossSourceMatches': len(aliases.intersection(fixtures)) + omitted,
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
