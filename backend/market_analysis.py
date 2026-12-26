"""Multi-book line-movement analysis from saved snapshots. Never invents an opener or a cause."""
from collections import defaultdict
from datetime import timedelta
from math import isfinite
from statistics import median

from .briefing import break_even
from .odds_config import SHARP_BOOK, US_BOOKS
from .providers import timestamp, quote_status

BOOKS = (*US_BOOKS, SHARP_BOOK)
NFL_KEYS = (3, 7, 10, 14)
BASKETBALL_KEYS = (1, 4, 5, 7)
STEAM_POINTS = 1.0
STEAM_WINDOW = timedelta(minutes=45)
MATERIAL_POINTS = 0.5
MATERIAL_PRICE = 0.02


def key_numbers(league):
    return NFL_KEYS if league == 'nfl' else BASKETBALL_KEYS


def analyze_market(history, *, league, event_id, kickoff, home, away, selection=None, cutoff=None):
    """Describe opening-saved vs current quotes, steam, consensus, and key numbers."""
    tip = timestamp(kickoff) if not hasattr(kickoff, 'tzinfo') else kickoff
    cutoff = cutoff or tip
    if not tip or not cutoff:
        return _missing('unverified_kickoff')
    side = selection or home
    if side not in (home, away):
        return _missing('invalid_selection')
    observations = _observations(history, event_id, tip, home, away, side, cutoff)
    if not observations:
        return _missing('no_saved_quotes')
    by_book = defaultdict(list)
    for row in observations:
        by_book[row['bookKey']].append(row)
    books = {}
    for book, rows in by_book.items():
        rows = sorted(rows, key=lambda r: (r['updatedAt'], r['observedAt']))
        first, last = rows[0], rows[-1]
        books[book] = {
            'firstSaved': _public_quote(first),
            'latestSaved': _public_quote(last),
            'observations': len(rows),
            'netLineChange': last['line'] - first['line'],
            'netPriceChange': last['odds'] - first['odds'],
            'velocityPointsPerHour': _velocity(first, last),
            'transitions': _transitions(rows),
        }
    latest_lines = [info['latestSaved']['line'] for info in books.values()]
    first_lines = [info['firstSaved']['line'] for info in books.values()]
    consensus_now = median(latest_lines)
    consensus_open = median(first_lines)
    best = max(books.items(), key=lambda kv: (kv[1]['latestSaved']['line'], -abs(kv[1]['latestSaved']['odds'] + 110)))
    worst = min(books.items(), key=lambda kv: (kv[1]['latestSaved']['line'], abs(kv[1]['latestSaved']['odds'] + 110)))
    outliers = [book for book, info in books.items()
                if abs(info['latestSaved']['line'] - consensus_now) >= 1.0]
    steam = _steam(by_book)
    rlm = _rlm_proxy(books, consensus_open, consensus_now)
    keys = key_numbers(league)
    crossed = _crossed_keys(consensus_open, consensus_now, keys)
    sitting = [k for base in keys for k in (-base, base) if abs(consensus_now - k) < 0.26]
    hours = _hours_span(observations)
    return {
        'state': 'observed',
        'league': league,
        'eventId': event_id,
        'selection': side,
        'home': home,
        'away': away,
        'cutoff': cutoff.isoformat() if hasattr(cutoff, 'isoformat') else cutoff,
        'firstSavedIsNotClaimedOpener': True,
        'books': books,
        'bookCount': len(books),
        'consensus': {
            'firstSavedLine': consensus_open,
            'currentLine': consensus_now,
            'lineMove': consensus_now - consensus_open,
            'completeThreeBook': len(set(books) & set(US_BOOKS)) >= 3,
        },
        'bestPrice': {'bookKey': best[0], **best[1]['latestSaved']},
        'worstPrice': {'bookKey': worst[0], **worst[1]['latestSaved']},
        'outlierBooks': outliers,
        'steam': steam,
        'reverseLineMovement': rlm,
        'keyNumbers': {
            'leagueKeys': list(keys),
            'crossed': crossed,
            'sittingOn': sitting,
            'aware': True,
        },
        'hoursObserved': hours,
        'materialMove': abs(consensus_now - consensus_open) >= MATERIAL_POINTS or steam['detected'],
        'causalityVerified': False,
        'publishPicks': False,
        'recommendationsEnabled': False,
    }


def current_quotes(history, event_id, home, away, cutoff):
    tip = timestamp(cutoff) if not hasattr(cutoff, 'tzinfo') else cutoff
    latest = {}
    for snap in history:
        at = timestamp(snap.get('ingestedAt'))
        if not at or (tip and at > tip):
            continue
        candidates = defaultdict(list)
        for quote in snap.get('data', {}).get('quotes', []):
            if quote.get('eventId') != event_id or quote.get('market') != 'Spread':
                continue
            if quote.get('home') != home or quote.get('away') != away:
                continue
            if quote.get('selection') not in (home, away):
                continue
            if not _valid_quote(quote):
                continue
            key = (quote['bookKey'], quote['selection'])
            if not quote.get('providerUpdatedAt') or not quote.get('kickoff') or quote_status(quote, at) != 'current':
                continue
            candidates[key].append(quote)
        for key, quotes in candidates.items():
            if len(quotes) != 1:
                continue
            quote = quotes[0]
            prev = latest.get(key)
            if not prev or timestamp(quote['providerUpdatedAt']) > timestamp(prev['providerUpdatedAt']):
                latest[key] = {**quote, 'capturedAt': snap['ingestedAt']}
    return list(latest.values())


