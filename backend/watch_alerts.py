"""Derive opt-in alerts from the same public cards the reader can open."""
from datetime import datetime, timedelta
from math import isfinite
from urllib.parse import urlsplit


def _time(value):
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return stamp if stamp.tzinfo else None
    except (TypeError, ValueError, AttributeError):
        return None


def _fresh(value, now, minutes):
    at = _time(value)
    return at and now - timedelta(minutes=minutes) <= at <= now


def _number(value):
    return type(value) in (float, int) and isfinite(value)


def _quote(card, now):
    # Match the public picks board. A private forecast never qualifies.
    pick = card.get('pick') or {}
    if (card.get('publishPicks') is not True or card.get('recommendationsEnabled') is not True
            or pick.get('modelValidated') is not True or pick.get('recommendationsEnabled') is not True
            or pick.get('tier') not in ('PLAY', 'LEAN') or pick.get('market') != 'Spread'
            or pick.get('selection') not in (card['home'], card['away'])
            or not all(isinstance(pick.get(k), str) and pick[k].strip() for k in ('why','countercase','bookKey'))
            or not _number(pick.get('coverProbability')) or not 0 <= pick['coverProbability'] <= 1
            or not _number(pick.get('line')) or pick['line'] % .5
            or not _number(pick.get('odds')) or pick['odds'] % 1 or abs(pick['odds']) < 100):
        return None
    quotes = [q for q in card.get('offers') or [] if q.get('selection') == pick['selection']
              and q.get('bookKey') == pick['bookKey']]
    if (len(quotes) == 1 and quotes[0].get('line') == pick['line']
            and quotes[0].get('odds') == pick['odds'] and _fresh(quotes[0].get('capturedAt'), now, 5)):
        return quotes[0]
    return None


def card_alerts(slate, watched, now):
    if slate.get('demoFixtures'):
        return []
    results = []
    for league, group in slate.get('leagues', {}).items():
        games = group.get('games') or []
        seen = set()
        duplicates = set()
        for card in games:
            event = card.get('eventId')
            if event in seen:
                duplicates.add(event)
            seen.add(event)
        for card in games:
            event = card.get('eventId')
            tip = _time(card.get('kickoff'))
            if (not event or event in duplicates or f'{league}:{event}' not in watched
                    or card.get('league') != league or card.get('sample') or card.get('scheduleOnly')
                    or card.get('scheduleChanged') or not tip or tip <= now
                    or not card.get('home') or not card.get('away')):
                continue
            base = {k: card[k] for k in ('league','eventId','home','away')}
            note = (card.get('brief') or {}).get('web') or {}
            try:
                source = urlsplit(note.get('sourceUrl') or '')
            except ValueError:
                source = urlsplit('')
            if (not card.get('researchGap') and note.get('kind') == 'web'
                    and (card.get('webResearch') or {}).get('state', 'live') == 'live'
                    and source.scheme == 'https' and source.hostname and source.username is None
                    and (note.get('detail') or '').strip() and _fresh(note.get('observedAt'), now, 30)):
                results.append(dict(base, kind='research', generatedAt=note['observedAt'],
                                    revision=[card['kickoff'], note['detail'].strip(), note['sourceUrl']]))
            if (slate.get('recommendationsEnabled') is True and slate.get('marketUpdates') == 'scheduled'
                    and group.get('marketSnapshotStatus') == 'saved'
                    and (group.get('coverage') or {}).get('marketSnapshotStatus') == 'saved'):
                quote = _quote(card, now)
                if quote:
                    results.append(dict(base, kind='pick', generatedAt=quote['capturedAt'],
                                        revision=[card['kickoff'], card['pick']['selection']]))
    return results


def saved_alerts(store, watched, now):
    from .research_view import slate_summary
    results = []
    with store.read_scope():
        for league in sorted({key.split(':')[0] for key in watched}):
            results.extend(card_alerts(slate_summary(store, league=league, now=now), watched, now))
    return results
