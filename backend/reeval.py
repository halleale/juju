"""Detect material pregame changes, re-run research, and write Agent Feed events."""
from datetime import timedelta

from .market_analysis import current_quotes, material_move
from .providers import timestamp
from .research_pipeline import run_pipeline

FEED = 'agent-feed'
REEVAL = 'agent-reeval'
WINDOWS = (90, 75, 45, 30, 15)


def monitor(db, now, persist=True):
    events = []
    from .agent_cycle import saved_upcoming
    rows = []
    for league in ('nfl', 'nba', 'ncaab'):
        upcoming_ids = {row['eventId'] for row in saved_upcoming(db, league, now)}
        original = {}
        for item in reversed(db.recent('agent-decision', league, 1024)):
            row = item['data']
            if row['eventId'] in upcoming_ids and row['eventId'] not in original:
                original[row['eventId']] = row
        rows.extend(original.values())
    latest_quotes = {}
    for league in ('nfl', 'nba', 'ncaab'):
        latest_quotes[league] = db.recent('odds', f'{league}:spreads', 8)
    for row in rows:
        events.extend(_line_moves(db, row, latest_quotes.get(row['league']) or [], now, persist))
        events.extend(_injury_flips(db, row, now, persist))
        events.extend(_windows(db, row, now, persist))
    return events


def feed(db, limit=80):
    rows = []
    for item in db.recent(FEED, 'alerts', limit):
        rows.append({**item['data'], 'savedAt': item['ingestedAt']})
    return rows


def latest_reeval(db, league, event_id):
    for item in db.recent(REEVAL, league, 256):
        if item['data'].get('eventId') == event_id:
            return item['data']
    return None


def _line_moves(db, row, history, now, persist):
    events = []
    latest = current_quotes(history, row['eventId'], row['home'], row['away'], now)
    frozen = {(o.get('bookKey'), o.get('selection')): o for o in row.get('offers') or []}
    moves = []
    seen = set()
    for quote in latest:
        prior = frozen.get((quote.get('bookKey'), quote.get('selection')))
        change = material_move(prior, quote) if prior else None
        if change:
            key = (change.get('bookKey'), change.get('selection'))
            if key in seen:
                continue
            seen.add(key)
            moves.append(change)
    if not moves:
        return events
    books = sorted({m.get('bookKey') for m in moves if m.get('bookKey')})
    event = _reevaluate(db, row, now, 'line_move',
                        f"{len(books)} book(s) moved since the frozen offer: {', '.join(books)}.",
                        persist, extra={'moves': moves})
    events.append(event)
    return events


def _injury_flips(db, row, now, persist):
    frozen = {(e.get('team'), e.get('player')): e.get('status')
              for e in row.get('evidence') or [] if e.get('kind') == 'availability'}
    latest = []
    if row['league'] == 'nba':
        snap = db.latest('nba-official', 'injuries')
        if snap:
            latest = snap['data'].get('entries') or snap['data'].get('players') or []
    elif row['league'] == 'nfl':
        snap = db.latest('verified-context', f"nfl:{row['eventId']}")
        if snap:
            latest = [e for e in snap['data'].get('entries') or [] if e.get('kind') == 'availability']
    flips = []
    for item in latest:
        key = (item.get('team') or item.get('teamName'), item.get('player'))
        status = item.get('status')
        if key in frozen and status and frozen[key] and status != frozen[key]:
            flips.append({'team': key[0], 'player': key[1], 'from': frozen[key], 'to': status})
        elif key[1] and key not in frozen and status in {'Out', 'Doubtful', 'Questionable'}:
            flips.append({'team': key[0], 'player': key[1], 'from': None, 'to': status})
    if not flips:
        return []
    return [_reevaluate(db, row, now, 'injury_flip',
                        f"{len(flips)} official status change(s) since the frozen briefing.",
                        persist, extra={'flips': flips})]


def _windows(db, row, now, persist):
    tip = timestamp(row.get('researchCutoff') or row.get('kickoff'))
    if not tip or now >= tip:
        return []
    minutes = (tip - now).total_seconds() / 60
    hit = next((window for window in WINDOWS if window - 3 <= minutes <= window + 3), None)
    if hit is None:
        follow = row.get('nextCheck') or {}
        if follow.get('status') == 'open' and minutes <= 120:
            hit = 'next_check'
        else:
            return []
    marker = f"{row['decisionKey']}:{hit}"
    for item in db.recent(FEED, 'alerts', 80):
        if item['data'].get('marker') == marker:
            return []
    kind = 'scheduled_recheck' if hit != 'next_check' else 'next_check_window'
    detail = (f"Pregame window T-{hit}m reached. Re-running frozen research."
              if hit != 'next_check' else
              (row.get('nextCheck') or {}).get('detail') or 'Open follow-up entered the pregame window.')
    return [_reevaluate(db, row, now, kind, detail, persist, extra={'marker': marker, 'window': hit})]


def _reevaluate(db, row, now, kind, detail, persist, extra=None):
    previous = (row.get('researchTrace') or {}).get('stance') or {'label': 'PASS'}
    trace = run_pipeline(db, row, now, persist=persist)
    current = trace['stance']
    diff = {
        'previousStance': previous.get('label'),
        'currentStance': current.get('label'),
        'flipped': previous.get('label') != current.get('label'),
        'previousReason': previous.get('reason'),
        'currentReason': current.get('reason'),
    }
    event = {
        'kind': 'thesis_flip' if diff['flipped'] else kind,
        'trigger': kind,
        'league': row['league'],
        'eventId': row['eventId'],
        'decisionKey': row['decisionKey'],
        'home': row['home'],
        'away': row['away'],
        'detail': detail,
        'thesisDiff': diff,
        'generatedAt': now.isoformat(),
        'recommendationsEnabled': False,
        **(extra or {}),
    }
    if persist:
        db.save(REEVAL, row['league'], {
            'eventId': row['eventId'], 'decisionKey': row['decisionKey'],
            'trace': trace, 'diff': diff, 'trigger': kind, 'at': now.isoformat(),
        }, now)
        db.save(FEED, 'alerts', event, now)
        if diff['flipped'] and event['kind'] != 'thesis_flip':
            flip = {**event, 'kind': 'thesis_flip',
                    'detail': f"{diff['previousStance']} -> {diff['currentStance']}: {detail}"}
            db.save(FEED, 'alerts', flip, now)
    return event
