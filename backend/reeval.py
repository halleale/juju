"""Detect material pregame changes, re-run research, and write Agent Feed events."""
from .market_analysis import current_quotes, material_move
from .nba_injuries import matched_report, TEAMS
from .next_check import next_check
from .providers import timestamp, quote_status
from .reasoning import deterministic, frozen_packet
from .research_pipeline import run_pipeline

FEED = 'agent-feed'
REEVAL = 'agent-reeval'
WINDOWS = (90, 75, 45, 30, 15)
STATE = 'agent-reeval-state'


def monitor(db, now, persist=True):
    events = []
    # Release the shared read transaction before any writes or rechecks.
    with db.read_scope():
        rows, latest_quotes = _monitor_inputs(db, now)
    for row in rows:
        events.extend(_line_moves(db, row, latest_quotes.get(row['league']) or [], now, persist))
        events.extend(_injury_flips(db, row, now, persist))
        events.extend(_windows(db, row, now, persist))
    return events


def _monitor_inputs(db, now):
    from .agent_cycle import saved_upcoming
    rows = []
    latest_quotes = {}
    for league in ('nfl', 'nba', 'ncaab'):
        upcoming_ids = {row['eventId'] for row in saved_upcoming(db, league, now)}
        if not upcoming_ids:
            continue
        original = {}
        for item in reversed(db.recent('agent-decision', league, 1024)):
            row = item['data']
            if row['eventId'] in upcoming_ids and row['eventId'] not in original:
                original[row['eventId']] = row
        rows.extend(original.values())
        latest_quotes[league] = db.recent('odds', f'{league}:spreads', 8)
    return rows, latest_quotes


def feed(db, limit=80):
    rows = []
    for item in db.recent(FEED, 'alerts', limit):
        rows.append({**item['data'], 'savedAt': item['ingestedAt']})
    return rows


def latest_reeval(db, league, event_id):
    return db.latest_reevaluation(league, event_id)


def _state_key(row, kind):
    return f"{row['league']}:{row['decisionKey']}:{kind}"


def _state(db, row, kind):
    item = db.latest(STATE, _state_key(row, kind))
    return item['data'] if item else {}


def _save_state(db, row, kind, data, now, persist):
    if persist:
        db.save(STATE, _state_key(row, kind), data, now)


def _line_moves(db, row, history, now, persist):
    latest = current_quotes(history, row['eventId'], row['home'], row['away'], now)
    baseline = {(o.get('bookKey'), o.get('selection')): o for o in row.get('offers') or []}
    previous = _state(db, row, 'line_move')
    for quote in previous.get('quotes', []):
        baseline[(quote['bookKey'], quote['selection'])] = quote
    moves = []
    for quote in latest:
        key = (quote['bookKey'], quote['selection'])
        prior = baseline.get(key)
        # Never turn a late-arriving older provider timestamp into a new change.
        updated = timestamp(quote.get('providerUpdatedAt'))
        prior_at = timestamp((prior or {}).get('providerUpdatedAt'))
        if (timestamp(quote.get('kickoff')) != timestamp(row['kickoff'])
                or quote_status(quote, now) != 'current' or not updated
                or (prior_at and updated <= prior_at)):
            continue
        change = material_move(prior, quote) if prior else None
        if change:
            moves.append(change)
            baseline[key] = quote
    if not moves:
        return []
    books = sorted({m['bookKey'] for m in moves})
    event = _reevaluate(db, row, now, 'line_move',
                        f"{len(books)} book(s) changed since the last recorded observation: {', '.join(books)}.",
                        persist, extra={'moves': moves})
    _save_state(db, row, 'line_move', {'quotes': list(baseline.values())}, now, persist)
    return [event]


