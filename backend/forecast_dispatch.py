"""Use slack in a half-hour staging slot without adding a worker or provider call."""
from datetime import timedelta

from .providers import timestamp
from .shadow_cycle import WINDOW

MINUTE = timedelta(minutes=1)


def nfl_wait(db, now):
    """Shift an otherwise empty slot only if the next cron would be too late."""
    if now.minute not in (25, 26, 27, 55, 56, 57):
        return 0
    slot = now.replace(minute=55 if now.minute >= 55 else 25, second=0, microsecond=0)
    next_run = slot + 30*MINUTE
    start, end = WINDOW
    targets = []
    for league in ('nfl', 'nba', 'ncaab'):
        item = db.latest('provider-events', league)
        if not item or item['data'].get('sample'):
            return 0
        saved = timestamp(item['ingestedAt'])
        events = item['data'].get('events')
        if not saved or not timedelta(0) <= now-saved <= 65*MINUTE or not isinstance(events,list):
            return 0
        for game in events:
            tip = timestamp(game.get('kickoff'))
            if not tip:
                return 0
            # Protect existing cutoff and imminent closing scans across leagues.
            if start <= tip-now <= end or 0 < (tip-now).total_seconds() <= 18*60:
                return 0
            if league == 'nfl' and tip-now > end and tip-next_run < start+2*MINUTE:
                targets.append(tip)
        if league == 'nfl' and not targets:
            return 0
    # Aim one minute inside the opening boundary. Keep at least 15 minutes
    # until the next cron and never let one target displace another.
    planned = max(targets) - end + MINUTE
    if planned > slot+15*MINUTE or min(targets)-planned < start+3*MINUTE:
        planned = min(targets) - end + MINUTE
    planned = min(planned,slot+15*MINUTE)
    return max(0,(planned-now).total_seconds()) if min(targets)-planned <= end else 0


def urgent_nfl(db, now):
    # A :26 kickoff can leave only one minute after the :25 launch.
    item = db.latest('provider-events','nfl')
    if not item or item['data'].get('sample'):
        return False
    return any(WINDOW[0] <= tip-now <= WINDOW[0]+3*MINUTE
               for game in item['data']['events'] if (tip := timestamp(game.get('kickoff'))))
