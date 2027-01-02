"""Prospective, one-record-per-game shadow validation. No paid requests or picks."""
from collections import Counter
from datetime import timedelta
from math import isfinite, log
import json

from .providers import timestamp
from .settlement_evidence import Scoreboards, grade_offers
from .shadow_cycle import WINDOW, _basketball, _nfl
from .briefing import active_quotes

PROTOCOL = 'cutoff-v1'
EVALUATED = {'test_lean', 'test_pass'}
OFFER_KEYS = ('selection', 'line', 'odds', 'bookKey', 'capturedAt')


def _schedule_gap(row, rows, snapshot, now):
    """Describe the saved scan only. Never move odds to a scoreboard ID."""
    from .schedule_feed import same_fixture
    if row.get('fixtureSource') != 'public_scoreboard' or row.get('league') not in ('nba', 'ncaab'):
        return 'no_saved_brief'
    nearby = [r for r in rows if r.get('fixtureSource') == 'saved_brief' and same_fixture(r, row)]
    conflict = 'schedule_market_conflict' if nearby else None
    at = timestamp((snapshot or {}).get('ingestedAt'))
    if not at or not timedelta(0) <= now-at <= timedelta(minutes=30) or snapshot['data'].get('sample'):
        return conflict or 'no_recent_spread_scan'
    quotes = snapshot['data'].get('quotes')
    if not isinstance(quotes, list):
        return conflict or 'no_recent_spread_scan'
    matches = [q for q in quotes if isinstance(q, dict) and q.get('market') == 'Spread'
               and q.get('league', row['league']) == row['league'] and not q.get('sample')
               and same_fixture(row, q)]
    if not matches:
        return conflict or 'no_matching_spread_in_scan'
    if (any(not isinstance(q.get('eventId'), str) or not q['eventId'] for q in matches)
            or len({(q['eventId'], timestamp(q['kickoff'])) for q in matches}) != 1):
        return 'schedule_market_conflict'
    if not all(WINDOW[0] <= timestamp(q['kickoff'])-at <= WINDOW[1] for q in matches):
        return 'spread_scan_outside_window'
    return conflict or 'spread_without_saved_brief'


