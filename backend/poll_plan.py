"""Adaptive Odds API polling windows for NFL, NBA, and NCAAB."""
from datetime import timedelta

from .providers import timestamp

CLOSE_WINDOW = timedelta(minutes=8)
CLOSE_EARLIEST = timedelta(minutes=2)
PREGAME_WINDOW = timedelta(hours=2)
FULL_TTL = 4 * 3600
PREGAME_TTL = 600
CLOSE_TTL = 60
OVERNIGHT_TTL = 6 * 3600
# 12:00-22:00 UTC covers morning and midday in US Eastern time.
MORNING_MIDDAY_HOURS = range(12, 22)


def league_poll_plan(now, kickoffs, last_snapshot_at=None):
    """Choose whether to skip, pull a full board, refresh spreads/totals, or capture a close."""
    upcoming = []
    for value in kickoffs or []:
        tip = timestamp(value) if not hasattr(value, 'tzinfo') else value
        if tip and tip > now:
            upcoming.append(tip)
    if not upcoming:
        return {'skip': True, 'reason': 'no_upcoming_games', 'markets': None, 'kind': 'skip', 'ttl': 0}
    soonest = min(upcoming)
    until = soonest - now
    if CLOSE_EARLIEST <= until <= CLOSE_WINDOW:
        kind, markets, ttl = 'closing', 'spreads,totals', CLOSE_TTL
    elif until <= PREGAME_WINDOW:
        kind, markets, ttl = 'pregame', 'spreads,totals', PREGAME_TTL
    elif now.hour in MORNING_MIDDAY_HOURS:
        kind, markets, ttl = 'full', 'all', FULL_TTL
    else:
        kind, markets, ttl = 'full', 'all', OVERNIGHT_TTL
    if last_snapshot_at and kind != 'closing':
        captured = timestamp(last_snapshot_at) if not hasattr(last_snapshot_at, 'tzinfo') else last_snapshot_at
        if captured and (now - captured).total_seconds() < ttl:
            return {'skip': True, 'reason': 'fresh_snapshot', 'markets': markets, 'kind': kind, 'ttl': ttl}
    return {
        'skip': False, 'reason': kind, 'markets': markets, 'kind': kind, 'ttl': ttl,
        'soonestKickoff': soonest.isoformat(),
    }


def allocate_scans(now, events, latest, scores, remaining, daily_limit, daily_used):
    """Prioritize time-sensitive spread captures over discretionary refreshes.

    One spread call covers all starts in the same league window. Hold room
    for known later UTC-day windows and pace other calls through the day.
    The actual provider and database reservations remain authoritative.
    """
    from datetime import timezone
    from .odds_config import odds_credit_cost
    from .shadow_cycle import WINDOW
    now = now.astimezone(timezone.utc)
    tomorrow = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    from collections import Counter
    from .cadence_replay import _latest_dispatch
    plans, due, future = {}, Counter(), Counter()
    for league, rows in events.items():
        # A schedule fallback can contain multiple bookmaker rows per event.
        starts = {(row.get('eventId',i), t) for i,row in enumerate(rows)
                  if (t := timestamp(row.get('kickoff'))) and t > now}
        tips = sorted(t for _, t in starts)
        snap = latest.get(league) or {}
        plan = league_poll_plan(now, tips, snap.get('ingestedAt'))
        plans[league] = plan
        for tip in tips:
            until = tip - now
            if WINDOW[0] <= until <= WINDOW[1]:
                due[league] += 1
            elif until > WINDOW[1]:
                slot = _latest_dispatch(tip - WINDOW[0])
                if now < slot < tomorrow and slot >= tip - WINDOW[1]:
                    future[slot,league] += 1
    cost = odds_credit_cost('spreads')
    selected = {}
    # When the day's allowance cannot cover every league slot, maximize
    # observed coverage, preferring the earlier window for equal counts.
    windows = [(-n, now, league) for league,n in due.items()]
    windows.extend((-n, slot, league) for (slot,league),n in future.items())
    for _, slot, league in sorted(windows)[:max(0, remaining // cost)]:
        if slot == now:
            selected[league] = dict(kind='validation', skip=False, markets='spreads', ttl=0)
            remaining -= cost
    # Allow two hours of headroom for irregular starts, but never spend
    # credits reserved for later tipoffs on discretionary calls.
    ceiling = daily_limit * min(24, now.hour + 2) // 24
    discretionary = min(remaining - cost * len(future),
                        ceiling - daily_used - cost * len(selected))
    score_calls = set()
    for league in sorted(scores):
        if discretionary >= 2:
            score_calls.add(league)
            discretionary -= 2
    for kind in ('closing', 'pregame', 'full'):
        for league, plan in plans.items():
            if league in selected or plan['skip'] or plan['kind'] != kind:
                continue
            needed = odds_credit_cost(plan['markets'])
            if discretionary >= needed:
                selected[league] = plan
                discretionary -= needed
    for league, plan in plans.items():
        if league not in selected:
            selected[league] = plan if plan['skip'] else dict(skip=True, kind='skip', reason='budget_deferred')
    return selected, score_calls
