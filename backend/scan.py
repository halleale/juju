"""Explicit single-runner collection; no calls are initiated by client reads."""
import fcntl
import time
from datetime import timedelta

from .briefing import build_findings, publish_briefing
from .injuries import InjuryReader
from .providers import timestamp

MINUTES = [*range(75, 19, -5), *range(15, 0, -1)]


def scan(client, injuries, event_id=None, kickoff=None, league='nfl', market='spreads'):
    prior = client.store.latest('odds', f'{league}:{market}')
    snapshot = client.odds(league, market)
    if prior and prior['snapshotId'] == snapshot['snapshotId']:
        return None
    if kickoff is not None:
        seen = [q for q in snapshot['data']['quotes'] if q['eventId'] == event_id]
        if seen and any(timestamp(q['kickoff']) != kickoff for q in seen):
            raise ValueError('Provider kickoff changed; window stopped.')
    candidates = {
        row['eventId'] for row in build_findings(snapshot, prior, {}, league)
        if row['state'] == 'change' and (event_id is None or row['eventId'] == event_id)
    }
    checks = {}
    for q in snapshot['data']['quotes']:
        event = q['eventId']
        if league == 'nfl' and event in candidates and event not in checks and client.clock() < timestamp(q['kickoff']):
            checks[event] = injuries.check(q)
    publish_briefing(client.store, snapshot, prior, checks, client.clock(), event_id, league, market)
    return snapshot


def collect(client, event_id=None, kickoff=None, sleep=time.sleep, league='nfl', market='spreads'):
    if league not in ('nfl', 'nba', 'ncaab') or market not in ('spreads', 'totals') or ((league,market) != ('nfl','spreads') and kickoff is not None):
        raise ValueError('Scheduled windows are NFL spreads only; use a manual spreads or totals scan.')
    """No catch-up calls, no retries, no polling at/after kickoff."""
    with open(client.store.path + '.briefing.lock', 'a', encoding='utf-8') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another briefing collector is already running.') from None
        injuries = InjuryReader(client.clock)
        if kickoff is None:
            return int(scan(client, injuries, league=league, market=market) is not None)
        now = client.clock()
        if not event_id or not timedelta(0) < kickoff - now <= timedelta(minutes=77):
            raise ValueError('Start the window no earlier than 77 minutes before the verified kickoff.')
        count = 0
        for minute in MINUTES:
            due = kickoff - timedelta(minutes=minute)
            wait = (due - client.clock()).total_seconds()
            if wait > 0:
                sleep(wait)
            if client.clock() >= kickoff:
                break
            if (client.clock() - due).total_seconds() > 15:
                continue
            # Propagate quota or upstream errors; do not retry.
            count += scan(client, injuries, event_id, kickoff, league, market) is not None
        return count
