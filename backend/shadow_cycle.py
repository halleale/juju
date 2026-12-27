"""Attach unpublished shadow forecasts to frozen pregame decisions."""
from datetime import timedelta
from zoneinfo import ZoneInfo
import re

from .basketball_shadow_margin import basketball_forecast, CONFIG
from .nfl_margin import VERSION, MIN_GAMES, features
from .providers import timestamp
from .spread_shadow_mvp import evaluate

SHADOW = 'agent-shadow-forecast'
WINDOW = (timedelta(minutes=60), timedelta(minutes=75))


def in_cutoff(row, now):
    tip, saved = timestamp(row.get('kickoff')), timestamp(row.get('savedAt'))
    return bool(tip and saved and WINDOW[0] <= tip - now <= tip - saved <= WINDOW[1] and saved <= now)


def freeze_shadow(db, row, now):
    """Save a research-only shadow forecast. Never publishes a pick."""
    existing = _existing(db, row)
    if existing:
        return existing
    record = {'decisionKey': row['decisionKey'], 'eventId': row['eventId'], 'league': row['league'],
              'frozenAt': now.isoformat(), 'publishPicks': False, 'recommendationsEnabled': False}
    if row.get('sample'):
        record.update(status='not_evaluated', reason='sample_game')
        db.save(SHADOW, row['league'], record, now)
        return record
    if not in_cutoff(row, now):
        record.update(status='not_evaluated', reason='outside_60_75_cutoff')
        db.save(SHADOW, row['league'], record, now)
        return record
    if row['league'] == 'nfl':
        record.update(_nfl(db, row, now))
    elif row['league'] in {'nba', 'ncaab'}:
        record.update(_basketball(db, row, now))
    else:
        record.update(status='not_evaluated', reason='unsupported_league')
    db.save(SHADOW, row['league'], record, now)
    return record


def latest_shadow(db, league, decision_key):
    for item in db.recent(SHADOW, league, 1024):
        if item['data'].get('decisionKey') == decision_key:
            return item['data']
    return None


def _existing(db, row):
    return latest_shadow(db, row['league'], row['decisionKey'])


def _nfl(db, row, now):
    from .nfl_margin_shadow import exact_pairs
    captured = timestamp(row['savedAt'])
    pairs = exact_pairs(row, captured) if captured else {}
    if len(pairs) < 3:
        return {'status': 'not_evaluated', 'reason': 'incomplete_three_book_pairs'}
    book = next(iter(pairs))
    home, away = pairs[book]
    tip = timestamp(row['kickoff'])
    date = tip.astimezone(ZoneInfo('America/New_York')).date()
    season = date.year - int(date.month < 3)
    # The existing NFL offline freezer writes one artifact per slate date.
    # Also accept a decision-key artifact if it supplies the same audit proof.
    artifact = (db.latest('nfl-margin-forecast', row['decisionKey'])
                or db.latest('nfl-margin-forecast', date.isoformat()))
    if not artifact:
        return {'status': 'not_evaluated', 'reason': 'nfl_shadow_forecast_unavailable',
                'detail': 'No frozen NFL margin forecast is stored for this decision. Weights are not invented at cycle time.'}
    meta = artifact['data']
    written = timestamp(artifact['ingestedAt'])
    if (meta.get('version') != VERSION or type(meta.get('trainGames')) is not int
            or meta['trainGames'] < MIN_GAMES or type(meta.get('trainingLastSeason')) is not int
            or meta['trainingLastSeason'] >= season
            or not re.fullmatch(r'[0-9a-f]{64}', meta.get('trainingHash') or '')
            or not written or written > now or meta.get('publishPicks') is not False):
        return {'status': 'not_evaluated', 'reason': 'forecast_training_provenance_unverified'}
    forecasts = meta.get('forecasts') or [meta]
    matches = [f for f in forecasts if f.get('eventId') == row['eventId']]
    if len(matches) != 1:
        return {'status': 'not_evaluated', 'reason': 'forecast_event_unverified'}
    forecast = matches[0]
    frozen = timestamp(forecast.get('frozenAt'))
    source_capture = meta.get('sourceCaptureId')
    captures = db.recent('nfl-shadow', date.isoformat(), 128)
    source = next((item for item in captures if item['snapshotId'] == source_capture), None)
    source_at = timestamp((source or {}).get('ingestedAt'))
    source_rows = [r for r in ((source or {}).get('data') or {}).get('rows', [])
                   if r.get('eventId') == row['eventId'] and r.get('decisionKey') == forecast.get('decisionKey')]
    source_row = source_rows[0] if len(source_rows) == 1 else {}
    stats = source_row.get('nflMatchupStats') or {}
    observed = timestamp(stats.get('observedAt'))
    x = (features(stats.get('teams', {}), row['home'], row['away'])
         if observed and observed <= captured and stats.get('source') else None)
    if x is None or not source_at or not frozen or not (captured <= source_at <= frozen):
        return {'status': 'not_evaluated', 'reason': 'matchup_stats_unavailable'}
    # Never supply a missing quote/date or relabel a later model as a frozen forecast.
    quote_keys = ('eventId', 'home', 'away', 'kickoff', 'bookKey', 'selection', 'line', 'odds', 'capturedAt', 'providerUpdatedAt')
    if (not (captured <= frozen <= written <= now <= tip - WINDOW[0])
            or forecast.get('sourceCaptureId') != source_capture
            or forecast.get('statsObservedAt') != stats.get('observedAt')
            or (forecast.get('modelContext') or {}).get('modelVersion') != VERSION
            or any(not all((forecast.get(key) or {}).get(k) == q.get(k) for k in quote_keys)
                   for key, q in (('quote', home), ('oppositeQuote', away)))):
        return {'status': 'not_evaluated', 'reason': 'forecast_not_point_in_time'}
    verdict = evaluate('nfl', forecast)
    from .model_experiments import fingerprint, freeze
    model_fingerprint = fingerprint('nfl', VERSION, meta['trainingHash'])
    # Legacy artifacts may still be inspected, but must not be labeled as a
    # verified new experiment or combined with the newer artifacts.
    verified = meta.get('modelFingerprint') == model_fingerprint
    comparison = freeze('nfl', row['eventId'], row['kickoff'], (home, away), verdict,
                        forecast.get('modelVariants'), model_fingerprint, now) if verified and verdict['status'] in {'test_lean','test_pass'} else None
    return {'modelFingerprint': model_fingerprint if verified else None, 'modelComparison': comparison,
            'status': verdict['status'], 'reason': verdict.get('reason'), 'forecast': forecast,
            'evaluation': verdict, 'modelVersion': VERSION,
            'historyEvidence': {'artifactSnapshotId': artifact['snapshotId'], 'sourceCaptureId': source_capture,
                                'trainingHash': meta['trainingHash'], 'trainingLastSeason': meta['trainingLastSeason'],
                                'historyGames': meta['trainGames']}, 'publishPicks': False}


