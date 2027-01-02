"""Read-only reconciliation of original offers with archived final-score receipts."""
from collections import Counter, defaultdict
from datetime import timedelta
from math import isfinite

from .agent_cycle import LEAGUES, RESULT_WINDOW, event_identity
from .providers import timestamp
from .settlement_evidence import Scoreboards, grade_offers

REVIEW_WINDOW = timedelta(days=28)
MAX_RECORDS = 2048


def _receipts(db, league, now):
    by_event = defaultdict(list)
    receipts = db.recent('odds-finals', league, MAX_RECORDS)
    for receipt in receipts:
        at = timestamp(receipt.get('ingestedAt'))
        if not at or at > now or receipt['data'].get('sample'):
            continue
        seen = set()
        for final in receipt['data'].get('results') or []:
            if not isinstance(final, dict) or not isinstance(final.get('eventId'), str):
                continue
            event = final['eventId']
            by_event[event].append((receipt['snapshotId'], at, final, event in seen))
            seen.add(event)
    return by_event, _incomplete(receipts, now - REVIEW_WINDOW)


def _incomplete(items, since):
    if len(items) < MAX_RECORDS:
        return False
    oldest = timestamp(items[-1].get('ingestedAt'))
    return not oldest or oldest > since


def _preview(row, frozen, records, previous, boards=None):
    """Return one reason per decision. Never rewrite the original start or an existing grade."""
    identity = event_identity(row)
    if not identity or not frozen or frozen >= identity[-1]:
        return {'reason': 'invalid_freeze'}
    if not records:
        return {'reason': 'missing_final'}
    candidates = []
    for receipt_id, stored, final, duplicate in records:
        if duplicate:
            return {'reason': 'duplicate_final'}
        actual = event_identity(final)
        if not actual or actual[:3] != identity[:3]:
            return {'reason': 'identity_conflict'}
        if final.get('completed', True) is not True or str(final.get('status', 'final')).lower() not in ('final', 'completed'):
            return {'reason': 'not_final'}
        updated = timestamp(final.get('providerUpdatedAt'))
        if (not updated or not actual[-1] < updated <= stored or
                not all(type(final.get(k)) is int and 0 <= final[k] <= 250 for k in ('homeScore', 'awayScore'))):
            return {'reason': 'invalid_final'}
        candidates.append((updated, receipt_id, final, actual[-1]))
    if len({item[3] for item in candidates}) != 1:
        return {'reason': 'conflicting_starts'}
    newest = max(item[0] for item in candidates)
    current = [item for item in candidates if item[0] == newest]
    if len({(item[2]['homeScore'], item[2]['awayScore']) for item in current}) != 1:
        return {'reason': 'conflicting_scores'}
    _, receipt_id, final, actual_start = min(current, key=lambda item: item[1])
    evidence = {'finalSnapshotId': receipt_id, 'finalKickoff': final['kickoff']}
    proof = None
    if actual_start != identity[-1] and boards:
        proof = boards.confirm(row, frozen, final)
        if proof:
            evidence['reconciliation'] = proof
    if previous and any(o.get('reconciliation') != proof for o in previous.get('offers') or []):
        return {**evidence, 'reason':'correction_review'}
    if actual_start != identity[-1] and not proof:
        return {**evidence, 'reason': 'start_mismatch',
                'driftSeconds': (actual_start - identity[-1]).total_seconds()}
    offers = row.get('offers') or []
    if not offers or not all(_valid_offer(q, identity, frozen) for q in offers):
        return {**evidence, 'reason': 'invalid_offer'}
    if len({(q['bookKey'], q['selection']) for q in offers}) != len(offers):
        return {**evidence, 'reason': 'duplicate_offer'}
    grades = grade_offers(offers, final, proof)
    if len(grades) != len(offers):
        return {**evidence, 'reason': 'incomplete_grade'}
    if previous:
        if previous.get('eventId') != row['eventId']:
            return {**evidence, 'reason': 'identity_conflict'}
        keys = ('eventId', 'home', 'away', 'kickoff', 'bookKey', 'selection', 'line', 'odds', 'capturedAt', 'homeScore', 'awayScore', 'settlement')
        def fingerprint(rows):
            return Counter(tuple(q.get(k) for k in keys) for q in rows)
        if fingerprint(previous.get('offers') or []) != fingerprint(grades):
            return {**evidence, 'reason': 'correction_review'}
        return {**evidence, 'reason': 'settled'}
    return {**evidence, 'reason': 'ready_for_review',
            'preview': dict(Counter(q['settlement'] for q in grades))}


def _valid_offer(offer, identity, frozen):
    if not isinstance(offer, dict) or event_identity(offer) != identity:
        return False
    captured = timestamp(offer.get('capturedAt'))
    return (captured and captured <= frozen and offer.get('selection') in identity[1:3]
            and isinstance(offer.get('bookKey'), str) and bool(offer['bookKey'].strip())
            and all(type(offer.get(k)) in (int, float) and isfinite(offer[k]) for k in ('line', 'odds'))
            and offer['line'] % 0.5 == 0 and type(offer['odds']) is int and 100 <= abs(offer['odds']) <= 1000)


