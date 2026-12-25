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
