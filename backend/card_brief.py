"""Small, read-only evidence for the slate and game detail. No model calls."""
from collections import defaultdict
from datetime import timedelta
from math import isfinite
from statistics import median

from .briefing import break_even
from .odds_config import BOOKS, BOOK_NAMES
from .providers import quote_status, timestamp
from .web_research import https_url, matches_game, needs_refresh

# A recent observation is still a saved quote. It is never a current price.
OBSERVATION_WINDOW = timedelta(hours=1)
QUOTE_FIELDS = ('selection', 'bookKey', 'line', 'odds', 'capturedAt', 'providerUpdatedAt')


def public_offer(q):
    return {key: q[key] for key in QUOTE_FIELDS if key in q} if q else None


def spread_index(snap, now):
    captured = timestamp((snap or {}).get('ingestedAt'))
    by_event = defaultdict(list)
    if captured and timedelta(0) <= now - captured <= OBSERVATION_WINDOW and not snap['data'].get('sample'):
        for q in snap['data'].get('quotes') or []:
            if isinstance(q, dict) and q.get('market') == 'Spread' and isinstance(q.get('eventId'), str):
                by_event[q['eventId']].append(q)
    # Earlier collectors separately timestamped normalization and storage.
    # Only a uniform provider batch can supply the earlier observation time.
    # Keep all saved values unchanged and reject mixed or future timestamps.
    batch = [q for quotes in by_event.values() for q in quotes]
    if batch and all(q.get('provider') == 'The Odds API' for q in batch):
        stamps = {timestamp(q.get('ingestedAt')) for q in batch}
        if len(stamps) != 1:
            return None, {}
        observed = stamps.pop()
        if (not observed or not timedelta(0) <= captured - observed < timedelta(seconds=1)
                or now - observed > OBSERVATION_WINDOW):
            return None, {}
        captured = observed
    return captured, by_event


def _quotes(row, quotes, at, *, frozen):
    books = {}
    duplicates = set()
    for q in quotes:
        if not isinstance(q, dict):
            return {}
        identity = {'league': row['league'], **q} if frozen else q
        if not matches_game(identity, row):
            return {}
        book = q.get('bookKey')
        if q.get('selection') != row['home'] or not isinstance(book, str) or book not in BOOKS:
            continue
        if book in books:
            duplicates.add(book)
        books[book] = q
    valid = {}
    for book, q in books.items():
        line, odds = q.get('line'), q.get('odds')
        updated = timestamp(q.get('providerUpdatedAt'))
        if (book in duplicates or type(line) not in (float, int) or not isfinite(line) or line % .5
                or type(odds) is not int or not 100 <= abs(odds) <= 1000
                or not updated or not at or updated > at):
            continue
        if frozen:
            if timestamp(q.get('capturedAt')) != at:
                continue
        elif timestamp(q.get('ingestedAt')) != at or quote_status(q, at) != 'current':
            continue
        valid[book] = q
    return valid


def research_line(row, index):
    """Compare the home consensus at research time, never the first offered price."""
    at, by_event = index
    quotes = _quotes(row, by_event.get(row.get('eventId'), ()), at, frozen=False)
    return median(q['line'] for q in quotes.values()) if quotes else None


def report_baseline(db, row, report, now):
    """Resolve older source-linked reports against a preceding, same-cycle scan.

    Reports created before marketObservedAt used the first frozen offer.
    Preserve that original field and never use a later scan as its baseline.
    """
    if (not matches_game(report, row) or 'marketObservedAt' in report
            or report.get('researchConfidence') != 'source_linked_ai_report_not_model_forecast'
            or report.get('verification') != 'ai_summary_not_independently_verified'
            or needs_refresh(report, now)):
        return report
    checked = timestamp(report['researchedAt'])
    # Bounded by the three-hour cache lifetime. The store indexes these once
    # per league in the request read scope, even on a large slate.
    for snap in db.event_odds_history(row['league'], row['eventId'], limit=8):
        at = timestamp(snap.get('ingestedAt'))
        if not at or at > checked:
            continue
        if checked - at > timedelta(minutes=5):
            break
        line = research_line(row, spread_index(snap, checked))
        if line is not None:
            return {**report, 'referenceLine': line, 'marketObservedAt': at.isoformat()}
        break
    return report


def _web_note(row, report, now, line):
    if (not matches_game(report, row) or report.get('state') != 'live' or
            report.get('verification') != 'ai_summary_not_independently_verified'
            or needs_refresh(report, now, line)):
        return None
    sources = report.get('sources')
    if not isinstance(sources, list):
        return None
    for category in ('injuries', 'situational', 'matchup'):
        items = report.get(category)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            detail, source = item.get('detail'), item.get('sourceUrl')
            try:
                url = https_url(source)
            except ValueError:
                continue
            if isinstance(detail, str) and 0 < len(detail.strip()) <= 400 and url and url in sources:
                return {'kind': 'web', 'detail': detail.strip(), 'sourceUrl': url,
                        'observedAt': report['researchedAt']}
    return None


def _move(row, original, latest, at):
    saved = timestamp(row.get('savedAt'))
    if not saved or not at or not timedelta(0) < at - saved <= timedelta(hours=24):
        return None
    candidates = []
    for book, new in latest.items():
        old = original.get(book)
        if not old or timestamp(old['providerUpdatedAt']) >= timestamp(new['providerUpdatedAt']):
            continue
        delta = abs(new['line'] - old['line'])
        price = abs(break_even(new['odds']) - break_even(old['odds']))
        if delta >= .5 or (delta == 0 and price >= .02):
            candidates.append((delta, price if not delta else 0, book))
    if not candidates:
        return None
    delta, _, book = max(candidates)
    old, new = original[book], latest[book]
    team, name = row['home'], BOOK_NAMES[book]
    if delta:
        detail = f"{team} moved from {old['line']:+g} to {new['line']:+g} at {name}."
        difference = 'more' if new['line'] > old['line'] else 'fewer'
        meaning = f"The newer spread gives {team} {delta:g} {difference} {'point' if delta == 1 else 'points'}."
        caveat = 'The price also matters. A change at one book may not reflect the rest of the market.'
    else:
        detail = f"{name} held {team} at {new['line']:+g}. The price moved from {old['odds']:+d} to {new['odds']:+d}."
        meaning = 'The payout for the same stake ' + ('rose.' if new['odds'] > old['odds'] else 'fell.')
        caveat = 'The score margin needed to cover stayed the same.'
    start = 'kickoff' if row['league'] == 'nfl' else 'tipoff'
    return {'kind': 'spread' if delta else 'price', 'detail': detail,
            'meaning': meaning, 'counterpoint': caveat,
            'nextCheck': f'Compare the latest {name} spread and price with another book before {start}.',
            'sourceUrl': 'https://the-odds-api.com/liveapi/guides/v4/', 'observedAt': at.isoformat(),
            'original': public_offer(old), 'observed': public_offer({**new, 'capturedAt': at.isoformat()})}


def card_brief(row, report, index, now):
    tip = timestamp(row.get('researchCutoff') or row.get('kickoff'))
    if row.get('scheduleOnly') or row.get('sample') or not tip or now >= tip:
        return None
    at, by_event = index
    current = _quotes(row, by_event.get(row['eventId'], ()), at, frozen=False)
    original = _quotes(row, row.get('offers') or [], timestamp(row.get('savedAt')), frozen=True)
    line = median(q['line'] for q in current.values()) if current else None
    note = _web_note(row, report, now, line)
    move = _move(row, original, current, at)
    if not note and not move:
        return None
    return {'web': note, 'move': move}