def material_move(previous, current):
    if not previous or not current:
        return None
    line_delta = current['line'] - previous['line']
    price_delta = abs(break_even(current['odds']) - break_even(previous['odds']))
    if abs(line_delta) >= MATERIAL_POINTS or (line_delta == 0 and price_delta >= MATERIAL_PRICE):
        return {
            'kind': 'spread' if line_delta else 'price',
            'fromLine': previous['line'], 'toLine': current['line'],
            'fromOdds': previous['odds'], 'toOdds': current['odds'],
            'bookKey': current.get('bookKey'), 'selection': current.get('selection'),
            'lineDelta': line_delta,
        }
    return None


def _observations(history, event_id, tip, home, away, side, cutoff):
    rows = []
    seen = set()
    for snap in history:
        at = timestamp(snap.get('ingestedAt'))
        if not at or at >= tip or at > cutoff:
            continue
        for quote in snap.get('data', {}).get('quotes', []):
            if (quote.get('eventId') != event_id or quote.get('market') != 'Spread'
                    or quote.get('selection') != side or quote.get('home') != home
                    or quote.get('away') != away or not _valid_quote(quote)):
                continue
            stamp = (quote.get('bookKey'), quote.get('providerUpdatedAt'), quote.get('line'), quote.get('odds'))
            if stamp in seen:
                continue
            seen.add(stamp)
            updated = timestamp(quote.get('providerUpdatedAt')) or at
            rows.append({
                'bookKey': quote['bookKey'], 'line': quote['line'], 'odds': quote['odds'],
                'updatedAt': updated, 'observedAt': at,
                'breakEven': break_even(quote['odds']),
            })
    return rows


def _valid_quote(quote):
    return (isinstance(quote.get('bookKey'), str) and quote['bookKey']
            and type(quote.get('line')) in (int, float) and isfinite(quote['line'])
            and quote['line'] * 2 == int(quote['line'] * 2)
            and type(quote.get('odds')) is int and 100 <= abs(quote['odds']) <= 1000)


def _public_quote(row):
    return {
        'line': row['line'], 'odds': row['odds'], 'breakEven': row['breakEven'],
        'updatedAt': row['updatedAt'].isoformat(), 'observedAt': row['observedAt'].isoformat(),
    }


def _velocity(first, last):
    hours = max((last['observedAt'] - first['observedAt']).total_seconds() / 3600, 1 / 60)
    return (last['line'] - first['line']) / hours


def _transitions(rows):
    out = []
    for old, new in zip(rows, rows[1:]):
        if (old['line'], old['odds']) == (new['line'], new['odds']):
            continue
        out.append({
            'fromLine': old['line'], 'toLine': new['line'],
            'fromOdds': old['odds'], 'toOdds': new['odds'],
            'at': new['observedAt'].isoformat(),
        })
    return out


def _steam(by_book):
    hits = []
    for book, rows in by_book.items():
        ordered = sorted(rows, key=lambda r: r['observedAt'])
        for old, new in zip(ordered, ordered[1:]):
            delta = new['line'] - old['line']
            if abs(delta) >= STEAM_POINTS and new['observedAt'] - old['observedAt'] <= STEAM_WINDOW:
                hits.append({'bookKey': book, 'lineDelta': delta, 'minutes': (new['observedAt'] - old['observedAt']).total_seconds() / 60})
    same_direction = defaultdict(int)
    for book, rows in by_book.items():
        if len(rows) < 2:
            continue
        ordered = sorted(rows, key=lambda r: r['observedAt'])
        delta = ordered[-1]['line'] - ordered[0]['line']
        span = ordered[-1]['observedAt'] - ordered[0]['observedAt']
        if abs(delta) >= MATERIAL_POINTS and span <= STEAM_WINDOW:
            same_direction[1 if delta > 0 else -1] += 1
    multi = max(same_direction.values(), default=0) >= 2
    return {
        'detected': bool(hits) or multi,
        'singleBookJumps': hits,
        'multiBookSameWindow': multi,
        'detail': ('A rapid saved line change met the steam window.' if hits or multi
                   else 'No saved steam window was verified. Missing speed is not a quiet market.'),
    }


def _rlm_proxy(books, open_line, now_line):
    move = now_line - open_line
    if abs(move) < MATERIAL_POINTS or len(books) < 2:
        return {
            'detected': False, 'publicSplitsVerified': False,
            'detail': 'Reverse line movement needs verified public splits or a multi-book disagreement. Neither is assumed.',
        }
    disagreed = [book for book, info in books.items()
                 if info['netLineChange'] * move < 0 and abs(info['netLineChange']) >= MATERIAL_POINTS]
    return {
        'detected': bool(disagreed),
        'publicSplitsVerified': False,
        'disagreeingBooks': disagreed,
        'detail': ('One or more books moved against the saved consensus. Public ticket splits are unverified, so this is a disagreement proxy, not confirmed RLM.'
                   if disagreed else
                   'Saved books moved with the consensus. That is not proof the public drove the number.'),
    }


def _crossed_keys(start, end, keys):
    lo, hi = sorted((start, end))
    signed = tuple(k for base in keys for k in (-base, base))
    return [k for k in signed if lo < k < hi or (start != end and k in (start, end))]


def _hours_span(observations):
    times = [row['observedAt'] for row in observations]
    return (max(times) - min(times)).total_seconds() / 3600 if times else 0


def _missing(reason):
    return {
        'state': 'missing', 'reason': reason, 'books': {}, 'bookCount': 0,
        'firstSavedIsNotClaimedOpener': True, 'causalityVerified': False,
        'publishPicks': False, 'recommendationsEnabled': False,
        'detail': 'No verified saved quotes are available for this comparison. Missing prices are not invented.',
    }