def _current_availability(db, row, now):
    if row['league'] == 'nba':
        snap = db.latest('nba-official', 'injuries')
        if not snap or timestamp(snap['ingestedAt']) > now:
            return []
        data = snap['data']
        if not data.get('publishedAt') or not data.get('url') or not isinstance(data.get('rows'), list):
            return []
        lookup = {**row, 'kickoff': row.get('officialTip') or row['kickoff']}
        published, matches = matched_report(data, lookup, now)
        names = {TEAMS.get(team): team for team in (row['home'], row['away'])}
        return [{'kind': 'availability', 'team': names[TEAMS[item['team']]],
                 'player': item['player'], 'status': item['status'],
                 'sourceUrl': data.get('url'), 'observedAt': published.isoformat(),
                 'detail': f"{item['player']} ({names[TEAMS[item['team']]]}) · {item['status']}"}
                for item in matches]
    if row['league'] == 'nfl':
        snap = db.latest('verified-context', f"nfl:{row['eventId']}")
        if not snap or timestamp(snap['ingestedAt']) > now:
            return []
        data = snap['data']
        if (set(data.get('teams') or []) != {row['home'], row['away']}
                or timestamp(data.get('kickoff')) != timestamp(row['kickoff'])):
            return []
        return [{**e, 'sourceUrl': e.get('url')} for e in data.get('entries') or []
                if e.get('kind') == 'availability' and e.get('team') in data['teams']
                and timestamp(e.get('observedAt')) and timestamp(e.get('validThrough'))
                and timestamp(e['observedAt']) <= now < timestamp(e['validThrough'])]
    return []


def _injury_flips(db, row, now, persist):
    previous = _state(db, row, 'injury_flip')
    known = {(e.get('team'), e.get('player')): e.get('status')
             for e in row.get('evidence') or [] if e.get('kind') == 'availability'}
    known.update({(e['team'], e['player']): e['status'] for e in previous.get('statuses', [])})
    flips = []
    latest = _current_availability(db, row, now)
    if not latest:
        return []
    for item in latest:
        key = (item['team'], item['player'])
        status = item['status']
        if status and status != known.get(key) and (key in known or status in {'Out', 'Doubtful', 'Questionable'}):
            flips.append({'team': key[0], 'player': key[1], 'from': known.get(key), 'to': status})
        known[key] = status
    statuses = [{'team': t, 'player': p, 'status': v} for (t, p), v in known.items()]
    events = []
    if flips:
        events.append(_reevaluate(db, row, now, 'injury_flip',
                                  f"{len(flips)} newly observed status change(s) for this matchup.",
                                  persist, extra={'flips': flips}))
    if statuses != previous.get('statuses'):
        _save_state(db, row, 'injury_flip', {'statuses': statuses}, now, persist)
    return events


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
    if db.latest(STATE, marker):
        return []
    # Honor prior markers from before per-decision durable deduplication.
    if any(item['data'].get('marker') == marker for item in db.recent(FEED, 'alerts', 80)):
        return []
    kind = 'scheduled_recheck' if hit != 'next_check' else 'next_check_window'
    detail = (f"Pregame window T-{hit}m reached. Re-running frozen research."
              if hit != 'next_check' else
              (row.get('nextCheck') or {}).get('detail') or 'Open follow-up entered the pregame window.')
    event = _reevaluate(db, row, now, kind, detail, persist, extra={'marker': marker, 'window': hit})
    if persist:
        db.save(STATE, marker, {'window': hit}, now)
    return [event]


def _reevaluate(db, row, now, kind, detail, persist, extra=None):
    prior = latest_reeval(db, row['league'], row['eventId'])
    if prior and prior.get('decisionKey') != row['decisionKey']:
        prior = None
    previous = ((prior or {}).get('trace') or {}).get('stance') or (row.get('researchTrace') or {}).get('stance') or {'label': 'PASS'}
    # Recheck a separate point-in-time view; never rewrite the frozen decision.
    evidence = list(row.get('evidence') or [])
    availability = _current_availability(db, row, now)
    if availability:
        keys = {(e['team'], e['player']) for e in availability}
        evidence = [e for e in evidence if (e.get('team'), e.get('player')) not in keys] + availability
    view = {**row, 'evidence': evidence, 'savedAt': now.isoformat(), 'shadow': None}
    view.pop('reasoning', None)
    view.pop('writeup', None)
    if kind == 'line_move':
        view['moves'] = (extra or {}).get('moves', [])
    else:
        view['moves'] = []
    if availability:
        view['nextCheck'] = next_check(view)
        if row['league'] == 'nba':
            view.pop('basketballResearch', None)
    # A recheck of known facts does not require another paid LLM request.
    view['reasoning'] = deterministic(frozen_packet(view))
    # An old price-specific shadow forecast is not a current forecast.
    trace = run_pipeline(db, view, now, persist=False)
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
            'availability': availability, 'nextCheck': view.get('nextCheck'),
        }, now)
        db.save(FEED, 'alerts', event, now)
    return event
