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
    from .agent_cycle import event_identity
    from .fixture_coverage import known_rows, observe, conflicting, identity
    created = []
    for league in ('nfl', 'nba', 'ncaab'):
        provider = f'agent-validation-{league}'
        snapshot = db.latest('odds', f'{league}:spreads')
        captured = timestamp((snapshot or {}).get('ingestedAt'))
        history_cache = {}
        rows = known_rows(db, league, now)
        observe(db, rows, now)
        ambiguous = conflicting(rows)
        for row in rows:
            tip = timestamp(row.get('researchCutoff') or row.get('kickoff'))
            if identity(row) in ambiguous or not tip or not timedelta(0) < tip - now <= WINDOW[1]:
                continue
            event = row['eventId']
            if db.latest(provider, event):
                continue
            record = {k: row[k] for k in ('league', 'eventId', 'home', 'away', 'kickoff')}
            record.update(protocol=PROTOCOL, registeredAt=now.isoformat(),
                          originalDecisionKey=None if row.get('scheduleOnly') else row['decisionKey'],
                          fixtureSource=row['fixtureSource'], status='not_evaluated',
                          reason='cutoff_window_missed', recommendationsEnabled=False)
            if tip - now >= WINDOW[0]:
                record['reason'] = 'no_saved_brief' if row.get('scheduleOnly') else 'no_current_cutoff_offer'
                if (not row.get('scheduleOnly') and captured and captured <= now and WINDOW[0] <= tip - captured <= WINDOW[1]
                        and not snapshot['data'].get('sample')):
                    offers = [{**q, 'capturedAt': snapshot['ingestedAt']}
                              for q in active_quotes(snapshot, now).values()
                              if q.get('market') == 'Spread' and event_identity(q) == event_identity(row)]
                    if offers:
                        view = {**row, 'offers': offers, 'savedAt': snapshot['ingestedAt']}
                        record['snapshotId'] = snapshot['snapshotId']
                        record['offers'] = offers
                        result = _nfl(db, view, now) if league == 'nfl' else _basketball(db, view, now, history_cache=history_cache)
                        record.update(result)
            db.save(provider, event, record, now)
            created.append(record)
    return created


def grade_due(db, now):
    """Only grade on an independently saved, identity-matched postgame result."""
    from .agent_cycle import settle
    for league in ('nfl', 'nba', 'ncaab'):
        registrations = db.recent(f'agent-validation-{league}', limit=10000)
        completed = {r['data'].get('eventId') for r in db.recent(f'agent-validation-grade-{league}', limit=10000)}
        waiting = {}
        for item in reversed(registrations):
            row = item['data']
            event, tip = row.get('eventId'), timestamp(row.get('kickoff'))
            if (event and event not in completed and tip and timedelta(0) < now - tip <= timedelta(days=28)
                    and row.get('protocol') == PROTOCOL and row.get('status') in EVALUATED):
                waiting.setdefault(event, item)
        if not waiting:
            continue
        # A later scan may no longer contain a verified final after a worker restart.
        # Recover from archived receipts but never use an older contradictory result
        # when a newer receipt explicitly contains that same event.
        for snapshot in db.recent('odds-finals', league, 512):
            at = timestamp(snapshot.get('ingestedAt'))
            if not at or at > now or snapshot['data'].get('sample'):
                continue
            finals = [f for f in snapshot['data'].get('results') or [] if isinstance(f, dict)]
            counts = Counter(f.get('eventId') for f in finals)
            for final in finals:
                event = final.get('eventId')
                item = waiting.pop(event, None)
                if not item or counts[event] != 1:
                    continue
                row = item['data']
                tip, frozen = timestamp(row.get('kickoff')), timestamp(item['ingestedAt'])
                updated = timestamp(final.get('providerUpdatedAt'))
                if not (tip and frozen and updated and frozen < tip < updated <= at
                        and all(type(final.get(k)) is int and 0 <= final[k] <= 250 for k in ('homeScore', 'awayScore'))):
                    continue
                evaluated = (row.get('evaluation') or {}).get('evaluatedOffer') or {}
                if not all(evaluated.get(k) is not None for k in OFFER_KEYS):
                    continue
                offers = [q for q in row.get('offers', []) if all(q.get(k) == evaluated[k] for k in OFFER_KEYS)]
                if len(offers) != 1:
                    continue
                grades = settle(offers, final)
                if len(grades) == 1:
                    db.save(f'agent-validation-grade-{league}', event, {
                        'eventId': event, 'protocol': PROTOCOL, 'registrationId': item['snapshotId'],
                        'offer': grades[0], 'finalSnapshotId': snapshot['snapshotId'],
                    }, now)
            if not waiting:
                break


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
    from .fixture_coverage import conflicting
    conflicting_identities = conflicting([item['data'] for item in rows.values()])
    from .fixture_coverage import identity
    ambiguous_registrations = sum(identity(item['data']) in conflicting_identities for item in rows.values())
    rows = {event: item for event, item in rows.items() if identity(item['data']) not in conflicting_identities}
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
    push_by_version = {}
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
        evaluated = (row.get('evaluation') or {}).get('evaluatedOffer') or {}
        p, baseline = [evaluated.get(key) for key in ('modelCoverGivenNoPush', 'marketCoverGivenNoPush')]
        if (offer.get('settlement') not in {'cover', 'loss', 'push'}
                or not all(evaluated.get(k) is not None and offer.get(k) == evaluated[k] for k in OFFER_KEYS)
                or not all(type(v) in (float, int) and isfinite(v) and 0 <= v <= 1 for v in (p, baseline))):
            pending += 1
            continue
        version = row.get('modelVersion') or 'unknown'
        push_p = (row.get('evaluation') or {}).get('modelPush')
        if type(push_p) in (float, int) and isfinite(push_p) and 0 <= push_p <= 1:
            actual_push = int(offer['settlement'] == 'push')
            push_by_version.setdefault(version, []).append((push_p, actual_push))
        if offer['settlement'] == 'push':
            pushes += 1
            continue
        y = int(offer['settlement'] == 'cover')
        def loss(prob):
            prob = min(1 - 1e-12, max(1e-12, prob))
            return -log(prob if y else 1-prob)
        rows_by_version.setdefault(version, []).append({
            'tip': timestamp(row['kickoff']), 'probability': p, 'outcome': y,
            'brier': (p-y)**2, 'marketBrier': (baseline-y)**2,
            'logLoss': loss(p), 'marketLogLoss': loss(baseline),
        })
    from .validation_metrics import score_summary
    metrics = []
    for version, terms in sorted(rows_by_version.items()):
        metrics.append(dict(modelVersion=version, **score_summary(terms)))
    push_metrics = [dict(modelVersion=version, samples=len(terms),
                         expectedRate=sum(p for p, _ in terms)/len(terms),
                         observedRate=sum(y for _, y in terms)/len(terms),
                         brier=sum((p-y)**2 for p, y in terms)/len(terms))
                    for version, terms in sorted(push_by_version.items())]
    from .fixture_coverage import report as coverage_report
    return dict(protocol=PROTOCOL, registeredGames=len(rows), forecastedGames=forecasted,
                abstainedGames=sum(abstentions.values()), pendingGrades=pending, pushes=pushes,
                abstentionReasons=dict(abstentions), models=metrics, pushDiagnostics=push_metrics,
                fixtureCoverage=coverage_report(db, league, now, days), ambiguousRegistrations=ambiguous_registrations,
                validationStatus='collecting', recommendationsEnabled=False)