def register_due(db, now, *, existing_briefs_for=None, private_nfl=False):
    """Register the first worker visit in the 75–60m window; never backfill.

    Earlier game briefings remain immutable. The validation record captures a
    separate contemporaneous offer, or the explicit reason for not forecasting.
    The worker holds the shared cycle lock while registering.
    """
    from .agent_cycle import event_identity
    from .fixture_coverage import known_rows, observe, conflicting, identity
    from .pregame_features import Reader
    created = []
    for league in ('nfl', 'nba', 'ncaab'):
        if existing_briefs_for is not None and league not in existing_briefs_for:
            continue
        provider = f'agent-validation-{league}'
        snapshot = db.latest('odds', f'{league}:spreads')
        captured = timestamp((snapshot or {}).get('ingestedAt'))
        history_cache = {}
        feature_reader = Reader(db,league)
        rows = known_rows(db, league, now)
        if existing_briefs_for is None:
            observe(db, rows, now)
        ambiguous = conflicting(rows)
        for row in rows:
            tip = timestamp(row.get('researchCutoff') or row.get('kickoff'))
            if identity(row) in ambiguous or not tip or not timedelta(0) < tip - now <= WINDOW[1]:
                continue
            # First pass after scans must never preempt a newly created brief.
            if existing_briefs_for is not None and (row.get('scheduleOnly') or tip - now < WINDOW[0]):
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
                record['reason'] = (_schedule_gap(row, rows, snapshot, now) if row.get('scheduleOnly')
                                    else 'no_current_cutoff_offer')
                feature_cutoff, feature_snapshot, offers = now, None, []
                if (not row.get('scheduleOnly') and captured and captured <= now and WINDOW[0] <= tip - captured <= WINDOW[1]
                        and not snapshot['data'].get('sample')):
                    offers = [{**q, 'capturedAt': snapshot['ingestedAt']}
                              for q in active_quotes(snapshot, now).values()
                              if q.get('market') == 'Spread' and event_identity(q) == event_identity(row)]
                    if offers:
                        feature_cutoff, feature_snapshot = captured, snapshot
                        view = {**row, 'offers': offers, 'savedAt': snapshot['ingestedAt']}
                        record['snapshotId'] = snapshot['snapshotId']
                        record['offers'] = offers
                        if league == 'nfl':
                            result = _nfl(db, view, now)
                            if private_nfl and result.get('reason') == 'nfl_shadow_forecast_unavailable':
                                from .nfl_private import register
                                try:
                                    view['quoteSnapshotId'] = snapshot['snapshotId']
                                    result = register(feature_reader, view, now) or result
                                except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, OSError):
                                    result['reason'] = 'private_nfl_inputs_unverified'
                        else:
                            from .schedule_feed import court
                            site = court(db, row, captured, reader=feature_reader)
                            if site and site.get('scheduleDigest'):
                                earliest = min(tip, timestamp(site['scheduledAt']))
                                if earliest - now < WINDOW[0]:
                                    site = None
                            research = dict(row.get('basketballResearch') or {})
                            prior = research.get('neutralSite') or {}
                            if site and prior.get('status') == 'verified' and prior.get('site') != site['site']:
                                research['neutralSite'] = {'status':'conflict'}
                            elif site:
                                research['neutralSite'] = site
                            view['basketballResearch'] = research
                            record['neutralSite'] = research.get('neutralSite')
                            # Select the first complete, current pair in fixed book
                            # order. Never choose a book based on the forecast.
                            from .pregame_features import BOOK_ORDER, _pairs
                            pairs = _pairs(offers, view, now)
                            book = next((b for b in BOOK_ORDER if b in pairs), None)
                            if book:
                                view['offers'] = list(pairs[book][:2])
                                result = _basketball(db, view, now, history_cache=history_cache)
                            else:
                                result = {'status':'not_evaluated', 'reason':'no_current_spread_pair'}
                        record.update(result)
                try:
                    record['pregameFeatures'] = feature_reader.freeze(
                        row,now,feature_cutoff,snapshot=feature_snapshot,offers=offers,
                        evaluated=(record.get('evaluation') or {}).get('evaluatedOffer'))
                except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
                    # A malformed optional source must not erase the primary
                    # prospective registration or create a default feature.
                    record['pregameFeatureError'] = 'source_validation_failed'
                if league in ('nba','ncaab') and record['status'] in EVALUATED:
                    from .possession_trial import trial
                    alternative = trial(record, now)
                    if alternative:
                        record['possessionTrial'] = alternative
                        from .consensus_trial import freeze as freeze_consensus
                        consensus = freeze_consensus(record, now)
                        if consensus:
                            record['consensusTrial'] = consensus
            db.save(provider, event, record, now)
            created.append(record)
    return created


def grade_due(db, now):
    """Only grade on an independently saved, identity-matched postgame result."""
    from .agent_cycle import event_identity
    from .fixture_coverage import conflicting, identity
    from .pregame_features import verified_packet, market_label_offer
    for league in ('nfl', 'nba', 'ncaab'):
        registrations = db.recent(f'agent-validation-{league}', limit=10000)
        completed = {r['data'].get('eventId') for r in db.recent(f'agent-validation-grade-{league}', limit=10000)}
        boards = Scoreboards(db, league, now)
        candidates = [r['data'] for r in registrations if r['data'].get('eventId')]
        counts_by_event = Counter(r['eventId'] for r in candidates)
        conflicts = conflicting(candidates)
        waiting = {}
        for item in reversed(registrations):
            row = item['data']
            event, tip = row.get('eventId'), timestamp(row.get('kickoff'))
            if (event and counts_by_event[event] == 1 and identity(row) not in conflicts
                    and row.get('league') == league and not row.get('sample')
                    and timestamp(row.get('registeredAt')) == timestamp(item['ingestedAt'])
                    and event not in completed and tip and timedelta(0) < now - tip <= timedelta(days=28)
                    and row.get('protocol') == PROTOCOL and (
                        row.get('status') in EVALUATED or market_label_offer(row,verified_packet(row,timestamp(item['ingestedAt']))))):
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
                evaluated = ((row.get('evaluation') or {}).get('evaluatedOffer') or {}
                             if row.get('status') in EVALUATED else market_label_offer(row,verified_packet(row,frozen)) or {})
                if not all(evaluated.get(k) is not None for k in OFFER_KEYS):
                    continue
                offers = [q for q in row.get('offers', []) if all(q.get(k) == evaluated[k] for k in OFFER_KEYS)]
                if len(offers) != 1:
                    continue
                if not event_identity(row) or event_identity(offers[0]) != event_identity(row):
                    continue
                proof = None
                if event_identity(final) != event_identity(row):
                    from .settlement_review import _valid_offer
                    if not _valid_offer(offers[0], event_identity(row), frozen):
                        continue
                    proof = boards.confirm(row, frozen, final)
                    if not proof:
                        continue
                grades = grade_offers(offers, final, proof)
                if len(grades) == 1:
                    db.save(f'agent-validation-grade-{league}', event, {
                        'eventId': event, 'protocol': PROTOCOL, 'registrationId': item['snapshotId'],
                        'offer': grades[0], 'finalSnapshotId': snapshot['snapshotId'],
                    }, now)
            if not waiting:
                break


