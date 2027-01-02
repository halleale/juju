"""Read-only pregame timing study. No scheduling, provider calls or backfill."""
from collections import Counter, defaultdict
from datetime import timedelta

from .fixture_coverage import LEAGUES, LIMIT, fixture_history, identity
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
    history, conflicts, aliases, first = fixture_history(observations, league, now)
    games = {k: events for k, events in history.items() if now - HORIZON < timestamp(k[-1]) <= now}
    eligible = {k: events for k, events in games.items() if k not in conflicts}
    frozen = defaultdict(list)
    for item in records:
        row = item['data']
        key, at = identity(row), timestamp(item['ingestedAt'])
        if (key in eligible and row.get('eventId') in eligible[key]
                and at and at <= now and row.get('protocol') == PROTOCOL):
            frozen[key].append(item)
    outcomes, ages, sample = Counter(), [], []
    for key, events in eligible.items():
        tip = timestamp(key[-1])
        seen = min(timestamp(row['observedAt']) for row in events.values())
        sample.append((league, tip, seen))
        # A public listing can establish the timing opportunity but cannot
        # backdate when the registered provider ID was actually known.
        if frozen[key]:
            event = frozen[key][0]['data']['eventId']
            seen = timestamp(events[event]['observedAt'])
        status, age = _audit(frozen[key], seen, tip)
        outcomes[status] += 1
        if age is not None:
            ages.append(age)
    return sample, {
        'earliestObservation': first.isoformat() if first else None,
        'historySpansWeek': bool(first and first <= now - HORIZON),
        'historyLimitReached': LIMIT in (len(observations), len(records)),
        'crossSourceMatches': len(aliases.intersection(games)),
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
            'games': len(games), 'leagues': leagues, 'nextDay': next_windows(db, now),
            'simulation': {'windowOnly': True, 'retryAfterMinutes': RETRY // MINUTE,
                           'creditsPerSpreadPull': odds_credit_cost('spreads'), 'scenarios': scenarios}}


def _latest_dispatch(last):
    """Most recent staging :25 or :55 slot, including day rollover."""
    shifted = last - 25 * MINUTE
    return shifted.replace(minute=shifted.minute // 30 * 30, second=0, microsecond=0) + 25 * MINUTE


def next_windows(db, now):
    """Preview the next 24 hours of fresh provider listings. No jobs are queued."""
    from .fixture_coverage import conflicting, schedule_status
    from .legacy_schedule import provider_schedule
    delay = 5 * MINUTE
    result = {}
    for league in LEAGUES:
        status = schedule_status(db, league, now)
        rows = provider_schedule(db, league, now)
        conflicts = conflicting(rows)
        registered = {item['data'].get('eventId') for item in
                      db.recent(f'agent-validation-{league}', limit=LIMIT)
                      if (at := timestamp(item['ingestedAt'])) and at <= now}
        groups = defaultdict(list)
        excluded = recorded = 0
        for row in rows:
            tip = timestamp(row['kickoff'])
            if tip > now + DAY:
                continue
            if identity(row) in conflicts:
                excluded += 1
            elif row['eventId'] in registered:
                recorded += 1
            else:
                groups[tip].append(row['eventId'])
        windows = []
        for tip, events in sorted(groups.items()):
            start, end = tip - WINDOW[1], tip - WINDOW[0]
            target = tip - 70 * MINUTE
            last = end - delay
            slot = _latest_dispatch(last)
            reachable = slot >= max(now, start)
            windows.append({'kickoff': tip.isoformat(), 'games': len(events),
                            'opensAt': start.isoformat(), 'closesAt': end.isoformat(),
                            'target70At': target.isoformat() if target >= now else None,
                            'halfHourSlot': slot.isoformat() if reachable else None,
                            'windowClosed': now > end})
        result[league] = {'listing': status['state'], 'alreadyRegistered': recorded,
                          'conflictingRows': excluded, 'windows': windows,
                          'atRiskGames': sum(w['games'] for w in windows
                                             if not w['halfHourSlot'] and not w['windowClosed']),
                          'target70SpreadCredits': odds_credit_cost('spreads') *
                                                   sum(bool(w['target70At']) for w in windows)}
    return {'dispatchMinutesUtc': [25, 55], 'assumedDelayMinutes': delay // MINUTE, 'leagues': result}