def _basketball(db, row, now, history_cache=None):
    research = row.get('basketballResearch') or {}
    site = (research.get('neutralSite') or {})
    cutoff = timestamp(row['savedAt'])
    observed = timestamp(site.get('observedAt'))
    if (site.get('status') != 'verified' or site.get('site') not in {'home', 'neutral'}
            or not observed or observed > cutoff or not isinstance(site.get('sourceUrl'), str)
            or not site['sourceUrl'].startswith('https://')):
        return {'status': 'not_evaluated', 'reason': 'neutral_site_unverified'}
    home_offer = next((q for q in row.get('offers', []) if q.get('selection') == row['home']), None)
    if not home_offer:
        return {'status': 'not_evaluated', 'reason': 'home_offer_missing'}
    # Aggregate archived result receipts across scans, not just the last two days.
    from .historical_finals import as_of_finals
    cache = history_cache if history_cache is not None else {}
    key = (row['league'], cutoff)
    if key not in cache:
        cache[key] = as_of_finals(db, row['league'], cutoff, CONFIG[row['league']][0])
    finals, provenance = cache[key]
    forecast = basketball_forecast(row['league'], row['home'], row['away'], cutoff, home_offer['line'],
                                   finals, neutral=site['site'] == 'neutral')
    if not forecast:
        return {'status': 'not_evaluated', 'reason': 'insufficient_verified_finals', 'historyEvidence': provenance}
    away_offer = next((q for q in row.get('offers', []) if q.get('selection') == row['away']
                       and q.get('bookKey') == home_offer.get('bookKey')), None)
    payload = {
        'eventId': row['eventId'], 'kickoff': row['kickoff'], 'frozenAt': now.isoformat(),
        'quote': home_offer, 'oppositeQuote': away_offer or {},
        'model': forecast['model'],
        'modelContext': {'league': row['league'], 'eventId': row['eventId'], 'homeLine': home_offer['line'],
                         'cutoff': (timestamp(row['kickoff']) - timedelta(minutes=60)).isoformat(),
                         'modelVersion': f"{row['league']}-margin-shadow-v2-history"},
        'marginAdjustments': forecast.get('marginAdjustments', {}),
    }
    verdict = evaluate(row['league'], payload)
    from .model_experiments import fingerprint, freeze
    model_fingerprint = fingerprint(row['league'], payload['modelContext']['modelVersion'])
    comparison = freeze(row['league'], row['eventId'], row['kickoff'], (home_offer, away_offer or {}),
                        verdict, {'team_only': forecast['teamOnly'], 'market_margin_only': forecast['market']},
                        model_fingerprint, now) if verdict['status'] in {'test_lean','test_pass'} else None
    return {'modelFingerprint': model_fingerprint, 'modelComparison': comparison,
            'status': verdict['status'], 'reason': verdict.get('reason'), 'forecast': forecast,
            'evaluation': verdict, 'modelVersion': payload['modelContext']['modelVersion'], 'historyEvidence': provenance, 'publishPicks': False}
