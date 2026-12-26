"""Attach unpublished shadow forecasts to frozen pregame decisions."""
from datetime import timedelta

from .basketball_shadow_margin import basketball_forecast
from .nfl_margin import VERSION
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
    stats = row.get('nflMatchupStats') or {}
    pairs = exact_pairs(row, captured) if captured else {}
    if len(pairs) < 3:
        return {'status': 'not_evaluated', 'reason': 'incomplete_three_book_pairs'}
    x = features(stats.get('teams', {}), row['home'], row['away']) if stats else None
    if x is None:
        return {'status': 'not_evaluated', 'reason': 'matchup_stats_unavailable'}
    book = next(iter(pairs))
    home, away = pairs[book]
    from statistics import median
    consensus = median(-pair[0]['line'] for key, pair in pairs.items() if key != book)
    artifact = db.latest('nfl-margin-forecast', row.get('decisionKey') or row['eventId'])
    if not artifact:
        return {'status': 'not_evaluated', 'reason': 'nfl_shadow_forecast_unavailable',
                'detail': 'No frozen NFL margin forecast is stored for this decision. Weights are not invented at cycle time.'}
    forecast = artifact['data']
    written = timestamp(artifact['ingestedAt'])
    frozen = timestamp(forecast.get('frozenAt'))
    tip = timestamp(row['kickoff'])
    # Never supply a missing quote/date or relabel a later model as a frozen forecast.
    quote_keys = ('eventId', 'home', 'away', 'kickoff', 'bookKey', 'selection', 'line', 'odds', 'capturedAt', 'providerUpdatedAt')
    if (not written or not frozen or not (captured <= frozen <= written <= now <= tip - WINDOW[0])
            or forecast.get('eventId') != row['eventId']
            or (forecast.get('modelContext') or {}).get('modelVersion') != VERSION
            or any(not all((forecast.get(key) or {}).get(k) == q.get(k) for k in quote_keys)
                   for key, q in (('quote', home), ('oppositeQuote', away)))):
        return {'status': 'not_evaluated', 'reason': 'forecast_not_point_in_time'}
    verdict = evaluate('nfl', forecast)
    return {'status': verdict['status'], 'reason': verdict.get('reason'), 'forecast': forecast,
            'evaluation': verdict, 'modelVersion': VERSION, 'publishPicks': False}


def _basketball(db, row, now):
    research = row.get('basketballResearch') or {}
    site = (research.get('neutralSite') or {})
    if site.get('status') != 'verified' or site.get('site') not in {'home', 'neutral', 'away'}:
        return {'status': 'not_evaluated', 'reason': 'neutral_site_unverified'}
    home_offer = next((q for q in row.get('offers', []) if q.get('selection') == row['home']), None)
    if not home_offer:
        return {'status': 'not_evaluated', 'reason': 'home_offer_missing'}
    finals = []
    cutoff = timestamp(row['savedAt'])
    # Provider timestamps alone cannot prove a historical result was known then.
    saved = next((item for item in db.recent('odds-finals', row['league'], 512)
                  if timestamp(item['ingestedAt']) and timestamp(item['ingestedAt']) <= cutoff
                  and not item['data'].get('sample')), None)
    if saved:
        for item in saved['data'].get('results', []):
            finals.append({**item, 'league': row['league'], 'neutral': item.get('neutral')})
    forecast = basketball_forecast(row['league'], row['home'], row['away'], cutoff, home_offer['line'],
                                   finals, neutral=site['site'] == 'neutral')
    if not forecast:
        return {'status': 'not_evaluated', 'reason': 'insufficient_verified_finals'}
    away_offer = next((q for q in row.get('offers', []) if q.get('selection') == row['away']
                       and q.get('bookKey') == home_offer.get('bookKey')), None)
    payload = {
        'eventId': row['eventId'], 'kickoff': row['kickoff'], 'frozenAt': now.isoformat(),
        'quote': home_offer, 'oppositeQuote': away_offer or {},
        'model': forecast['model'],
        'modelContext': {'league': row['league'], 'eventId': row['eventId'], 'homeLine': home_offer['line'],
                         'cutoff': (timestamp(row['kickoff']) - timedelta(minutes=60)).isoformat(),
                         'modelVersion': f"{row['league']}-margin-shadow-v1"},
        'marginAdjustments': forecast.get('marginAdjustments', {}),
    }
    verdict = evaluate(row['league'], payload)
    return {'status': verdict['status'], 'reason': verdict.get('reason'), 'forecast': forecast,
            'evaluation': verdict, 'modelVersion': payload['modelContext']['modelVersion'], 'publishPicks': False}
