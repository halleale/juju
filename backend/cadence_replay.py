"""Read-only pregame timing study. No scheduling, provider calls or backfill."""
from collections import Counter, defaultdict
from datetime import timedelta

from .fixture_coverage import LEAGUES, LIMIT, conflicting, identity
from .odds_config import odds_credit_cost
from .pregame_features import _pairs
from .providers import quote_status, timestamp
from .validation import PROTOCOL, WINDOW

DAY = timedelta(days=1)
MINUTE = timedelta(minutes=1)
HORIZON = 7 * DAY
DELAYS = (0, 2, 5, 8)
TARGETS = (67, 70)
RETRY = 3 * MINUTE


def _history(db, league, now):
    observations = db.recent(f'agent-fixture-{league}', limit=LIMIT)
    records = db.recent(f'agent-validation-{league}', limit=LIMIT)
    first, known, rows = None, {}, []
    for item in observations:
        row = item['data']
        at, key = timestamp(item['ingestedAt']), identity(row)
        event = row.get('eventId')
        if (not key or row.get('league') != league or row.get('sample')
                or not isinstance(event, str) or not event or not at or at > now
                or timestamp(row.get('observedAt')) != at or at >= timestamp(row['kickoff'])):
            continue
        first = min(first or at, at)
        rows.append(row)
        known[key] = min(known.get(key, at), at)
    # Also check other known starts outside the study period for reschedules.
    conflicts = conflicting(rows)
    games = {k: at for k, at in known.items() if now - HORIZON < timestamp(k[-1]) <= now}
    eligible = {identity(r): r for r in rows if identity(r) in games and identity(r) not in conflicts}
    frozen = defaultdict(list)
    for item in records:
        row = item['data']
        key, at = identity(row), timestamp(item['ingestedAt'])
        if (key in eligible and row.get('eventId') == eligible[key]['eventId']
                and at and at <= now and row.get('protocol') == PROTOCOL):
            frozen[key].append(item)
    outcomes, ages, sample = Counter(), [], []
    for key, row in eligible.items():
        tip, seen = timestamp(row['kickoff']), games[key]
        sample.append((league, tip, seen))
        status, age = _audit(frozen[key], seen, tip)
        outcomes[status] += 1
        if age is not None:
            ages.append(age)
    return sample, {
        'earliestObservation': first.isoformat() if first else None,
        'historySpansWeek': bool(first and first <= now - HORIZON),
        'historyLimitReached': LIMIT in (len(observations), len(records)),
        'ambiguousMatchupsExcluded': len(games) - len(sample),
        'games': len(sample), 'lateDiscovery': sum(at > tip - WINDOW[0] for _, tip, at in sample),
        'registeredEvidence': dict(outcomes),
        'maxAgeSecondsOfBestPairAtFreeze': max(ages, default=None),
    }


def _audit(items, seen, tip):
    if not items:
        return 'missingRegistration', None
    if len(items) != 1:
        return 'duplicateRegistration', None
    row, at = items[0]['data'], timestamp(items[0]['ingestedAt'])
    if row.get('sample') or timestamp(row.get('registeredAt')) != at or at < seen:
        return 'invalidRegistration', None
    if not WINDOW[0] <= tip - at <= WINDOW[1]:
        return 'outsideWindow', None
    offers = row.get('offers') or []
    if not isinstance(offers, list) or not offers:
        return 'noSavedOffers', None
    captures = {timestamp(q.get('capturedAt')) for q in offers if isinstance(q, dict)}
    if len(captures) != 1:
        return 'invalidCapture', None
    captured = captures.pop()
    if not captured or not tip - WINDOW[1] <= captured <= at:
        return 'invalidCapture', None
    # Both sides must be from the same book, current at capture AND freeze.
    ages = []
    for home, away, _ in _pairs(offers, row, captured).values():
        if all(quote_status(q, at) == 'current' for q in (home, away)):
            ages.append(max((at - timestamp(q['providerUpdatedAt'])).total_seconds() for q in (home, away)))
    return ('currentSpreadPair', min(ages)) if ages else ('noCurrentPair', None)


def _scenario(games, target, delay, retry=False):
    """One league-wide spread pull per slot. Delay includes processing to freeze."""
    calls, misses = set(), Counter()
    for league, tip, seen in games:
        start, end = tip - WINDOW[1], tip - WINDOW[0]
        if target is None:
            # Latest whole UTC half hour whose delayed freeze is not too late.
            last = end - delay
            slot = last.replace(minute=last.minute // 30 * 30, second=0, microsecond=0)
        else:
            slot = tip - target * MINUTE
        freeze = slot + delay
        if seen > end:
            misses['lateDiscovery'] += 1
        elif target is None and freeze < start:
            misses['outsideWindow'] += 1
        elif seen > slot:
            misses['unknownAtDispatch'] += 1
        else:
            calls.add((league, slot))
            if freeze > end:
                # A delayed response can still have consumed a request.
                misses['outsideWindow'] += 1
            elif retry:
                if freeze + RETRY > end:
                    misses['retryTooLate'] += 1
                else:
                    calls.add((league, freeze + RETRY))
    daily = Counter(at.date() for _, at in calls)
    cost = odds_credit_cost('spreads')
    return {'strategy': f'target{target}' if target else 'halfHour', 'delayMinutes': delay // MINUTE, 'firstAttemptFailed': retry,
            'reachableGames': len(games) - sum(misses.values()), 'misses': dict(misses),
            'windowRequests': len(calls), 'spreadCredits': len(calls) * cost,
            'peakUtcDaySpreadCredits': max(daily.values(), default=0) * cost}


def cadence_replay(db, now):
    games, leagues = [], {}
    for league in LEAGUES:
        sample, leagues[league] = _history(db, league, now)
        games.extend(sample)
    scenarios = [_scenario(games, target, delay * MINUTE, retry)
                 for target in (None, *TARGETS) for retry in (False, True)
                 if target or not retry
                 for delay in DELAYS]
    return {'fromExclusive': (now - HORIZON).isoformat(), 'through': now.isoformat(),
            'basis': 'observed_starts_only', 'officialComplete': False,
            'games': len(games), 'leagues': leagues,
            'simulation': {'windowOnly': True, 'retryAfterMinutes': RETRY // MINUTE,
                           'creditsPerSpreadPull': odds_credit_cost('spreads'), 'scenarios': scenarios}}
