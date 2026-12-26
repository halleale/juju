"""Prospective, one-record-per-game shadow validation. No paid requests or picks."""
from collections import Counter
from datetime import timedelta
from math import isfinite, log

from .providers import timestamp
from .shadow_cycle import WINDOW, _basketball, _nfl
from .briefing import active_quotes

PROTOCOL = 'cutoff-v1'
EVALUATED = {'test_lean', 'test_pass'}
OFFER_KEYS = ('selection', 'line', 'odds', 'bookKey', 'capturedAt')


def register_due(db, now):
    """Register the first worker visit in the 75–60m window; never backfill.

    Earlier game briefings remain immutable. The validation record captures a
    separate contemporaneous offer, or the explicit reason for not forecasting.
    The worker holds the shared cycle lock while registering.
    """
    from .agent_cycle import saved_upcoming, event_identity
    created = []
    for league in ('nfl', 'nba', 'ncaab'):
        provider = f'agent-validation-{league}'
        snapshot = db.latest('odds', f'{league}:spreads')
        captured = timestamp((snapshot or {}).get('ingestedAt'))
        for row in saved_upcoming(db, league, now):
            tip = timestamp(row.get('researchCutoff') or row.get('kickoff'))
            if row.get('sample') or not tip or not timedelta(0) < tip - now <= WINDOW[1]:
                continue
            event = row['eventId']
            if db.latest(provider, event):
                continue
            record = {k: row[k] for k in ('league', 'eventId', 'home', 'away', 'kickoff')}
            record.update(protocol=PROTOCOL, registeredAt=now.isoformat(),
                          originalDecisionKey=row['decisionKey'], status='not_evaluated',
                          reason='cutoff_window_missed', recommendationsEnabled=False)
            if tip - now >= WINDOW[0]:
                record['reason'] = 'no_current_cutoff_offer'
                if (captured and captured <= now and WINDOW[0] <= tip - captured <= WINDOW[1]
                        and not snapshot['data'].get('sample')):
                    offers = [{**q, 'capturedAt': snapshot['ingestedAt']}
                              for q in active_quotes(snapshot, now).values()
                              if q.get('market') == 'Spread' and event_identity(q) == event_identity(row)]
                    if offers:
                        view = {**row, 'offers': offers, 'savedAt': snapshot['ingestedAt']}
                        record['snapshotId'] = snapshot['snapshotId']
                        record['offers'] = offers
                        result = _nfl(db, view, now) if league == 'nfl' else _basketball(db, view, now)
                        record.update(result)
            db.save(provider, event, record, now)
            created.append(record)
    return created


def grade_due(db, now):
    """Only grade on an independently saved, identity-matched postgame result."""
    from .agent_cycle import settle
    for league in ('nfl', 'nba', 'ncaab'):
        snapshot = db.latest('odds-finals', league)
        at = timestamp((snapshot or {}).get('ingestedAt'))
        if not at or at > now or snapshot['data'].get('sample'):
            continue
        finals = snapshot['data'].get('results') or []
        counts = Counter(f.get('eventId') for f in finals)
        by_id = {f['eventId']: f for f in finals if f.get('eventId') and counts[f['eventId']] == 1}
        for item in db.recent(f'agent-validation-{league}', limit=10000):
            row = item['data']
            event = row.get('eventId')
            if (event not in by_id or row.get('protocol') != PROTOCOL or row.get('status') not in EVALUATED
                    or db.latest(f'agent-validation-grade-{league}', event)):
                continue
            tip = timestamp(row.get('kickoff'))
            frozen = timestamp(item['ingestedAt'])
            final = by_id.get(event)
            updated = timestamp((final or {}).get('providerUpdatedAt'))
            if not (tip and frozen and final and updated and frozen < tip < updated <= at
                    and all(type(final.get(k)) is int and 0 <= final[k] <= 250 for k in ('homeScore', 'awayScore'))):
                continue
            evaluated = (row.get('evaluation') or {}).get('evaluatedOffer') or {}
            if not all(evaluated.get(k) is not None for k in OFFER_KEYS):
                continue
            offers = [q for q in row.get('offers', []) if all(q.get(k) == evaluated[k] for k in OFFER_KEYS)]
            if len(offers) != 1:
                continue
            grades = settle(offers, final)
            if len(grades) != 1:
                continue
            db.save(f'agent-validation-grade-{league}', event, {
                'eventId': event, 'protocol': PROTOCOL, 'registrationId': item['snapshotId'],
                'offer': grades[0], 'finalSnapshotId': snapshot['snapshotId'],
            }, now)


def report(db, league, now, days=28):
    """Coverage and paired scores on prospective games, including abstentions."""
    rows = {}
    for item in reversed(db.recent(f'agent-validation-{league}', limit=10000)):
        row = item['data']
        tip, registered = timestamp(row.get('kickoff')), timestamp(item['ingestedAt'])
        if (row.get('protocol') == PROTOCOL and tip and registered and
                now - timedelta(days=days) <= tip <= now and registered < tip and
                timestamp(row.get('registeredAt')) == registered):
            rows.setdefault(row['eventId'], item)
    grades = {}
    for item in reversed(db.recent(f'agent-validation-grade-{league}', limit=10000)):
        row = item['data']
        registered = rows.get(row.get('eventId'))
        at = timestamp(item['ingestedAt'])
        if (registered and row.get('protocol') == PROTOCOL
                and row.get('registrationId') == registered['snapshotId']
                and at and timestamp(registered['data']['kickoff']) < at <= now):
            grades.setdefault(row['eventId'], row['offer'])
    abstentions = Counter()
    rows_by_version = {}
    forecasted = pending = pushes = 0
    for event, item in rows.items():
        row = item['data']
        if row.get('status') not in EVALUATED:
            abstentions[row.get('reason') or 'unknown'] += 1
            continue
        forecasted += 1
        offer = grades.get(event)
        if not offer:
            pending += 1
            continue
        if offer.get('settlement') == 'push':
            pushes += 1
            continue
        evaluated = (row.get('evaluation') or {}).get('evaluatedOffer') or {}
        p, baseline = [evaluated.get(key) for key in ('modelCoverGivenNoPush', 'marketCoverGivenNoPush')]
        if (offer.get('settlement') not in {'cover', 'loss'}
                or not all(offer.get(k) == evaluated.get(k) for k in OFFER_KEYS)
                or not all(type(v) in (float, int) and isfinite(v) and 0 <= v <= 1 for v in (p, baseline))):
            pending += 1
            continue
        y = int(offer['settlement'] == 'cover')
        def loss(prob):
            prob = min(1 - 1e-12, max(1e-12, prob))
            return -log(prob if y else 1-prob)
        rows_by_version.setdefault(row.get('modelVersion') or 'unknown', []).append(
            ((p-y)**2, (baseline-y)**2, loss(p), loss(baseline)))
    metrics = []
    for version, terms in sorted(rows_by_version.items()):
        averages = [sum(t[i] for t in terms) / len(terms) for i in range(4)]
        metrics.append(dict(modelVersion=version, samples=len(terms), brier=averages[0],
                            marketBrier=averages[1], logLoss=averages[2], marketLogLoss=averages[3]))
    return dict(protocol=PROTOCOL, registeredGames=len(rows), forecastedGames=forecasted,
                abstainedGames=sum(abstentions.values()), pendingGrades=pending, pushes=pushes,
                abstentionReasons=dict(abstentions), models=metrics,
                validationStatus='collecting', recommendationsEnabled=False)