def plan_settlements(db, league, pending, now):
    """Reuse archived receipts and fetch only genuinely absent scores.

    The review and writer use the same validation. A time discrepancy
    needs reconciliation, not repeated purchases of the same final.
    """
    if not pending:
        return {}
    records, truncated = _receipts(db, league, now)
    frozen = defaultdict(list)
    prior = db.recent('agent-settlement', league, MAX_RECORDS)
    previous_keys = {item['data'].get('decisionKey') for item in prior}
    decisions = db.recent('agent-decision', league, MAX_RECORDS)
    truncated = truncated or _incomplete(prior, now - RESULT_WINDOW) or _incomplete(decisions, now - REVIEW_WINDOW)
    for item in decisions:
        frozen[item['data'].get('decisionKey')].append(item)
    boards = Scoreboards(db, league, now, (records, truncated))
    events = Counter(item['data'].get('eventId') for item in decisions)
    plan = {}
    for row in pending:
        key = row['decisionKey']
        if truncated or len(frozen[key]) != 1 or key in plan or key in previous_keys:
            plan[key] = {'reason': 'ambiguous_history'}
            continue
        if row.get('league') != league or row.get('sample'):
            plan[key] = {'reason': 'identity_conflict'}
            continue
        matches = records[row['eventId']]
        entry = _preview(row, timestamp(frozen[key][0]['ingestedAt']), matches, None,
                         boards if events[row['eventId']] == 1 else None)
        if entry['reason'] == 'ready_for_review':
            final = next(r[2] for r in matches if r[0] == entry['finalSnapshotId'])
            entry['grades'] = grade_offers(row['offers'], final, entry.get('reconciliation'))
        plan[key] = entry
    return plan


def settlement_review(db, now):
    """Separate late cases from the paid two-day window. Never calls a provider."""
    rows, limited = [], []
    for league in LEAGUES:
        decisions = db.recent('agent-decision', league, MAX_RECORDS)
        grades = db.recent('agent-settlement', league, MAX_RECORDS)
        records, truncated = _receipts(db, league, now)
        if truncated or any(_incomplete(items, now - REVIEW_WINDOW) for items in (decisions, grades)):
            limited.append(league)
        by_key = defaultdict(list)
        for item in grades:
            at = timestamp(item['ingestedAt'])
            if at and at <= now and not item['data'].get('sample'):
                by_key[item['data']['decisionKey']].append(item['data'])
        counts = Counter(item['data'].get('decisionKey') for item in decisions)
        events = Counter(item['data'].get('eventId') for item in decisions)
        boards = Scoreboards(db, league, now, (records, truncated))
        seen = set()
        for item in decisions:
            row = item['data']
            tip, frozen = timestamp(row.get('kickoff')), timestamp(item['ingestedAt'])
            if (row.get('sample') or not tip or not timedelta(0) < now - tip <= REVIEW_WINDOW
                    or (frozen and frozen > now)):
                continue
            key = row['decisionKey']
            if key in seen:
                continue
            seen.add(key)
            prior = by_key[key]
            if counts[key] > 1:
                result = {'reason': 'duplicate_decision'}
            elif len(prior) > 1:
                result = {'reason': 'duplicate_settlement'}
            elif row.get('league') != league:
                result = {'reason': 'identity_conflict'}
            else:
                result = _preview(row, frozen, records[row['eventId']], prior[0] if prior else None,
                                  boards if events[row['eventId']] == 1 else None)
            if league in limited and result['reason'] == 'ready_for_review':
                result = {'reason': 'incomplete_history'}
            late = now - tip > RESULT_WINDOW
            queue = ('closed' if result['reason'] == 'settled' else
                     'late_final' if late and result['reason'] == 'missing_final' else
                     'awaiting_final' if result['reason'] == 'missing_final' else 'review')
            rows.append({'queue': queue, 'league': league, 'decisionKey': key, 'eventId': row['eventId'],
                         'home': row['home'], 'away': row['away'], 'kickoff': row['kickoff'],
                         'offerCount': len(row.get('offers') or []), 'hasSettlement': bool(prior),
                         'outsideCollectionWindow': now - tip > RESULT_WINDOW, **result})
    by_reason = Counter()
    for row in rows:
        by_reason[row['reason']] += row['offerCount']
    return {'asOf': now.isoformat(), 'windowDays': REVIEW_WINDOW.days, 'limitedLeagues': limited,
            'decisions': len(rows), 'offers': sum(row['offerCount'] for row in rows),
            'queues': dict(Counter(row['queue'] for row in rows)),
            'offersByReason': dict(by_reason),
            'reasons': dict(Counter(row['reason'] for row in rows)), 'rows': rows}


def recover_late(db, now):
    """Append only newly corroborated grades outside the paid results window.

    Called under the worker lock. Never fetch scores or reopen a settled decision.
    """
    saved = 0
    for league in ('nba', 'ncaab'):
        decisions = db.recent('agent-decision', league, MAX_RECORDS)
        settled = db.recent('agent-settlement', league, MAX_RECORDS)
        if any(_incomplete(items, now - REVIEW_WINDOW) for items in (decisions, settled)):
            continue
        done = {item['data'].get('decisionKey') for item in settled}
        rows = [item['data'] for item in decisions if item['data'].get('decisionKey') not in done
                and (tip := timestamp(item['data'].get('kickoff')))
                and RESULT_WINDOW < now - tip <= REVIEW_WINDOW]
        plan = plan_settlements(db, league, rows, now)
        for row in rows:
            entry = plan[row['decisionKey']]
            if entry.get('reconciliation') and entry.get('grades'):
                db.save('agent-settlement', league, dict(decisionKey=row['decisionKey'],
                        eventId=row['eventId'], finalSnapshotId=entry['finalSnapshotId'],
                        offers=entry['grades']), now)
                saved += 1
    return saved
