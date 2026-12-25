"""Fractional-Kelly research sizing with exposure caps. Uncalibrated edge sizes to zero."""
from math import isfinite

DEFAULTS = {
    'bankroll': 1000.0,
    'unitSize': 10.0,
    'kellyFraction': 0.25,
    'maxDailyUnits': 5.0,
    'maxLeagueUnits': 3.0,
    'maxBetUnits': 1.5,
}

SETTINGS = 'agent-bankroll-settings'


def load_settings(db):
    latest = db.latest(SETTINGS) if db is not None else None
    data = dict(DEFAULTS)
    if latest and isinstance(latest.get('data'), dict):
        data.update({k: latest['data'][k] for k in DEFAULTS if k in latest['data']})
    return _clean(data)


def save_settings(db, payload, now):
    cleaned = _clean({**load_settings(db), **(payload or {})})
    db.save(SETTINGS, 'current', {**cleaned, 'savedAt': now.isoformat(), 'recommendationsEnabled': False}, now)
    return cleaned


def size_bet(offer, probability, settings, *, calibrated, confidence=None, exposure=None, correlated=None):
    settings = _clean(settings or DEFAULTS)
    exposure = exposure or {'dailyUnits': 0.0, 'leagueUnits': 0.0}
    correlated = correlated or []
    if not calibrated or probability is None:
        return _zero('uncalibrated_edge', settings, correlated,
                     'No calibrated cover probability is published, so suggested stake is 0 units.')
    if not _prob(probability) or not offer or type(offer.get('odds')) is not int:
        return _zero('invalid_inputs', settings, correlated, 'Sizing inputs were incomplete.')
    decimal = _decimal(offer['odds'])
    b = decimal - 1
    p = probability
    q = 1 - p
    kelly = (b * p - q) / b if b > 0 else 0
    if kelly <= 0:
        return _zero('non_positive_kelly', settings, correlated,
                     'The calibrated edge does not clear a positive Kelly fraction at this price.')
    fraction = settings['kellyFraction'] * kelly
    if isinstance(confidence, (int, float)) and 0 < confidence < 1:
        fraction *= confidence
    raw_units = (fraction * settings['bankroll']) / settings['unitSize']
    capped = min(raw_units, settings['maxBetUnits'],
                 max(0.0, settings['maxDailyUnits'] - exposure.get('dailyUnits', 0)),
                 max(0.0, settings['maxLeagueUnits'] - exposure.get('leagueUnits', 0)))
    units = round(max(0.0, capped), 2)
    warning = None
    if correlated:
        warning = 'Correlated exposure: ' + '; '.join(correlated)
        units = round(units * 0.5, 2)
    if units <= 0:
        return _zero('exposure_cap', settings, correlated, 'Daily or league exposure caps leave no remaining units.')
    return {
        'units': units,
        'stake': round(units * settings['unitSize'], 2),
        'kellyFull': kelly,
        'kellyFractionUsed': settings['kellyFraction'],
        'calibrated': True,
        'reason': 'fractional_kelly',
        'caps': {k: settings[k] for k in ('maxDailyUnits', 'maxLeagueUnits', 'maxBetUnits')},
        'correlatedWarning': warning,
        'settings': settings,
        'recommendationsEnabled': False,
        'note': 'Research sizing only. Public picks stay gated.',
    }


def slate_exposure(rows, settings=None):
    settings = _clean(settings or DEFAULTS)
    by_league = {}
    warnings = []
    teams = {}
    events = {}
    total = 0.0
    sized = []
    for row in rows:
        sizing = row.get('sizing') or {}
        units = float(sizing.get('units') or 0)
        league = row.get('league')
        by_league[league] = by_league.get(league, 0) + units
        total += units
        events.setdefault(row.get('eventId'), []).append(row)
        for team in (row.get('home'), row.get('away')):
            teams.setdefault(team, []).append(row.get('eventId'))
        sized.append(row)
    for event, group in events.items():
        if len(group) > 1:
            warnings.append(f'Multiple saved reads share event {event}.')
    for team, ids in teams.items():
        unique = {i for i in ids if i}
        if team and len(unique) > 1:
            warnings.append(f'{team} appears in more than one saved contest on this slate.')
    if total > settings['maxDailyUnits']:
        warnings.append('Combined suggested units exceed the daily exposure cap.')
    for league, units in by_league.items():
        if units > settings['maxLeagueUnits']:
            warnings.append(f'{league} suggested units exceed the league exposure cap.')
    return {
        'dailyUnits': total, 'byLeague': by_league, 'warnings': warnings,
        'settings': settings, 'recommendationsEnabled': False,
    }


def correlated_warnings(row, slate_rows):
    warnings = []
    for other in slate_rows:
        if other.get('decisionKey') == row.get('decisionKey'):
            continue
        shared = {row.get('home'), row.get('away')} & {other.get('home'), other.get('away')}
        if shared:
            warnings.append(f"Shares {', '.join(sorted(t for t in shared if t))} with {other.get('away')} at {other.get('home')}")
        if row.get('league') == other.get('league') and row.get('kickoff') == other.get('kickoff'):
            warnings.append(f"Same {row.get('league')} tip window as {other.get('away')} at {other.get('home')}")
    return warnings[:6]


def calibrated_probability(shadow, performance=None):
    forecast = (shadow or {}).get('forecast') or {}
    model = forecast.get('model') or {}
    samples = ((performance or {}).get('calibration') or {}).get('samples') or 0
    brier = ((performance or {}).get('calibration') or {}).get('brier')
    if samples < 30 or brier is None or brier > 0.25:
        return None, False
    cover = model.get('cover')
    if not _prob(cover):
        return None, False
    return cover, True


def _zero(reason, settings, correlated, detail):
    return {
        'units': 0.0, 'stake': 0.0, 'kellyFull': 0.0,
        'kellyFractionUsed': settings['kellyFraction'],
        'calibrated': False, 'reason': reason, 'detail': detail,
        'caps': {k: settings[k] for k in ('maxDailyUnits', 'maxLeagueUnits', 'maxBetUnits')},
        'correlatedWarning': ('Correlated exposure: ' + '; '.join(correlated)) if correlated else None,
        'settings': settings, 'recommendationsEnabled': False,
        'note': 'Research sizing only. Public picks stay gated.',
    }


def _clean(data):
    out = dict(DEFAULTS)
    for key, default in DEFAULTS.items():
        value = data.get(key, default)
        if type(value) not in (int, float) or not isfinite(value) or value <= 0:
            value = default
        out[key] = float(value)
    out['kellyFraction'] = min(out['kellyFraction'], 1.0)
    return out


def _prob(value):
    return type(value) in (int, float) and isfinite(value) and 0 < value < 1


def _decimal(odds):
    return 1 + (100 / abs(odds) if odds < 0 else odds / 100)
