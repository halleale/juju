"""Optional public-data adapters with deterministic offline fallbacks.

API reads never call the network. Collectors may persist snapshots; missing
snapshots stay unavailable rather than being filled with averages.
"""
from .providers import timestamp


def nba_ratings_adapter(db, event_id=None):
    snap = None
    if db is not None:
        if event_id:
            snap = db.latest('nba-ratings', event_id)
        snap = snap or db.latest('nba-ratings', 'nba')
    return _snapshot_or_offline(snap, 'nba_ratings',
                                'No verified NBA pace/net-rating snapshot is stored.')


def ncaab_ratings_adapter(db, event_id=None):
    snap = None
    if db is not None:
        if event_id:
            snap = db.latest('ncaab-ratings', event_id)
        snap = snap or db.latest('ncaab-ratings', 'ncaab')
    return _snapshot_or_offline(snap, 'ncaab_ratings',
                                'No verified college adjusted-efficiency snapshot is stored.')


def nfl_weather_adapter(db, event_id):
    snap = db.latest('verified-context', f'nfl:{event_id}') if db is not None else None
    if not snap:
        return {'status': 'unavailable', 'reason': 'weather_offline',
                'detail': 'No verified NFL weather snapshot. Missing weather is not calm conditions.',
                'offline': True}
    entries = [e for e in snap['data'].get('entries') or [] if e.get('kind') == 'weather']
    if not entries:
        return {'status': 'unavailable', 'reason': 'weather_missing',
                'detail': 'The saved context has no weather row.', 'offline': True}
    return {'status': 'verified', 'entries': entries, 'offline': False,
            'observedAt': snap['ingestedAt']}


def _snapshot_or_offline(snap, name, detail):
    if not snap:
        return {'status': 'unavailable', 'reason': f'{name}_offline', 'detail': detail, 'offline': True}
    data = snap.get('data') or {}
    if not data.get('teams') or not data.get('sourceUrl') or not timestamp(data.get('observedAt') or snap.get('ingestedAt')):
        return {'status': 'unavailable', 'reason': f'{name}_unverified',
                'detail': 'A snapshot existed but lacked teams, source, or observation time.',
                'offline': True}
    return {'status': 'verified', 'snapshot': data, 'offline': False, 'ingestedAt': snap['ingestedAt']}