def _final_receipts(db, league, ids):
    """Load referenced receipts by ID (not latest), in bounded DB batches."""
    ids = sorted({i for i in ids if type(i) is int and i > 0})
    results = {}
    if not ids:
        return results
    with db.connect() as conn:
        for offset in range(0,len(ids),300):
            chunk = ids[offset:offset+300]
            statement = ('SELECT id,at,body FROM snapshots WHERE provider=? AND target=? '
                         'AND id IN (' + ','.join('?' for _ in chunk) + ')')
            for key, at, body in conn.execute(db._sql(statement), ('odds-finals',league,*chunk)).fetchall():
                data = json.loads(body)
                if data.get('sample'):
                    continue
                rows = {}
                counts = Counter()
                for row in data.get('results') or []:
                    if isinstance(row,dict) and isinstance(row.get('eventId'),str):
                        counts[row['eventId']] += 1
                        rows[row['eventId']] = row
                results[key] = (timestamp(at), {k:v for k,v in rows.items() if counts[k] == 1})
    return results


def report(db, league, now, days=28, *, pilot_effect=None, include_feature_rows=False, owner_history=None):
    """Coverage and paired scores on prospective games, including abstentions."""
    from .fixture_coverage import conflicting, identity
    registrations = db.recent(f'agent-validation-{league}', limit=10000)
    candidates = []
    for item in reversed(registrations):
        row = item['data']
        tip, registered = timestamp(row.get('kickoff')), timestamp(item['ingestedAt'])
        if (row.get('protocol') == PROTOCOL and row.get('league') == league and not row.get('sample')
                and isinstance(row.get('eventId'), str) and row['eventId'] and identity(row)
                and tip and registered and now - timedelta(days=days) <= tip <= now
                and registered < tip and timestamp(row.get('registeredAt')) == registered):
            candidates.append(item)
    from .fixture_coverage import redundant_listings
    omitted = redundant_listings(candidates, league)
    candidates = [item for item in candidates if item['data']['eventId'] not in omitted]
    conflicting_identities = conflicting([item['data'] for item in candidates])
    counts = Counter(item['data']['eventId'] for item in candidates)
    ambiguous_registrations = sum(counts[item['data']['eventId']] != 1 or identity(item['data']) in conflicting_identities
                                  for item in candidates)
    rows = {item['data']['eventId']: item for item in candidates
            if counts[item['data']['eventId']] == 1 and identity(item['data']) not in conflicting_identities}
    grades, grade_counts = {}, Counter()
    grade_receipts = db.recent(f'agent-validation-grade-{league}', limit=10000)
    for item in reversed(grade_receipts):
        row = item['data']
        registered = rows.get(row.get('eventId'))
        at = timestamp(item['ingestedAt'])
        if (registered and row.get('protocol') == PROTOCOL
                and row.get('registrationId') == registered['snapshotId']
                and at and timestamp(registered['data']['kickoff']) < at <= now
                and isinstance(row.get('offer'), dict)):
            grade_counts[row['eventId']] += 1
            grades.setdefault(row['eventId'], (row['offer'], at, row.get('finalSnapshotId')))
    grades = {event: grade for event, grade in grades.items() if grade_counts[event] == 1}
    boards = Scoreboards(db, league, now)
    final_receipts = _final_receipts(db,league,(g[2] for g in grades.values()))
    abstentions = Counter()
    rows_by_version = {}
    push_by_version = {}
    forecasted = pending = pushes = invalid_grades = 0
    experiment_pairs = []
    packet_counts = Counter()
    experiment_frozen = 0
    from .model_experiments import verified_comparison
    from .pregame_features import verified_packet, market_label_offer, FACTORS
    from .feature_dataset import DatasetAudit
    feature_audit = DatasetAudit(FACTORS,include_feature_rows)
    for event, item in rows.items():
        row = item['data']
        packet = verified_packet(row,timestamp(item['ingestedAt']))
        feature_audit.observe(row,packet)
        if owner_history is not None and packet:
            from .signal_coverage import observe
            observe(packet_counts, league, packet['factors'])
        forecast = row.get('status') in EVALUATED
        if not forecast:
            abstentions[row.get('reason') or 'unknown'] += 1
            if not market_label_offer(row,packet):
                continue
        else:
            forecasted += 1
        frozen_at = timestamp(item['ingestedAt'])
        if forecast and verified_comparison(row, frozen_at) and WINDOW[0] <= timestamp(row['kickoff'])-frozen_at <= WINDOW[1]:
            experiment_frozen += 1
        grade = grades.get(event)
        if not grade:
            pending += int(forecast)
            continue
        offer, graded_at, final_id = grade
        evaluated = ((row.get('evaluation') or {}).get('evaluatedOffer') or {}
                     if forecast else market_label_offer(row,packet) or {})
        p, baseline = [evaluated.get(key) for key in ('modelCoverGivenNoPush', 'marketCoverGivenNoPush')]
        # Verify the recorded offer, actual cutoff, identity and outcome arithmetic.
        from .agent_cycle import event_identity, settle
        frozen = timestamp(item['ingestedAt'])
        tip, captured = timestamp(row['kickoff']), timestamp(offer.get('capturedAt'))
        matches = [q for q in row.get('offers', []) if all(q.get(k) == offer.get(k) for k in OFFER_KEYS)
                   and event_identity(q) == event_identity(row)]
        updated = timestamp(offer.get('resultUpdatedAt'))
        valid_scores = all(type(offer.get(k)) is int and 0 <= offer[k] <= 250 for k in ('homeScore','awayScore'))
        receipt_at, finals = final_receipts.get(final_id,(None,{})) if type(final_id) is int else (None,{})
        source = finals.get(event,{})
        same_start = event_identity(source) == event_identity(row)
        proof = None if same_start else boards.confirm(row, frozen, source, graded_at=graded_at)
        source_matches = (
            receipt_at and updated and updated <= receipt_at <= graded_at
            and (same_start or proof)
            and offer.get('reconciliation') == proof
            and source.get('league',league) == league
            and source.get('providerUpdatedAt') == offer.get('resultUpdatedAt')
            and all(source.get(k) == offer.get(k) for k in ('homeScore','awayScore'))
        )
        if (not (frozen and tip and captured and WINDOW[0] <= tip-frozen <= tip-captured <= WINDOW[1]
                 and captured <= frozen < tip and updated and tip < updated <= graded_at)
                or not source_matches or len(matches) != 1 or event_identity(offer) != event_identity(row) or not valid_scores
                or type(offer.get('line')) not in (float,int) or not isfinite(offer['line'])
                or offer['line'] % .5 or type(offer.get('odds')) is not int):
            pending += int(forecast)
            invalid_grades += 1
            continue
        final = {**{k: offer[k] for k in ('eventId','home','away','kickoff','homeScore','awayScore')},
                 'providerUpdatedAt': offer['resultUpdatedAt']}
        derived = settle(matches, final)
        if (len(derived) != 1 or derived[0]['settlement'] != offer.get('settlement')
                or offer.get('settlement') not in {'cover', 'loss', 'push'}
                or not all(evaluated.get(k) is not None and offer.get(k) == evaluated[k] for k in OFFER_KEYS)
                or not all(type(v) in (float, int) and isfinite(v) and 0 <= v <= 1 for v in ((p, baseline) if forecast else (baseline,)))):
            pending += int(forecast)
            invalid_grades += 1
            continue
        feature_audit.grade(row,packet,offer,final_id,graded_at,evaluated,forecast)
        if not forecast:
            continue
        version = row.get('modelVersion') or 'unknown'
        fingerprint = row.get('modelFingerprint')
        model_key = (version, fingerprint if isinstance(fingerprint,str) and len(fingerprint) == 64 else '')
        experiment_pairs.append((row, frozen, offer))
        push_p = (row.get('evaluation') or {}).get('modelPush')
        if type(push_p) in (float, int) and isfinite(push_p) and 0 <= push_p <= 1:
            actual_push = int(offer['settlement'] == 'push')
            push_by_version.setdefault(model_key, []).append((push_p, actual_push))
        if offer['settlement'] == 'push':
            pushes += 1
            continue
        y = int(offer['settlement'] == 'cover')
        def loss(prob):
            prob = min(1 - 1e-12, max(1e-12, prob))
            return -log(prob if y else 1-prob)
        rows_by_version.setdefault(model_key, []).append({
            'tip': timestamp(row['kickoff']), 'probability': p, 'outcome': y,
            'brier': (p-y)**2, 'marketBrier': (baseline-y)**2,
            'logLoss': loss(p), 'marketLogLoss': loss(baseline),
        })
    from .validation_metrics import score_summary
    metrics = []
    if owner_history is not None:
        from .forecast_status import history
        owner_history[league] = history(rows, experiment_pairs, grade_counts, now)
        owner_history[league]['signalCoverage'] = dict(packet_counts)
        if league in ('nba','ncaab'):
            from .possession_trial import scores
            owner_history[league]['possessionReplay'] = scores(experiment_pairs, retrospective=True)
            owner_history[league]['possessionTrial'] = scores(experiment_pairs)
            from .consensus_trial import scores as consensus_scores
            owner_history[league]['consensusTrial'] = consensus_scores(experiment_pairs)
    for (version, fingerprint), terms in sorted(rows_by_version.items()):
        metrics.append(dict(modelVersion=version, modelFingerprint=fingerprint or None, **score_summary(terms)))
    push_metrics = [dict(modelVersion=version, modelFingerprint=fingerprint or None, samples=len(terms),
                         expectedRate=sum(p for p, _ in terms)/len(terms),
                         observedRate=sum(y for _, y in terms)/len(terms),
                         brier=sum((p-y)**2 for p, y in terms)/len(terms))
                    for (version, fingerprint), terms in sorted(push_by_version.items())]
    from .model_experiments import summarize
    experiments = summarize(experiment_pairs)
    if pilot_effect is not None:
        from .validation_metrics import pilot_size
        planning = [dict(modelVersion=version, modelFingerprint=fingerprint or None, **pilot_size(terms, pilot_effect))
                    for (version, fingerprint), terms in sorted(rows_by_version.items()) if fingerprint]
    else:
        planning = None
    from .fixture_coverage import report as coverage_report
    return dict(protocol=PROTOCOL, registeredGames=len(rows), forecastedGames=forecasted,
                duplicateScheduleListings=len(omitted),
                abstainedGames=sum(abstentions.values()), pendingGrades=pending, pushes=pushes,
                abstentionReasons=dict(abstentions), models=metrics, pushDiagnostics=push_metrics,
                fixtureCoverage=coverage_report(db, league, now, days), ambiguousRegistrations=ambiguous_registrations,
                invalidGrades=invalid_grades, duplicateGrades=sum(n for n in grade_counts.values() if n > 1),
                validationHistoryLimited=max(len(registrations),len(grade_receipts)) == 10000,
                experiments=experiments, experimentFrozenGames=experiment_frozen, pilotSizing=planning,
                featureDataset=feature_audit.summary(),
                validationStatus='collecting', recommendationsEnabled=False)
